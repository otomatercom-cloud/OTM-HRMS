# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class LogicLeaveAllocation(models.Model):
    _name = 'logic.leave.allocation'
    _description = 'Leave Allocation'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'

    employee_id = fields.Many2one('hr.employee', required=True, tracking=True)
    leave_type_id = fields.Many2one('logic.leave.type', required=True, string='Leave Type', tracking=True)
    allocated_days = fields.Float(required=True, default=0.0, tracking=True)
    used_days = fields.Float(
        default=0.0, tracking=True,
        help='Normally maintained automatically as Leave Requests are approved/cancelled '
             '(Phase 3). HR Managers can adjust this directly if a correction is needed - '
             'lower-level roles cannot, since they have no write access to this model at all.',
    )
    balance = fields.Float(compute='_compute_balance', store=True)
    date_from = fields.Date(required=True, default=fields.Date.context_today)
    date_to = fields.Date(string='Valid Until')
    policy_id = fields.Many2one('logic.leave.policy', string='Source Policy', readonly=True)
    auto_generated = fields.Boolean(
        default=False, readonly=True, copy=False,
        help='True if this allocation was created automatically by the '
             '"Auto-Allocate After (Years of Service)" rule on its Leave Type, '
             'rather than entered manually or via a Leave Policy.',
    )
    company_id = fields.Many2one('res.company', related='employee_id.company_id', store=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('refused', 'Refused'),
    ], default='draft', required=True, tracking=True)

    @api.depends('allocated_days', 'used_days')
    def _compute_balance(self):
        for allocation in self:
            allocation.balance = allocation.allocated_days - allocation.used_days

    def _compute_display_name(self):
        for allocation in self:
            employee_name = allocation.employee_id.name or _('Unknown Employee')
            leave_type_name = allocation.leave_type_id.name or _('Leave')
            allocation.display_name = f"{employee_name} - {leave_type_name}"

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for allocation in self:
            if allocation.date_to and allocation.date_from and allocation.date_to < allocation.date_from:
                raise ValidationError(_('Valid Until cannot be before Valid From.'))

    def action_confirm(self):
        for allocation in self:
            if allocation.state != 'draft':
                raise UserError(_('Only draft allocations can be confirmed.'))
            allocation.state = 'confirmed'

    def action_refuse(self):
        for allocation in self:
            allocation.state = 'refused'

    def action_reset_to_draft(self):
        for allocation in self:
            allocation.state = 'draft'

    # --- All Employees Leave Balance (OWL dashboard) -----------------------
    @api.model
    def get_leave_balance_overview(self, department_id=None):
        """One bulk read for the whole 'All Employees Leave Balance' grid -
        every employee x every Leave Type, Balance as the cell value. Built
        as a single query pair (employees, then their confirmed
        allocations), never a search per employee/leave-type combination.
        """
        leave_types = self.env['logic.leave.type'].search([], order='name')

        emp_domain = [('active', '=', True)]
        if department_id:
            emp_domain.append(('department_id', '=', department_id))
        employees = self.env['hr.employee'].search(emp_domain, order='name')

        allocations = self.search([
            ('employee_id', 'in', employees.ids),
            ('state', '=', 'confirmed'),
        ])
        balance_map = {}
        for alloc in allocations:
            key = (alloc.employee_id.id, alloc.leave_type_id.id)
            balance_map[key] = balance_map.get(key, 0.0) + alloc.balance

        rows = []
        for employee in employees:
            balances = {}
            total = 0.0
            for lt in leave_types:
                bal = balance_map.get((employee.id, lt.id), 0.0)
                balances[lt.id] = bal
                total += bal
            rows.append({
                'employee_id': employee.id,
                'employee_name': employee.name,
                'department': employee.department_id.name or '',
                'balances': balances,
                'total': total,
            })

        departments = self.env['hr.department'].search_read([], ['id', 'name'], order='name')

        return {
            'leave_types': [{'id': lt.id, 'name': lt.name, 'color': lt.color if 'color' in lt._fields else False}
                             for lt in leave_types],
            'rows': rows,
            'departments': departments,
        }
