# -*- coding: utf-8 -*-
from odoo import fields, models


class LogicShiftLine(models.Model):
    _name = 'logic.shift.line'
    _description = 'Shift Day Line'
    _order = 'weekday'

    shift_id = fields.Many2one('logic.shift', required=True, ondelete='cascade')
    weekday = fields.Selection([
        ('0', 'Monday'),
        ('1', 'Tuesday'),
        ('2', 'Wednesday'),
        ('3', 'Thursday'),
        ('4', 'Friday'),
        ('5', 'Saturday'),
        ('6', 'Sunday'),
    ], required=True)
    is_working = fields.Boolean(string='Working Day', default=True)
    time_from = fields.Float(string='Start Time', default=9.0)
    time_to = fields.Float(string='End Time', default=18.0)

    _sql_constraints = [
        ('shift_weekday_uniq', 'unique(shift_id, weekday)',
         'This shift already has a line for that day of the week.'),
    ]
