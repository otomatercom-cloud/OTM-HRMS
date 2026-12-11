# -*- coding: utf-8 -*-
from datetime import datetime, time as dt_time

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class LogicAttendanceRegularizeWizard(models.TransientModel):
    """Direct HR correction for a missed/wrong punch - applied
    immediately, no approval chain, since HR opening this wizard is
    already the authorization (distinct from logic.regularization.request,
    which is the EMPLOYEE-facing "please approve my exception" workflow).

    Covers every shape of the same underlying problem: a missed morning
    check-in, a missed evening check-out, or a day with no record at all -
    HR just sets whatever the correct Check In / Check Out should have
    been and applies it directly.
    """
    _name = 'logic.attendance.regularize.wizard'
    _description = 'Regularize Attendance'

    employee_id = fields.Many2one('hr.employee', required=True)
    attendance_date = fields.Date(required=True, default=fields.Date.context_today)
    existing_attendance_id = fields.Many2one('hr.attendance', readonly=True)
    check_in = fields.Datetime(required=True)
    check_out = fields.Datetime()
    note = fields.Char(string='Reason for Correction')

    @api.onchange('employee_id', 'attendance_date')
    def _onchange_find_existing(self):
        self.existing_attendance_id = False
        if not self.employee_id or not self.attendance_date:
            return
        day_start = fields.Datetime.to_string(fields.Datetime.from_string('%s 00:00:00' % self.attendance_date))
        day_end = fields.Datetime.to_string(fields.Datetime.from_string('%s 23:59:59' % self.attendance_date))
        existing = self.env['hr.attendance'].sudo().search([
            ('employee_id', '=', self.employee_id.id),
            ('check_in', '>=', day_start),
            ('check_in', '<=', day_end),
        ], limit=1, order='check_in desc')
        if existing:
            self.existing_attendance_id = existing.id
            self.check_in = existing.check_in
            self.check_out = existing.check_out

    def action_apply(self):
        self.ensure_one()
        if self.check_out and self.check_out <= self.check_in:
            raise UserError(_('Check Out must be after Check In.'))

        Attendance = self.env['hr.attendance'].sudo()

        # Re-find the target record fresh here, rather than trusting
        # existing_attendance_id (set earlier via onchange) to have
        # round-tripped correctly through the client on Apply - this is
        # both what gets updated below AND what must be excluded from
        # the overlap check, so it needs to be reliable, not just a
        # cached guess from when the form first opened.
        day_start = fields.Datetime.to_string(datetime.combine(self.attendance_date, dt_time.min))
        day_end = fields.Datetime.to_string(datetime.combine(self.attendance_date, dt_time.max))
        target = Attendance.search([
            ('employee_id', '=', self.employee_id.id),
            ('check_in', '>=', day_start),
            ('check_in', '<=', day_end),
        ], limit=1, order='check_in desc')

        domain = [('employee_id', '=', self.employee_id.id)]
        if target:
            domain.append(('id', '!=', target.id))

        overlap = Attendance.search(domain + [
            ('check_in', '<', self.check_out or datetime(9999, 1, 1)),
            '|', ('check_out', '=', False), ('check_out', '>', self.check_in),
        ], limit=1)
        if overlap:
            # Always show LOCAL time in the error, never a raw UTC
            # datetime - a raw "13:59:42" next to a local "7:29 PM"
            # elsewhere on screen looks like two different records when
            # it's actually the same one, which is exactly what caused
            # this confusion in the first place.
            local_in = fields.Datetime.context_timestamp(self.employee_id, overlap.check_in)
            local_out = fields.Datetime.context_timestamp(self.employee_id, overlap.check_out) if overlap.check_out else None
            raise UserError(_(
                'This overlaps with another attendance record for %s (%s - %s). '
                'Fix or remove that one first.'
            ) % (
                self.employee_id.name,
                local_in.strftime('%Y-%m-%d %H:%M'),
                local_out.strftime('%Y-%m-%d %H:%M') if local_out else _('open'),
            ))

        vals = {
            'employee_id': self.employee_id.id,
            'check_in': self.check_in,
            'check_out': self.check_out,
            'regularized_by': self.env.user.id,
            'regularized_date': fields.Datetime.now(),
            'regularized_note': self.note,
        }
        if target:
            target.write(vals)
        else:
            Attendance.create(vals)

        resync_note = self._auto_request_resync()

        message = _('%s\'s record for %s has been corrected.') % (self.employee_id.name, self.attendance_date)
        if resync_note:
            message += ' ' + resync_note

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Attendance Regularized'),
                'message': message,
                'type': 'success',
            },
        }

    def _auto_request_resync(self):
        """After fixing a stale/incomplete record, a device may still have
        newer punches for this employee that got blocked while it was
        broken (see attendance_live_counter's day-boundary safety check).
        Auto-create a Resync Request covering from the corrected date
        through today, so the bridge script recovers them on its next
        normal poll (~15-30s) - no separate manual "Request Resync" click
        needed. Silently skipped (not an error) if this employee has no
        Biometric Device ID at all, since there's nothing to resync for
        them, or if the resync-requests feature isn't available in the
        installed attendance_live_counter version.
        """
        self.ensure_one()
        if not self.employee_id.attendance_device_id:
            return None

        try:
            ResyncRequest = self.env['otm.essl.resync.request']
        except KeyError:
            return None  # older attendance_live_counter without this feature - not an error

        today = fields.Date.context_today(self)
        date_to = max(self.attendance_date, today)

        # Don't pile up duplicate pending requests if the same employee
        # gets regularized more than once in quick succession - extend
        # the existing pending one's range instead of creating a new one.
        existing_pending = ResyncRequest.sudo().search([
            ('employee_id', '=', self.employee_id.id),
            ('state', '=', 'pending'),
        ], limit=1)
        if existing_pending:
            if self.attendance_date < existing_pending.date_from:
                existing_pending.date_from = self.attendance_date
            if date_to > existing_pending.date_to:
                existing_pending.date_to = date_to
            return _('A resync for %s is already queued and will pick this up too.') % self.employee_id.name

        ResyncRequest.sudo().create({
            'employee_id': self.employee_id.id,
            'date_from': self.attendance_date,
            'date_to': date_to,
        })
        return _('A resync has been queued automatically to recover anything blocked in the meantime.')
