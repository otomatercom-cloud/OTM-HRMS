# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class LogicApprovalLevel(models.Model):
    """A single configurable step in an approval chain: 'Reporting Manager',
    then 'Department Head', then a specific named person, etc. Later
    phases (Leave Type, in Phase 2) attach an ordered set of these via a
    one2many, giving each Leave Type its own independent approval chain
    as required by the spec ("Each Leave Type can have its own workflow").
    """
    _name = 'logic.approval.level'
    _description = 'Approval Level Configuration'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    approver_type = fields.Selection([
        ('manager', 'Reporting Manager'),
        ('department_head', 'Department Head'),
        ('specific_user', 'Specific User'),
        ('group', 'Security Group'),
    ], required=True, default='manager')
    approver_user_id = fields.Many2one('res.users', string='Specific Approver')
    approver_group_id = fields.Many2one('res.groups', string='Approver Group')
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Company', default=lambda self: self.env.company,
    )

    @api.constrains('approver_type', 'approver_user_id', 'approver_group_id')
    def _check_approver_config(self):
        for level in self:
            if level.approver_type == 'specific_user' and not level.approver_user_id:
                raise ValidationError(_(
                    'Approval level "%s" is set to "Specific User" but no user is selected.'
                ) % level.name)
            if level.approver_type == 'group' and not level.approver_group_id:
                raise ValidationError(_(
                    'Approval level "%s" is set to "Security Group" but no group is selected.'
                ) % level.name)
