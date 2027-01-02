# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class LogicLeavePolicy(models.Model):
    _name = 'logic.leave.policy'
    _description = 'Leave Policy'
    _order = 'name'

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    department_ids = fields.Many2many(
        'hr.department', string='Applicable Departments', help='Leave empty to apply to all departments.',
    )
    employment_type_ids = fields.Many2many(
        'logic.employment.type', string='Applicable Employment Types', help='Leave empty to apply to all employment types.',
    )
    line_ids = fields.One2many('logic.leave.policy.line', 'policy_id', string='Leave Type Allocations')
    employee_ids = fields.Many2many('hr.employee', string='Apply To Employees')

    def action_apply_to_employees(self):
        self.ensure_one()
        if not self.employee_ids:
            raise UserError(_('Please select at least one employee to apply this policy to.'))
        if not self.line_ids:
            raise UserError(_('This policy has no Leave Type Allocations configured.'))

        allocation_model = self.env['logic.leave.allocation']
        created = self.env['logic.leave.allocation']
        today = fields.Date.context_today(self)

        for employee in self.employee_ids:
            for line in self.line_ids:
                date_from = line.date_from or today
                existing = allocation_model.search([
                    ('employee_id', '=', employee.id),
                    ('leave_type_id', '=', line.leave_type_id.id),
                    ('date_from', '=', date_from),
                ], limit=1)
                if existing:
                    continue
                created |= allocation_model.create({
                    'employee_id': employee.id,
                    'leave_type_id': line.leave_type_id.id,
                    'allocated_days': line.allocated_days,
                    'date_from': date_from,
                    'date_to': line.date_to,
                    'policy_id': self.id,
                    'state': 'confirmed',
                })

        if not created:
            raise UserError(_('No new allocations were created - matching allocations already exist.'))

        return {
            'type': 'ir.actions.act_window',
            'name': _('Created Allocations'),
            'res_model': 'logic.leave.allocation',
            'view_mode': 'list,form',
            'domain': [('id', 'in', created.ids)],
        }


class LogicLeavePolicyLine(models.Model):
    _name = 'logic.leave.policy.line'
    _description = 'Leave Policy Line'
    _order = 'sequence, id'

    policy_id = fields.Many2one('logic.leave.policy', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    leave_type_id = fields.Many2one('logic.leave.type', required=True, string='Leave Type')
    allocated_days = fields.Float(string='Allocated Days', required=True, default=0.0)
    date_from = fields.Date(string='Valid From')
    date_to = fields.Date(string='Valid To')

    _sql_constraints = [
        ('policy_leave_type_uniq', 'unique(policy_id, leave_type_id)',
         'This leave type is already part of this policy.'),
    ]
