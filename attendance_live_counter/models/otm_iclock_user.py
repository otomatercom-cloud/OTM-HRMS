# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _clean(value):
    """Device protocol is tab/newline separated, so strip them from values."""
    return re.sub(r'[\t\r\n=]+', ' ', value or '').strip()


class OtmIclockUser(models.Model):
    """A person (staff or student) that should exist on a push device.

    Adding/removing here queues a command that the device fetches on its
    next poll (/iclock/getrequest), so no direct network access to the
    device is needed. Face/finger/palm enrollment is still done on the
    device itself; this creates/removes the user record (PIN + name).
    """
    _name = 'otm.iclock.user'
    _description = 'Biometric Device User'
    _order = 'device_id, pin'

    device_id = fields.Many2one('otm.iclock.device', required=True, ondelete='cascade', index=True)
    pin = fields.Char(string='PIN / ID', required=True)
    name = fields.Char(required=True)
    card = fields.Char(string='Card No.')
    kind = fields.Selection([('staff', 'Staff'), ('student', 'Student'), ('other', 'Other')], default='staff')
    employee_id = fields.Many2one('hr.employee')
    state = fields.Selection([
        ('new', 'Not Sent'), ('adding', 'Adding...'), ('active', 'On Device'),
        ('removing', 'Removing...'), ('removed', 'Removed'), ('error', 'Error'),
    ], default='new', readonly=True)
    command_ids = fields.One2many('otm.iclock.command', 'user_id')

    _pin_unique = models.Constraint('unique(device_id, pin)', 'This PIN already exists on this device.')

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.employee_id:
            self.name = self.employee_id.name
            self.pin = self.employee_id.attendance_device_id or self.pin
            self.kind = 'staff'

    def _queue(self, action, command):
        Command = self.env['otm.iclock.command']
        for rec in self:
            Command.create({'device_id': rec.device_id.id, 'user_id': rec.id,
                            'action': action, 'command': command(rec)})

    def action_push(self):
        self._queue('add', lambda r: (
            "DATA UPDATE USERINFO PIN=%s\tName=%s\tPri=0\tPasswd=\tCard=%s\tGrp=1\t"
            "TZ=0000000000000000\tVerify=0\tViceCard=\tStartDatetime=0\tEndDatetime=0"
            % (_clean(r.pin), _clean(r.name), _clean(r.card))))
        self.write({'state': 'adding'})

    def action_remove(self):
        """Delete the user (and their enrolled templates) from the device."""
        self._queue('remove', lambda r: "DATA DELETE USERINFO PIN=%s" % _clean(r.pin))
        self.write({'state': 'removing'})

    def unlink(self):
        if self.filtered(lambda r: r.state in ('active', 'adding')):
            raise UserError(_('Remove the user from the device first (Remove button), then delete the row.'))
        return super().unlink()


class OtmIclockCommand(models.Model):
    _name = 'otm.iclock.command'
    _description = 'Biometric Device Command Queue'
    _order = 'id desc'

    device_id = fields.Many2one('otm.iclock.device', required=True, ondelete='cascade', index=True)
    user_id = fields.Many2one('otm.iclock.user', ondelete='cascade')
    action = fields.Selection([('add', 'Add User'), ('remove', 'Remove User')])
    command = fields.Text(required=True)
    state = fields.Selection([('pending', 'Pending'), ('sent', 'Sent'), ('done', 'Done'), ('error', 'Error')],
                             default='pending', index=True)
    sent_date = fields.Datetime()
    result = fields.Char()

    def _ack(self, return_code):
        ok = return_code >= 0
        for cmd in self:
            cmd.write({'state': 'done' if ok else 'error', 'result': str(return_code)})
            user = cmd.user_id
            if not user:
                continue
            if cmd.action == 'add':
                user.state = 'active' if ok else 'error'
            elif cmd.action == 'remove':
                user.state = 'removed' if ok else 'error'


class OtmIclockUserBulk(models.TransientModel):
    _name = 'otm.iclock.user.bulk'
    _description = 'Bulk Add Device Users'

    device_id = fields.Many2one('otm.iclock.device', required=True)
    kind = fields.Selection([('staff', 'Staff'), ('student', 'Student'), ('other', 'Other')], default='student')
    employee_ids = fields.Many2many('hr.employee', string='Employees (staff)')
    lines = fields.Text(string='Students / others', help='One per line: PIN,Name  (e.g. 1001,Anu Das)')

    def action_add(self):
        self.ensure_one()
        User = self.env['otm.iclock.user']
        existing = set(User.search([('device_id', '=', self.device_id.id)]).mapped('pin'))
        new = User
        for emp in self.employee_ids:
            pin = emp.attendance_device_id
            if not pin:
                raise UserError(_('%s has no Device ID (attendance_device_id) set.') % emp.name)
            if pin not in existing:
                existing.add(pin)
                new |= User.create({'device_id': self.device_id.id, 'pin': pin, 'name': emp.name,
                                    'employee_id': emp.id, 'kind': 'staff'})
        for line in (self.lines or '').splitlines():
            if not line.strip():
                continue
            pin, _sep, name = line.partition(',')
            pin, name = pin.strip(), name.strip()
            if not pin or not name:
                raise UserError(_('Bad line (use PIN,Name): %s') % line)
            if pin not in existing:
                existing.add(pin)
                new |= User.create({'device_id': self.device_id.id, 'pin': pin, 'name': name,
                                    'kind': self.kind})
        new.action_push()
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'message': _('%d user(s) queued; the device picks them up within about a minute.') % len(new),
                           'type': 'success', 'next': {'type': 'ir.actions.act_window_close'}}}
