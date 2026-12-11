# -*- coding: utf-8 -*-
from odoo import fields, models


class HrEmployeePublic(models.Model):
    """See attendance_live_counter's matching hr_employee_public.py for the
    full explanation: hr.employee.public is a dynamically-generated SQL
    VIEW, and a field only appears in it if it's re-declared on this model
    too, not just on hr.employee itself.
    """
    _inherit = 'hr.employee.public'

    logic_branch_id = fields.Many2one('logic.branch', readonly=True)
    logic_employment_type_id = fields.Many2one('logic.employment.type', readonly=True)
    logic_probation_days = fields.Integer(readonly=True)
    logic_probation_end_date = fields.Date(readonly=True)
    logic_shift_id = fields.Many2one('logic.shift', readonly=True)
    logic_joining_date = fields.Date(readonly=True)
