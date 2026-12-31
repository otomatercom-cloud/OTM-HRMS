# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models

# A push device polls /iclock/getrequest every ~10-60s, so no contact for
# this long means it is offline.
ONLINE_WINDOW_MINUTES = 5


class OtmIclockDevice(models.Model):
    _name = 'otm.iclock.device'
    _description = 'Push (ADMS/iclock) Biometric Device'
    _order = 'name, serial'

    name = fields.Char(required=True, help='e.g. Main Gate, Floor 2')
    serial = fields.Char(string='Serial Number (SN)', required=True, copy=False)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    approved = fields.Boolean(
        default=True,
        help='Only approved devices can push punches. Unknown devices that '
             'contact the server are auto-listed here as not approved.',
    )
    active = fields.Boolean(default=True)
    last_seen = fields.Datetime(readonly=True)
    last_push = fields.Datetime(readonly=True, string='Last Punch Push')
    last_ip = fields.Char(readonly=True)
    punches_synced = fields.Integer(readonly=True)
    status = fields.Selection(
        [('online', 'Online'), ('offline', 'Offline'), ('never', 'Never Connected')],
        compute='_compute_status',
    )

    _serial_unique = models.Constraint('unique(serial)', 'This serial number is already registered.')

    @api.depends('last_seen')
    def _compute_status(self):
        limit = fields.Datetime.now() - timedelta(minutes=ONLINE_WINDOW_MINUTES)
        for rec in self:
            if not rec.last_seen:
                rec.status = 'never'
            else:
                rec.status = 'online' if rec.last_seen >= limit else 'offline'

    @api.model
    def _touch(self, serial, ip=None, pushed=0):
        """Record contact from a device; auto-list unknown serials as
        not approved. Returns the device record."""
        serial = (serial or '').strip()
        if not serial or serial == 'unknown':
            return self.browse()
        device = self.with_context(active_test=False).search([('serial', '=', serial)], limit=1)
        now = fields.Datetime.now()
        if not device:
            return self.create({
                'name': 'New device %s' % serial, 'serial': serial, 'approved': False,
                'last_seen': now, 'last_ip': ip,
                'company_id': self.env.company.id,
            })
        vals = {}
        # Throttle writes: the device polls every few seconds.
        if not device.last_seen or (now - device.last_seen).total_seconds() > 30:
            vals['last_seen'] = now
        if ip and device.last_ip != ip:
            vals['last_ip'] = ip
        if pushed:
            vals.update(last_push=now, punches_synced=device.punches_synced + pushed)
        if vals:
            device.write(vals)
        return device
