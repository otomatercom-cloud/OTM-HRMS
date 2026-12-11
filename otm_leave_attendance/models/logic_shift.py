# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

WEEKDAY_LABELS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


class LogicShift(models.Model):
    """Shift configuration.

    Deliberately NOT a full reimplementation of working-time rules: Odoo's
    own resource.calendar already does that (attendance lines, hours per
    day, timezone handling) very well - including DIFFERENT hours on
    different days of the week, which is exactly what this model needs to
    expose. logic.shift is a friendly wrapper around it: HR configures one
    line per weekday (own start/end time, or "not working"), and it
    generates a matching resource.calendar, so the rest of the system
    (Leave Request working-day calculation, the Attendance Dashboard,
    hr_attendance's own late-arrival computation) keeps working unmodified
    - they already read employee.resource_calendar_id.
    """
    _name = 'logic.shift'
    _description = 'Shift'
    _order = 'sequence, name'

    name = fields.Char(required=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)

    shift_type = fields.Selection([
        ('morning', 'Morning'),
        ('evening', 'Evening'),
        ('night', 'Night'),
        ('flexible', 'Flexible'),
        ('mixed', 'Mixed (different times per day)'),
        ('rotational', 'Rotational'),
        ('general', 'General'),
    ], default='general', required=True)

    grace_time = fields.Float(string='Grace Time (Minutes)', default=10.0)
    break_time = fields.Float(string='Break Time (Minutes)', default=60.0)
    min_hours = fields.Float(string='Minimum Hours')
    max_hours = fields.Float(string='Maximum Hours')

    line_ids = fields.One2many('logic.shift.line', 'shift_id', string='Weekly Schedule')

    resource_calendar_id = fields.Many2one(
        'resource.calendar', string='Working Schedule', readonly=True, copy=False,
        help='Generated from the Weekly Schedule below via the "Generate / Update Schedule" button.',
    )
    employee_ids = fields.One2many('hr.employee', 'logic_shift_id', string='Assigned Employees')
    employee_count = fields.Integer(compute='_compute_employee_count')

    def _compute_employee_count(self):
        for shift in self:
            shift.employee_count = len(shift.employee_ids)

    @api.constrains('min_hours', 'max_hours')
    def _check_hours(self):
        for shift in self:
            if shift.min_hours and shift.max_hours and shift.min_hours > shift.max_hours:
                raise ValidationError(_('Minimum Hours cannot exceed Maximum Hours for "%s".') % shift.name)

    @api.model_create_multi
    def create(self, vals_list):
        shifts = super().create(vals_list)
        for shift in shifts:
            if not shift.line_ids:
                shift.action_reset_default_lines()
        return shifts

    def action_reset_default_lines(self):
        """(Re)populate all seven weekday lines with sensible defaults
        (Mon-Fri 09:00-18:00 working, Sat/Sun off) - a starting point HR
        then edits per day for anything that isn't a plain uniform shift.
        """
        for shift in self:
            shift.line_ids.unlink()
            self.env['logic.shift.line'].create([{
                'shift_id': shift.id,
                'weekday': str(index),
                'is_working': index < 5,
                'time_from': 9.0,
                'time_to': 18.0,
            } for index in range(7)])

    def action_generate_schedule(self):
        for shift in self:
            working_lines = shift.line_ids.filtered('is_working')
            if not working_lines:
                raise UserError(_('Add at least one working day to the Weekly Schedule for "%s" before generating.') % shift.name)
            for line in working_lines:
                if line.time_to <= line.time_from:
                    raise UserError(_(
                        'End Time must be after Start Time for %s on "%s".'
                    ) % (dict(line._fields['weekday'].selection).get(line.weekday), shift.name))

            attendance_vals = [(5, 0, 0)]  # clear existing lines if updating
            for line in working_lines.sorted('weekday'):
                attendance_vals.append((0, 0, {
                    'name': '%s - %s' % (shift.name, WEEKDAY_LABELS[int(line.weekday)]),
                    'dayofweek': line.weekday,
                    'hour_from': line.time_from,
                    'hour_to': line.time_to,
                }))

            if shift.resource_calendar_id:
                shift.resource_calendar_id.write({'attendance_ids': attendance_vals})
            else:
                shift.resource_calendar_id = self.env['resource.calendar'].create({
                    'name': _('Shift: %s') % shift.name,
                    'company_id': shift.company_id.id,
                    'attendance_ids': attendance_vals,
                }).id

            # employee_ids._sync_from_shift() only ever fires when an
            # employee's OWN logic_shift_id is written (assignment
            # changed) - it does NOT fire just because the shift's own
            # schedule was edited afterward. Without this, anyone already
            # on this shift keeps whatever office_start_time/target_hours
            # was correct at the moment they were assigned, silently
            # going stale every time the shift's actual times change.
            if shift.employee_ids:
                shift.employee_ids._sync_from_shift()

    def _get_reference_start_time(self):
        """A single "office start time" for late-arrival detection
        (attendance_live_counter's is_late computation only understands
        ONE start time per employee, not a different one per day). Uses
        the EARLIEST start time among working days as a sane baseline
        for a mixed-times shift, rather than pretending a single uniform
        time still applies.
        """
        self.ensure_one()
        working_lines = self.line_ids.filtered('is_working')
        return min(working_lines.mapped('time_from')) if working_lines else 9.0
