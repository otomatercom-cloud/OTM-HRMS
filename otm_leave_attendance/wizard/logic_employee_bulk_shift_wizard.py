# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class LogicEmployeeBulkShiftWizard(models.TransientModel):
    """Bulk-assign a Shift to multiple employees at once - selectable from
    the Employees list view (select rows > Actions > Set Shift). Writing
    logic_shift_id triggers hr_employee_shift.py's existing sync logic
    (resource_calendar_id / attendance_office_start_time / attendance_target_hours)
    for each employee automatically - nothing extra needed here.
    """
    _name = 'logic.employee.bulk.shift.wizard'
    _description = 'Bulk Assign Shift'

    employee_ids = fields.Many2many('hr.employee', string='Employees', required=True)
    shift_id = fields.Many2one('logic.shift', string='Shift', required=True)

    def action_apply(self):
        self.ensure_one()
        if not self.employee_ids:
            raise UserError(_('No employees selected.'))
        self.employee_ids.write({'logic_shift_id': self.shift_id.id})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Shift Assigned'),
                'message': _('%d employee(s) assigned to "%s".') % (len(self.employee_ids), self.shift_id.name),
                'type': 'success',
            },
        }
