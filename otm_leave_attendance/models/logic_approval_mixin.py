# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class LogicApprovalMixin(models.AbstractModel):
    """Generic, unlimited-level approval workflow engine.

    Any concrete model (hr.leave request in Phase 3, attendance
    regularization in Phase 5, ...) inherits this mixin and only needs to
    implement two small hooks:

      * _get_approval_levels(): return the ordered logic.approval.level
        recordset that applies to this specific record (e.g. read from
        its Leave Type's configured chain).
      * _on_approval_complete() / _on_approval_rejected(): what happens
        once the whole chain is done (e.g. mark the leave as confirmed,
        deduct the balance) - overridden by the concrete model.

    Everything else (submitting, walking the chain one approver at a
    time, rejecting, sending back, the full audit trail) is handled here
    once, so every future approval-driven feature reuses the exact same,
    already-tested engine instead of re-implementing its own state
    machine.
    """
    _name = 'logic.approval.mixin'
    _description = 'Multi-Level Approval Workflow Mixin'

    approval_state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('in_approval', 'In Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('sent_back', 'Sent Back'),
        ('cancelled', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False)

    approval_line_ids = fields.One2many(
        'logic.approval.line', 'res_id',
        domain=lambda self: [('res_model', '=', self._name)],
        string='Approval Trail',
    )

    # --- Hooks concrete models override -----------------------------------
    def _get_approval_levels(self):
        """Return the ordered logic.approval.level recordset that applies
        to this record. Base implementation has no levels (auto-approve);
        concrete models override this to read their own configuration.
        """
        self.ensure_one()
        return self.env['logic.approval.level']

    def _on_approval_complete(self):
        """Hook called once every level has approved. Override in the
        concrete model (e.g. to confirm the leave and deduct balance)."""
        return True

    def _on_approval_rejected(self, line):
        """Hook called when any approver rejects. Override in the
        concrete model (e.g. to release a held leave balance)."""
        return True

    def _resolve_approver(self, level):
        """Resolve a logic.approval.level configuration row to an actual
        res.users for THIS record. Concrete models with an employee_id
        field automatically get manager/department-head resolution;
        override to customize further.
        """
        self.ensure_one()
        if level.approver_type == 'specific_user':
            return level.approver_user_id
        employee = self['employee_id'] if 'employee_id' in self._fields else self.env['hr.employee']
        if level.approver_type == 'manager':
            return employee.parent_id.user_id if employee and employee.parent_id else self.env['res.users']
        if level.approver_type == 'department_head':
            dept_manager = employee.department_id.manager_id if employee and employee.department_id else False
            return dept_manager.user_id if dept_manager else self.env['res.users']
        if level.approver_type == 'group' and level.approver_group_id:
            # all_user_ids (not user_ids): includes people who belong to
            # this group via IMPLICATION too - e.g. an HR Manager should
            # count as an eligible "HR Executive" approver, not just users
            # explicitly, directly assigned to that exact group.
            return level.approver_group_id.all_user_ids[:1]
        return self.env['res.users']

    def _notify_current_approver(self):
        """Hook for actual notification (activity/email/Telegram, added in
        later phases). No-op placeholder is intentionally NOT silent: it
        logs an activity via mail.activity.mixin if the concrete model
        supports it, so Phase 1 is already functional end-to-end.
        """
        self.ensure_one()
        line = self._get_current_pending_line()
        if not line or 'activity_schedule' not in dir(self):
            return True
        self.activity_schedule(
            'mail.mail_activity_data_todo',
            summary=_('Approval required: %s') % (line.level_name or self._description),
            user_id=line.approver_id.id,
        )
        return True

    def _get_current_pending_line(self):
        self.ensure_one()
        return self.approval_line_ids.filtered(lambda l: l.state == 'pending').sorted('sequence')[:1]

    # --- Public workflow actions --------------------------------------------
    def action_submit_for_approval(self):
        for record in self:
            if record.approval_state != 'draft':
                raise UserError(_('Only draft records can be submitted for approval.'))
            levels = record._get_approval_levels()
            lines_vals = []
            for level in levels:
                approver = record._resolve_approver(level)
                if approver:
                    lines_vals.append((0, 0, {
                        'res_model': record._name,
                        'sequence': level.sequence,
                        'level_name': level.name,
                        'approver_id': approver.id,
                        'state': 'pending',
                    }))
            if not lines_vals:
                record.approval_state = 'approved'
                record._on_approval_complete()
                continue
            record.write({
                'approval_line_ids': lines_vals,
                'approval_state': 'in_approval',
            })
            record._notify_current_approver()

    def action_approve(self, comment=None):
        for record in self:
            line = record._get_current_pending_line()
            if not line:
                raise UserError(_('There is no pending approval step on this record.'))
            if self.env.user != line.approver_id and not self.env.user.has_group('otm_leave_attendance.group_administrator'):
                raise UserError(_('You are not the current approver for this record.'))
            line.write({'state': 'approved', 'comment': comment, 'action_date': fields.Datetime.now()})
            next_line = record._get_current_pending_line()
            if next_line:
                record._notify_current_approver()
            else:
                record.approval_state = 'approved'
                record._on_approval_complete()

    def action_reject(self, comment=None):
        for record in self:
            line = record._get_current_pending_line()
            if not line:
                raise UserError(_('There is no pending approval step on this record.'))
            if self.env.user != line.approver_id and not self.env.user.has_group('otm_leave_attendance.group_administrator'):
                raise UserError(_('You are not the current approver for this record.'))
            line.write({'state': 'rejected', 'comment': comment, 'action_date': fields.Datetime.now()})
            record.approval_line_ids.filtered(lambda l: l.state == 'pending').write({'state': 'skipped'})
            record.approval_state = 'rejected'
            record._on_approval_rejected(line)

    def action_send_back(self, comment=None):
        for record in self:
            line = record._get_current_pending_line()
            if not line:
                raise UserError(_('There is no pending approval step on this record.'))
            if self.env.user != line.approver_id and not self.env.user.has_group('otm_leave_attendance.group_administrator'):
                raise UserError(_('You are not the current approver for this record.'))
            line.write({'state': 'sent_back', 'comment': comment, 'action_date': fields.Datetime.now()})
            record.approval_line_ids.filtered(lambda l: l.state == 'pending').write({'state': 'skipped'})
            record.approval_state = 'sent_back'

    def action_reset_to_draft(self):
        for record in self:
            record.approval_line_ids.unlink()
            record.approval_state = 'draft'

    def action_cancel_approval(self):
        for record in self:
            record.approval_line_ids.filtered(lambda l: l.state == 'pending').write({'state': 'skipped'})
            record.approval_state = 'cancelled'
