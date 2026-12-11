# -*- coding: utf-8 -*-
import base64
import io
from datetime import datetime

from odoo import _, fields, models
from odoo.exceptions import UserError


class LogicHolidayImportWizard(models.TransientModel):
    _name = 'logic.holiday.import.wizard'
    _description = 'Import Holidays from Excel'

    file = fields.Binary(string='Excel File (.xlsx)', required=True)
    filename = fields.Char()
    default_holiday_type = fields.Selection([
        ('national', 'National'),
        ('state', 'State'),
        ('regional', 'Regional'),
        ('festival', 'Festival'),
        ('branch', 'Branch'),
        ('company', 'Company'),
    ], string='Default Type', default='national', required=True,
        help='Applied to rows in the file that don\'t have their own "Type" column value.')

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
        if 'name' not in header or 'date' not in header:
            raise UserError(_('The Excel file must have "Name" and "Date" columns in the first row.'))
        name_idx = header.index('name')
        date_idx = header.index('date')
        type_idx = header.index('type') if 'type' in header else None

        holiday_model = self.env['logic.holiday']
        valid_types = dict(holiday_model._fields['holiday_type'].selection)
        created = 0
        skipped = 0

        for row in rows[1:]:
            if not row or row[name_idx] in (None, ''):
                continue
            name = str(row[name_idx]).strip()
            raw_date = row[date_idx]
            holiday_date = None
            if isinstance(raw_date, datetime):
                holiday_date = raw_date.date()
            elif raw_date not in (None, ''):
                try:
                    holiday_date = fields.Date.from_string(str(raw_date)[:10])
                except ValueError:
                    holiday_date = None
            if not holiday_date:
                skipped += 1
                continue

            row_holiday_type = self.default_holiday_type
            if type_idx is not None and row[type_idx]:
                candidate = str(row[type_idx]).strip().lower()
                if candidate in valid_types:
                    row_holiday_type = candidate

            existing = holiday_model.search([
                ('name', '=', name),
                ('date', '=', holiday_date),
                ('company_id', '=', self.env.company.id),
            ], limit=1)
            if existing:
                skipped += 1
                continue

            holiday_model.create({
                'name': name,
                'date': holiday_date,
                'holiday_type': row_holiday_type,
                'company_id': self.env.company.id,
            })
            created += 1

        if not created and not skipped:
            raise UserError(_('No rows were found to import.'))

        message = _('%d holiday(s) imported.') % created
        if skipped:
            message += ' ' + _('%d row(s) skipped (duplicate or invalid date).') % skipped

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Import Complete'),
                'message': message,
                'type': 'success' if created else 'warning',
                'sticky': False,
            },
        }
