# -*- coding: utf-8 -*-
from odoo import api, fields, models

# Standard iclock punch status codes.
_IN_CODES = {'0', '3', '4'}
_OUT_CODES = {'1', '2', '5'}


class OtmIclockLog(models.Model):
    _name = 'otm.iclock.log'
    _description = 'Door Entry/Exit Log'
    _order = 'punch_time desc, id desc'

    device_id = fields.Many2one('otm.iclock.device', required=True, ondelete='cascade', index=True)
    pin = fields.Char(string='Device ID (PIN)', required=True, index=True)
    employee_id = fields.Many2one('hr.employee', index=True)
    person_name = fields.Char(compute='_compute_person_name', string='Name')
    punch_time = fields.Datetime(required=True, index=True)
    status_code = fields.Char(help='Raw status code sent by the device.')
    direction = fields.Selection([('in', 'Entry'), ('out', 'Exit'), ('unknown', 'Unknown')],
                                 default='unknown')
    verify_mode = fields.Char(help='Raw verify-mode code (face/finger/palm/card/password).')
    ref = fields.Char(index=True, copy=False)

    _ref_unique = models.Constraint('unique(ref)', 'Duplicate door log line.')

    @api.depends('employee_id', 'pin', 'device_id')
    def _compute_person_name(self):
        users = self.env['otm.iclock.user'].search([
            ('device_id', 'in', self.device_id.ids), ('pin', 'in', self.mapped('pin'))])
        names = {(u.device_id.id, u.pin): u.name for u in users}
        for rec in self:
            rec.person_name = rec.employee_id.name or names.get((rec.device_id.id, rec.pin)) or rec.pin

    @api.model
    def _direction_from_status(self, code):
        code = (code or '').strip()
        return 'in' if code in _IN_CODES else 'out' if code in _OUT_CODES else 'unknown'
