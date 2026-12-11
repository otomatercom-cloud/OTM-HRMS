# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrEmployeeShift(models.Model):
    """Assigning a Shift to an employee automatically keeps two EXISTING
    fields in sync, rather than introducing a third, competing notion of
    "working hours":
      * resource_calendar_id (core Odoo) - already what Leave Request's
        working-day calculation and the Attendance Dashboard read.
      * attendance_office_start_time (attendance_live_counter) - already
        what hr.attendance's late-arrival computation reads.
    This means assigning a shift "just works" everywhere else in the
    system without those other modules needing to know Shifts exist.
    """
    _inherit = 'hr.employee'

    logic_shift_id = fields.Many2one('logic.shift', string='Shift')

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        employees.filtered(lambda e: e.logic_shift_id)._sync_from_shift()
        return employees

    def write(self, vals):
        result = super().write(vals)
        if 'logic_shift_id' in vals:
            self._sync_from_shift()
        return result

    def _sync_from_shift(self):
        for employee in self:
            shift = employee.logic_shift_id
            if not shift:
                continue
            values = {}
            if shift.resource_calendar_id:
                values['resource_calendar_id'] = shift.resource_calendar_id.id
            if 'attendance_office_start_time' in employee._fields:
                values['attendance_office_start_time'] = shift._get_reference_start_time() + (shift.grace_time / 60.0)
            if 'attendance_target_hours' in employee._fields and shift.min_hours:
                values['attendance_target_hours'] = shift.min_hours
            if values:
                employee.write(values)

    @api.onchange('logic_shift_id')
    def _onchange_logic_shift_id(self):
        if self.logic_shift_id and self.logic_shift_id.resource_calendar_id:
            self.resource_calendar_id = self.logic_shift_id.resource_calendar_id
