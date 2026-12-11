# -*- coding: utf-8 -*-
from odoo import fields, models


class LogicBranch(models.Model):
    _name = 'logic.branch'
    _description = 'Branch'
    _order = 'name'

    name = fields.Char(required=True)
    code = fields.Char(help='Short code for this branch, e.g. used in reports.')
    company_id = fields.Many2one(
        'res.company', string='Company', required=True,
        default=lambda self: self.env.company,
    )
    manager_id = fields.Many2one('hr.employee', string='Branch Manager')
    address = fields.Text()
    active = fields.Boolean(default=True)
    employee_ids = fields.One2many('hr.employee', 'logic_branch_id', string='Employees')
    employee_count = fields.Integer(compute='_compute_employee_count')

    _sql_constraints = [
        ('code_company_uniq', 'unique(code, company_id)',
         'A branch with this code already exists for this company.'),
    ]

    def _compute_employee_count(self):
        for branch in self:
            branch.employee_count = len(branch.employee_ids)
