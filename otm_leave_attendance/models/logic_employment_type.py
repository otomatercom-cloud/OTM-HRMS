# -*- coding: utf-8 -*-
from odoo import fields, models


class LogicEmploymentType(models.Model):
    """A simple, self-contained employment-type tag (Permanent, Contract,
    Intern, Probation, ...), used to restrict Leave Types and Leave
    Policies. Deliberately NOT reusing Odoo's hr.contract.type: that model
    lives in the 'hr_contract' addon, which isn't guaranteed to be present
    on every Odoo Community install (Payroll/Contracts may not be
    installed). Keeping our own model here means this module never
    depends on optional addons it doesn't strictly need.
    """
    _name = 'logic.employment.type'
    _description = 'Employment Type'
    _order = 'sequence, name'

    name = fields.Char(required=True)
    code = fields.Char()
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    _sql_constraints = [
        ('name_uniq', 'unique(name)', 'An employment type with this name already exists.'),
    ]
