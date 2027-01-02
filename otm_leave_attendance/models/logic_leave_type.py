# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class LogicLeaveType(models.Model):
    _name = 'logic.leave.type'
    _description = 'Leave Type'
    _order = 'sequence, name'

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, help='Short unique code, e.g. CL, SL, PL.')
    sequence = fields.Integer(default=10)
    color = fields.Integer(string='Color')
    icon = fields.Char(
        string='Icon', default='fa-calendar',
        help='Font Awesome icon class shown on the leave balance card, e.g. fa-medkit, fa-umbrella-beach.',
    )
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    is_comp_off_type = fields.Boolean(
        string='Used for Comp Off',
        help='Marks this as the Leave Type that automatically-earned Comp Off '
             'credits (Phase 5) get deposited into. Exactly one Leave Type per '
             'company should normally have this checked.',
    )
    is_wfh_type = fields.Boolean(
        string='Used for Work From Home',
        help='Marks this as the Leave Type used for Work From Home requests, so '
             'the Overview dashboard (Phase 6) can show a dedicated WFH request '
             'status card without needing a separate model.',
    )

    # --- Balance rules -----------------------------------------------------
    max_days = fields.Float(string='Maximum Days', help='Maximum days allowed per request. 0 = no maximum.')
    min_days = fields.Float(string='Minimum Days per Request', default=0.5)
    monthly_accrual = fields.Float(
        string='Monthly Accrual', help='Days automatically accrued per month. 0 = no automatic accrual.',
    )
    allow_carry_forward = fields.Boolean(string='Allow Carry Forward')
    carry_forward_limit = fields.Float(string='Carry Forward Limit')
    allow_negative_balance = fields.Boolean(string='Allow Negative Balance')

    # --- Automatic eligibility-based allocation -------------------------------
    auto_allocate_after_years = fields.Integer(
        string='Auto-Allocate After (Years of Service)',
        help='If set (e.g. 1), this leave type is automatically allocated to an '
             'employee once they cross this many years since their Joining Date '
             '(checked daily by a scheduled job). Leave at 0 to disable - allocate '
             'manually, or via a Leave Policy, instead.',
    )
    auto_allocate_days = fields.Float(
        string='Auto-Allocate Days',
        help='Days granted when the rule above triggers for an employee.',
    )

    # --- Restrictions --------------------------------------------------------
    gender_restriction = fields.Selection([
        ('all', 'All'),
        ('male', 'Male Only'),
        ('female', 'Female Only'),
    ], default='all', required=True)
    department_ids = fields.Many2many(
        'hr.department', string='Restrict to Departments', help='Leave empty to allow all departments.',
    )
    employment_type_ids = fields.Many2many(
        'logic.employment.type', string='Restrict to Employment Types', help='Leave empty to allow all employment types.',
    )
    notice_period_days = fields.Integer(string='Notice Period (Days)')
    restrict_during_probation = fields.Boolean(string='Restrict During Probation')

    # --- Application options -------------------------------------------------
    allow_half_day = fields.Boolean(string='Allow Half Day', default=True)
    allow_hourly = fields.Boolean(string='Allow Hourly Leave')
    requires_attachment = fields.Boolean(
        string='Attachment Required',
        help='When checked, employees must attach a supporting document (e.g. a '
             'medical certificate for Medical Leave) before they can submit a '
             'request of this Leave Type - enforced in logic.leave.request\'s '
             'submission validation (Phase 3).',
    )

    # --- Approval workflow (reuses the Phase 1 engine) ------------------------
    approval_level_ids = fields.Many2many(
        'logic.approval.level', string='Approval Chain',
        help='Processed strictly in ascending order of each level\'s own Sequence.',
    )

    _sql_constraints = [
        ('code_company_uniq', 'unique(code, company_id)',
         'A leave type with this code already exists for this company.'),
    ]

    @api.constrains('is_comp_off_type', 'company_id', 'active')
    def _check_single_comp_off_type(self):
        for leave_type in self:
            if not leave_type.is_comp_off_type or not leave_type.active:
                continue
            others = self.search([
                ('is_comp_off_type', '=', True),
                ('active', '=', True),
                ('company_id', '=', leave_type.company_id.id),
                ('id', '!=', leave_type.id),
            ])
            if others:
                raise ValidationError(_(
                    'Only one active Leave Type per company can be marked "Used for '
                    'Comp Off" ("%s" already is).'
                ) % others[0].name)

    @api.constrains('max_days', 'min_days')
    def _check_days(self):
        for leave_type in self:
            if leave_type.max_days and leave_type.min_days and leave_type.min_days > leave_type.max_days:
                raise ValidationError(_(
                    'Minimum Days cannot be greater than Maximum Days for "%s".'
                ) % leave_type.name)

    @api.constrains('allow_carry_forward', 'carry_forward_limit', 'max_days')
    def _check_carry_forward(self):
        for leave_type in self:
            if leave_type.allow_carry_forward and leave_type.max_days and leave_type.carry_forward_limit > leave_type.max_days:
                raise ValidationError(_(
                    'Carry Forward Limit cannot exceed Maximum Days for "%s".'
                ) % leave_type.name)

    def _employee_is_eligible(self, employee):
        """Same gender / department / employment-type restrictions that are
        enforced at leave-request submission time. Used by both crons so
        e.g. Consultants can be excluded from Privilege Leave."""
        self.ensure_one()
        if self.gender_restriction != 'all' and employee.gender and employee.gender != self.gender_restriction:
            return False
        if self.department_ids and employee.department_id not in self.department_ids:
            return False
        if self.employment_type_ids and employee.logic_employment_type_id not in self.employment_type_ids:
            return False
        return True

    # --- Automatic allocation cron -------------------------------------------
    @api.model
    def _cron_auto_allocate_eligible_leaves(self):
        """Daily check: for every Leave Type with auto_allocate_after_years
        set, find employees who have now crossed that many years since
        their Joining Date and don't already have an auto-generated
        allocation for it, and grant one. Guarded by
        logic.leave.allocation.auto_generated so it only ever runs once
        per employee per leave type, however often the cron runs.
        """
        today = fields.Date.context_today(self)
        Allocation = self.env['logic.leave.allocation']
        for leave_type in self.search([('auto_allocate_after_years', '>', 0)]):
            employee_domain = [('logic_joining_date', '!=', False), ('active', '=', True)]
            if leave_type.company_id:
                employee_domain.append(('company_id', '=', leave_type.company_id.id))
            for employee in self.env['hr.employee'].search(employee_domain):
                if not leave_type._employee_is_eligible(employee):
                    continue
                eligible_date = employee.logic_joining_date + relativedelta(years=leave_type.auto_allocate_after_years)
                if eligible_date > today:
                    continue
                already_granted = Allocation.search_count([
                    ('employee_id', '=', employee.id),
                    ('leave_type_id', '=', leave_type.id),
                    ('auto_generated', '=', True),
                ])
                if already_granted:
                    continue
                Allocation.create({
                    'employee_id': employee.id,
                    'leave_type_id': leave_type.id,
                    'allocated_days': leave_type.auto_allocate_days,
                    'date_from': eligible_date,
                    'state': 'confirmed',
                    'auto_generated': True,
                })

    @api.model
    def _cron_apply_monthly_accrual(self):
        """Monthly job: for every Leave Type with Monthly Accrual set, add
        that many days to each eligible employee's current allocation for
        that leave type (creating one, starting today, if they don't
        have one yet). Eligibility mirrors the same gender/department/
        employment-type restrictions checked at leave-request submission
        time (see logic.leave.request's _check_before_submit), so accrual
        and requests never disagree about who a leave type applies to.
        """
        today = fields.Date.context_today(self)
        Allocation = self.env['logic.leave.allocation']
        Employee = self.env['hr.employee']

        for leave_type in self.search([('monthly_accrual', '>', 0)]):
            employee_domain = [('active', '=', True)]
            if leave_type.company_id:
                employee_domain.append(('company_id', '=', leave_type.company_id.id))

            for employee in Employee.search(employee_domain):
                if leave_type.gender_restriction != 'all' and employee.gender and employee.gender != leave_type.gender_restriction:
                    continue
                if leave_type.department_ids and employee.department_id not in leave_type.department_ids:
                    continue
                if leave_type.employment_type_ids and employee.logic_employment_type_id not in leave_type.employment_type_ids:
                    continue

                allocation = Allocation.search([
                    ('employee_id', '=', employee.id),
                    ('leave_type_id', '=', leave_type.id),
                    ('state', '=', 'confirmed'),
                    ('date_from', '<=', today),
                    '|', ('date_to', '=', False), ('date_to', '>=', today),
                ], order='date_to', limit=1)
                if allocation:
                    allocation.allocated_days += leave_type.monthly_accrual
                else:
                    Allocation.create({
                        'employee_id': employee.id,
                        'leave_type_id': leave_type.id,
                        'allocated_days': leave_type.monthly_accrual,
                        'date_from': today,
                        'state': 'confirmed',
                    })
