# -*- coding: utf-8 -*-
from odoo import fields, models


class LogicLeaveType(models.Model):
    _inherit = 'logic.leave.type'

    payroll_leave_type_id = fields.Many2one(
        'hr.leave.type', string='Payroll Time Off Type',
        help='Maps this Leave Type to an equivalent core Time Off Type, so '
             'approved requests of this Leave Type automatically sync to a '
             'matching hr.leave record that Payroll (hr_payroll_community) '
             'already knows how to read for worked-days calculations. '
             'Leave blank if this Leave Type should NOT affect payroll '
             '(e.g. an internal-only leave type with no salary impact). '
             'On the core Time Off Type itself, set "Requires allocation" '
             'to No - balance checking stays entirely inside this Leave '
             'Type\'s own allocations, not duplicated in the core system.',
    )
