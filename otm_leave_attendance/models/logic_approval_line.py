# -*- coding: utf-8 -*-
from odoo import fields, models


class LogicApprovalLine(models.Model):
    """One instantiated approval step belonging to a specific document
    (a Leave Request, an Attendance Regularization request, etc. - added
    in later phases). Kept generic and polymorphic (res_model/res_id,
    the same pattern used by mail.message/mail.activity) so any model
    that includes logic.approval.mixin can reuse this single table
    instead of every feature module inventing its own approval-line model.
    """
    _name = 'logic.approval.line'
    _description = 'Approval Line'
    _order = 'res_model, res_id, sequence, id'

    res_model = fields.Char(required=True, index=True)
    res_id = fields.Integer(required=True, index=True)
    sequence = fields.Integer(default=10)
    level_name = fields.Char(help='Label of the approval level this step came from, e.g. "Department Head".')
    approver_id = fields.Many2one('res.users', string='Approver', required=True)
    state = fields.Selection([
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('sent_back', 'Sent Back'),
        ('skipped', 'Skipped'),
    ], default='pending', required=True)
    comment = fields.Text()
    action_date = fields.Datetime()
