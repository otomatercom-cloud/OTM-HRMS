# -*- coding: utf-8 -*-
import base64
import io
from datetime import datetime

from odoo import _, fields, models
from odoo.exceptions import UserError


class LogicAttendanceImportWizard(models.TransientModel):
    """Bulk import of HISTORICAL attendance records from an Excel file -
    distinct from the real-time biometric sync (attendance_live_counter's
    eSSL bridge already handles that). This is for backfilling past data,
    e.g. when first rolling this system out.
    """
    _name = 'logic.attendance.import.wizard'
    _description = 'Import Attendance from Excel'

    file = fields.Binary(string='Excel File (.xlsx)', required=True)
    filename = fields.Char()

    def action_import(self):
        self.ensure_one()
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise UserError(_(
                'The "openpyxl" Python library is required for Excel import. '
                'Install it on the Odoo server with: pip install openpyxl'
            ))

        try:
            workbook = load_workbook(io.BytesIO(base64.b64decode(self.file)), data_only=True)
        except Exception as exc:
            raise UserError(_('Could not read the uploaded file as an Excel workbook: %s') % exc)

        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            raise UserError(_('The uploaded file is empty.'))

        header = [str(cell).strip().lower() if cell else '' for cell in rows[0]]
        required = ['employee email', 'date', 'check in']
        missing = [col for col in required if col not in header]
        if missing:
            raise UserError(_(
                'The Excel file must have these columns in the first row: '
                '"Employee Email", "Date", "Check In", and optionally "Check Out". '
                'Missing: %s'
            ) % ', '.join(missing))

        email_idx = header.index('employee email')
        date_idx = header.index('date')
        check_in_idx = header.index('check in')
        check_out_idx = header.index('check out') if 'check out' in header else None

        Employee = self.env['hr.employee']
        # sudo(): this wizard's own access rights (group_hr_executive, see
        # ir.model.access.csv) are the real authorization gate here. Core
        # hr_attendance's officer/manager groups are a SEPARATE hierarchy
        # from ours, so without sudo() an HR Executive who happens not to
        # also be a core Attendance Officer would hit an unrelated
        # AccessError on hr.attendance itself.
        Attendance = self.env['hr.attendance'].sudo()
        created = 0
        skipped = 0
        errors = []

        for row_number, row in enumerate(rows[1:], start=2):
            if not row or not row[email_idx]:
                continue
            email = str(row[email_idx]).strip()
            employee = Employee.search([('work_email', '=', email)], limit=1)
            if not employee:
                errors.append(_('Row %d: no employee found with email %s.') % (row_number, email))
                skipped += 1
                continue

            check_in_dt = self._parse_datetime(row[date_idx], row[check_in_idx])
            if not check_in_dt:
                errors.append(_('Row %d: invalid or missing Date/Check In.') % row_number)
                skipped += 1
                continue

            check_out_dt = False
            if check_out_idx is not None and row[check_out_idx]:
                check_out_dt = self._parse_datetime(row[date_idx], row[check_out_idx])

            existing = Attendance.search([
                ('employee_id', '=', employee.id),
                ('check_in', '=', fields.Datetime.to_string(check_in_dt)),
            ], limit=1)
            if existing:
                skipped += 1
                continue

            Attendance.create({
                'employee_id': employee.id,
                'check_in': check_in_dt,
                'check_out': check_out_dt or False,
            })
            created += 1

        message = _('%d attendance record(s) imported.') % created
        if skipped:
            message += ' ' + _('%d row(s) skipped.') % skipped
        if errors:
            message += '\n' + '\n'.join(errors[:10])
            if len(errors) > 10:
                message += '\n' + _('... and %d more.') % (len(errors) - 10)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Import Complete'),
                'message': message,
                'type': 'success' if created else 'warning',
                'sticky': bool(errors),
            },
        }

    def _parse_datetime(self, raw_date, raw_time):
        """Combine a Date cell and a Time (or datetime) cell into one
        naive datetime. Tolerates the Date/Time both being in the same
        cell (raw_time already a full datetime) or split across two cells.
        """
        if isinstance(raw_time, datetime):
            return raw_time
        if raw_date is None:
            return None
        if isinstance(raw_date, datetime):
            base_date = raw_date.date()
        else:
            try:
                base_date = fields.Date.from_string(str(raw_date)[:10])
            except ValueError:
                return None
        if raw_time in (None, ''):
            return None
        if hasattr(raw_time, 'hour'):
            # openpyxl gives back a datetime.time object for HH:MM cells
            return datetime.combine(base_date, raw_time)
        try:
            time_part = datetime.strptime(str(raw_time), '%H:%M:%S').time()
        except ValueError:
            try:
                time_part = datetime.strptime(str(raw_time), '%H:%M').time()
            except ValueError:
                return None
        return datetime.combine(base_date, time_part)
