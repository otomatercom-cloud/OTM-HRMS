# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class LogicRegularizationRequest(models.Model):
    """Attendance correction request - Late Entry / Early Exit / Missing
    Check In / Missing Check Out / Forgot Punch / general Correction.

    Inherits logic.approval.mixin (Phase 1) exactly like Leave Request
    does: this model only implements the hooks, the walk-the-chain engine
    itself is untouched and shared.
    """
    _name = 'logic.regularization.request'
    _description = 'Attendance Regularization Request'
    _inherit = ['logic.approval.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'attendance_date desc, id desc'

    employee_id = fields.Many2one(
        'hr.employee', required=True, tracking=True,
        default=lambda self: self.env.user.employee_id,
    )
    attendance_date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    regularization_type = fields.Selection([
        ('late_entry', 'Late Entry'),
        ('early_exit', 'Early Exit'),
        ('missing_check_in', 'Missing Check In'),
        ('missing_check_out', 'Missing Check Out'),
        ('forgot_punch', 'Forgot Punch'),
        ('correction', 'Attendance Correction'),
    ], required=True, default='correction', tracking=True)

    attendance_id = fields.Many2one(
        'hr.attendance', string='Existing Attendance Record',
        help='Leave empty if there is no punch at all for that day (Missing Check In/Out).',
    )
    requested_check_in = fields.Datetime(string='Requested Check In')
    requested_check_out = fields.Datetime(string='Requested Check Out')
    reason = fields.Text(required=True)
    company_id = fields.Many2one('res.company', related='employee_id.company_id', store=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')

    def _compute_can_approve(self):
        for request in self:
            line = request._get_current_pending_line()
            request.can_approve = bool(line and line.approver_id == self.env.user)

    @api.constrains('requested_check_in', 'requested_check_out')
    def _check_requested_times(self):
        for request in self:
            if request.requested_check_in and request.requested_check_out \
                    and request.requested_check_out <= request.requested_check_in:
                raise ValidationError(_('Requested Check Out must be after Requested Check In.'))

    def _check_before_submit(self):
        self.ensure_one()
        if not self.requested_check_in and not self.requested_check_out:
            raise UserError(_('Please provide at least a Requested Check In or Check Out time.'))
        if self.regularization_type in ('missing_check_in', 'missing_check_out') and self.attendance_id:
            raise UserError(_(
                '"%s" should not reference an existing attendance record - use "Attendance Correction" instead.'
            ) % dict(self._fields['regularization_type'].selection).get(self.regularization_type))

    # --- Mixin hooks -----------------------------------------------------------
    def _get_approval_levels(self):
        self.ensure_one()
        return self.employee_id.company_id.logic_regularization_approval_level_ids.sorted('sequence')

    def _on_approval_complete(self):
        super()._on_approval_complete()
        for request in self:
            Attendance = self.env['hr.attendance'].sudo()
            if request.attendance_id:
                request.attendance_id.sudo().write({
                    'check_in': request.requested_check_in or request.attendance_id.check_in,
                    'check_out': request.requested_check_out or request.attendance_id.check_out,
                })
            else:
                Attendance.create({
                    'employee_id': request.employee_id.id,
                    'check_in': request.requested_check_in,
                    'check_out': request.requested_check_out or False,
                })
            request.message_post(body=_('Regularization approved and attendance record updated.'))
        return True

    def _on_approval_rejected(self, line):
        super()._on_approval_rejected(line)
        self.message_post(body=_(
            'Regularization request rejected by %s.%s'
        ) % (line.approver_id.name, (' ' + line.comment) if line.comment else ''))
        return True

    def action_submit_for_approval(self):
        for request in self:
            request._check_before_submit()
        result = super().action_submit_for_approval()
        for request in self:
            request.message_post(body=_('Regularization request submitted for approval.'))
        return result

    def _compute_display_name(self):
        for request in self:
            employee_name = request.employee_id.name or _('Unknown Employee')
            date_label = fields.Date.to_string(request.attendance_date) if request.attendance_date else ''
            request.display_name = f"{employee_name} - {date_label}".strip(' -')

    def action_cancel(self):
        for request in self:
            request.approval_line_ids.filtered(lambda l: l.state == 'pending').write({'state': 'skipped'})
            request.approval_state = 'cancelled'
            request.message_post(body=_('Regularization request cancelled.'))
