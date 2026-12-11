# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class LogicEmployeeBulkLeaveAllocationWizard(models.TransientModel):
    """Bulk-create Leave Allocations for multiple employees at once -
    selectable from the Employees list view (select rows > Actions >
    Set Leave Allocation). A quicker, more direct alternative to setting
    up a full Leave Policy (Phase 2) when you just need to grant the same
    allocation to a handful of people right now.

    Allocations created here go straight to state='confirmed' (this is a
    deliberate, direct HR action - "set" means "done"), unlike Leave
    Policy's own bulk-apply which leaves them in 'draft' for review.
    """
    _name = 'logic.employee.bulk.leave.allocation.wizard'
    _description = 'Bulk Set Leave Allocation'

    employee_ids = fields.Many2many('hr.employee', string='Employees', required=True)
    leave_type_id = fields.Many2one('logic.leave.type', string='Leave Type', required=True)
    allocated_days = fields.Float(string='Allocated Days', required=True, default=0.0)
    date_from = fields.Date(string='Valid From', required=True, default=fields.Date.context_today)
    date_to = fields.Date(string='Valid Until')

    def action_apply(self):
        self.ensure_one()
        if not self.employee_ids:
            raise UserError(_('No employees selected.'))

        allocation_model = self.env['logic.leave.allocation']
        created = self.env['logic.leave.allocation']
        skipped = 0

        for employee in self.employee_ids:
            existing = allocation_model.search([
                ('employee_id', '=', employee.id),
                ('leave_type_id', '=', self.leave_type_id.id),
                ('date_from', '=', self.date_from),
            ], limit=1)
            if existing:
                skipped += 1
                continue
            created |= allocation_model.create({
                'employee_id': employee.id,
                'leave_type_id': self.leave_type_id.id,
                'allocated_days': self.allocated_days,
                'date_from': self.date_from,
                'date_to': self.date_to,
                'state': 'confirmed',
            })

        message = _('%d allocation(s) created.') % len(created)
        if skipped:
            message += ' ' + _('%d skipped (already existed).') % skipped

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Leave Allocation Set'),
                'message': message,
                'type': 'success' if created else 'warning',
            },
        }
