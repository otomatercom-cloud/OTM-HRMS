# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class LogicLeaveRequest(models.Model):
    """Employee-facing leave application.

    Inherits logic.approval.mixin (Phase 1) for the whole submit -> walk
    the configured approval chain -> approved/rejected lifecycle - this
    model only implements the three hooks the mixin expects
    (_get_approval_levels, _on_approval_complete, _on_approval_rejected)
    plus its own domain-specific validation and duration calculation.
    """
    _name = 'logic.leave.request'
    _description = 'Leave Request'
    _inherit = ['logic.approval.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, id desc'

    employee_id = fields.Many2one(
        'hr.employee', required=True, tracking=True,
        default=lambda self: self.env.user.employee_id,
    )
    leave_type_id = fields.Many2one('logic.leave.type', required=True, string='Leave Type', tracking=True)
    date_from = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    day_type = fields.Selection([
        ('full', 'Full Day(s)'),
        ('first_half', 'First Half'),
        ('second_half', 'Second Half'),
    ], default='full', required=True)
    is_hourly = fields.Boolean(string='Hourly Leave')
    hour_from = fields.Float(string='From (Hour)')
    hour_to = fields.Float(string='To (Hour)')
    number_of_days = fields.Float(compute='_compute_number_of_days', store=True, string='Days')

    reason = fields.Text(string='Comment / Note', required=True)
    attachment = fields.Binary(string='Attachment', attachment=True)
    attachment_filename = fields.Char()
    is_emergency = fields.Boolean(string='Emergency')
    notify_ids = fields.Many2many('res.users', string='Notify To')

    allocation_id = fields.Many2one(
        'logic.leave.allocation', string='Deducted From', readonly=True, copy=False,
        help='The allocation these days were deducted from once approved.',
    )
    company_id = fields.Many2one('res.company', related='employee_id.company_id', store=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')
    approval_status_summary = fields.Char(compute='_compute_approval_status_summary')

    def _compute_approval_status_summary(self):
        for request in self:
            if request.approval_state == 'approved':
                request.approval_status_summary = _('Approved')
            elif request.approval_state == 'rejected':
                request.approval_status_summary = _('Rejected')
            elif request.approval_state == 'sent_back':
                request.approval_status_summary = _('Sent Back')
            elif request.approval_state == 'cancelled':
                request.approval_status_summary = _('Cancelled')
            elif request.approval_state == 'draft':
                request.approval_status_summary = _('Draft')
            else:
                line = request._get_current_pending_line()
                request.approval_status_summary = _('Waiting on %s') % line.approver_id.name if line else _('Submitted')
    leave_type_allows_hourly = fields.Boolean(related='leave_type_id.allow_hourly')
    leave_type_allows_half_day = fields.Boolean(related='leave_type_id.allow_half_day')

    # --- Compute methods -----------------------------------------------------
    @api.depends('date_from', 'date_to', 'day_type', 'employee_id', 'is_hourly', 'hour_from', 'hour_to')
    def _compute_number_of_days(self):
        for request in self:
            if not request.date_from or not request.date_to or not request.employee_id:
                request.number_of_days = 0.0
                continue
            if request.is_hourly and request.hour_to > request.hour_from:
                calendar = request.employee_id.resource_calendar_id
                hours_per_day = calendar.hours_per_day if calendar and calendar.hours_per_day else 8.0
                request.number_of_days = (request.hour_to - request.hour_from) / hours_per_day
                continue
            if request.day_type in ('first_half', 'second_half'):
                request.number_of_days = 0.5
                continue
            request.number_of_days = request._count_working_days(request.date_from, request.date_to)

    def _compute_can_approve(self):
        for request in self:
            line = request._get_current_pending_line()
            request.can_approve = bool(line and line.approver_id == self.env.user)

    # --- Working-day calculation -------------------------------------------
    # Delegates to hr.employee's shared helpers (see
    # models/hr_employee_attendance.py, Phase 4) so this logic lives in
    # exactly one place - also used by the Attendance Dashboard.
    def _count_working_days(self, date_from, date_to):
        self.ensure_one()
        working_weekdays = self.employee_id._get_working_weekdays()
        holiday_dates = self.employee_id._get_holiday_dates(date_from, date_to)

        count = 0.0
        current = date_from
        while current <= date_to:
            if current.weekday() in working_weekdays and current not in holiday_dates:
                count += 1.0
            current += timedelta(days=1)
        return count

    # --- Balance helpers -------------------------------------------------------
    def _get_available_balance(self):
        self.ensure_one()
        allocations = self.env['logic.leave.allocation'].search([
            ('employee_id', '=', self.employee_id.id),
            ('leave_type_id', '=', self.leave_type_id.id),
            ('state', '=', 'confirmed'),
            ('date_from', '<=', self.date_to),
            '|', ('date_to', '=', False), ('date_to', '>=', self.date_from),
        ])
        total_balance = sum(allocations.mapped('balance'))
        other_pending = self.search([
            ('employee_id', '=', self.employee_id.id),
            ('leave_type_id', '=', self.leave_type_id.id),
            ('approval_state', 'in', ['submitted', 'in_approval']),
            ('id', '!=', self.id),
        ])
        return total_balance - sum(other_pending.mapped('number_of_days'))

    def _find_allocation_to_deduct(self):
        self.ensure_one()
        return self.env['logic.leave.allocation'].search([
            ('employee_id', '=', self.employee_id.id),
            ('leave_type_id', '=', self.leave_type_id.id),
            ('state', '=', 'confirmed'),
            ('date_from', '<=', self.date_to),
            '|', ('date_to', '=', False), ('date_to', '>=', self.date_from),
        ], order='date_from', limit=1)

    # --- Constraints -----------------------------------------------------------
    @api.constrains('date_from', 'date_to')
    def _check_date_range(self):
        for request in self:
            if request.date_to < request.date_from:
                raise ValidationError(_('The To Date cannot be before the From Date.'))

    # --- Submission validation ---------------------------------------------
    def _check_before_submit(self):
        self.ensure_one()
        leave_type = self.leave_type_id
        employee = self.employee_id
        today = fields.Date.context_today(self)

        if leave_type.requires_attachment and not self.attachment:
            raise UserError(_('An attachment is required for %s.') % leave_type.name)

        if leave_type.gender_restriction != 'all' and employee.gender and employee.gender != leave_type.gender_restriction:
            raise UserError(_('%s is restricted based on gender.') % leave_type.name)

        if leave_type.department_ids and employee.department_id not in leave_type.department_ids:
            raise UserError(_('%s is not applicable to your department.') % leave_type.name)

        if leave_type.employment_type_ids and employee.logic_employment_type_id not in leave_type.employment_type_ids:
            raise UserError(_('%s is not applicable to your employment type.') % leave_type.name)

        if leave_type.notice_period_days and (self.date_from - today).days < leave_type.notice_period_days:
            raise UserError(_(
                '%s requires at least %d day(s) advance notice.'
            ) % (leave_type.name, leave_type.notice_period_days))

        if leave_type.restrict_during_probation and employee.logic_probation_end_date and employee.logic_probation_end_date >= today:
            raise UserError(_('%s cannot be applied for while on probation.') % leave_type.name)

        if leave_type.min_days and self.number_of_days and self.number_of_days < leave_type.min_days:
            raise UserError(_(
                '%s requires a minimum of %.2f day(s) per request.'
            ) % (leave_type.name, leave_type.min_days))

        if leave_type.max_days and self.number_of_days > leave_type.max_days:
            raise UserError(_(
                '%s allows a maximum of %.2f day(s) per request.'
            ) % (leave_type.name, leave_type.max_days))

        if not leave_type.allow_negative_balance:
            available = self._get_available_balance()
            if self.number_of_days > available:
                raise UserError(_(
                    'Insufficient leave balance for %s. Available: %.2f, Requested: %.2f'
                ) % (leave_type.name, available, self.number_of_days))

        overlapping = self.search([
            ('employee_id', '=', employee.id),
            ('id', '!=', self.id),
            ('approval_state', 'not in', ['rejected', 'cancelled']),
            ('date_from', '<=', self.date_to),
            ('date_to', '>=', self.date_from),
        ])
        if overlapping:
            raise UserError(_(
                'This request overlaps with an existing leave request (%s).'
            ) % overlapping[0].display_name)

    # --- Mixin hooks -----------------------------------------------------------
    def _get_approval_levels(self):
        self.ensure_one()
        return self.leave_type_id.approval_level_ids.sorted('sequence')

    def _notify_current_approver(self):
        super()._notify_current_approver()
        line = self._get_current_pending_line()
        if line:
            self.message_post(body=_(
                'Waiting for approval from %s (%s).'
            ) % (line.approver_id.name, line.level_name or ''))
        return True

    def _on_approval_complete(self):
        super()._on_approval_complete()
        for request in self:
            allocation = request._find_allocation_to_deduct()
            if allocation:
                # sudo(): only HR Executives+ have write access to
                # logic.leave.allocation (see ir.model.access.csv), but
                # approval can legitimately complete as someone below that
                # level - a Reporting Manager approving the final step of a
                # chain, or even the employee themselves if their Leave
                # Type has no approval chain configured at all (auto-
                # approves instantly on submit). The approval workflow
                # itself (logic.approval.mixin) is the real authorization
                # gate here, already enforced before this hook ever runs.
                allocation.sudo().write({'used_days': allocation.used_days + request.number_of_days})
                request.allocation_id = allocation.id
            request.message_post(body=_('Leave request approved.'))
        return True

    def _on_approval_rejected(self, line):
        super()._on_approval_rejected(line)
        self.message_post(body=_(
            'Leave request rejected by %s.%s'
        ) % (line.approver_id.name, (' ' + line.comment) if line.comment else ''))
        return True

    # --- Public actions ----------------------------------------------------
    def _compute_display_name(self):
        for request in self:
            employee_name = request.employee_id.name or _('Unknown Employee')
            leave_type_name = request.leave_type_id.name or _('Leave')
            request.display_name = f"{employee_name} - {leave_type_name}"
    def action_submit_for_approval(self):
        for request in self:
            request._check_before_submit()
        result = super().action_submit_for_approval()
        for request in self:
            if request.notify_ids:
                request.message_subscribe(partner_ids=request.notify_ids.mapped('partner_id').ids)
            request.message_post(body=_('Leave request submitted for approval.'))
        return result

    def action_cancel(self):
        for request in self:
            if request.approval_state == 'approved' and request.allocation_id:
                # sudo(): see the matching comment in _on_approval_complete -
                # cancelling an approved leave should release its balance
                # regardless of whether the CALLER has raw write access to
                # logic.leave.allocation.
                request.allocation_id.sudo().write({
                    'used_days': request.allocation_id.used_days - request.number_of_days,
                })
                request.allocation_id = False
            request.approval_line_ids.filtered(lambda l: l.state == 'pending').write({'state': 'skipped'})
            request.approval_state = 'cancelled'
            request.message_post(body=_('Leave request cancelled.'))
