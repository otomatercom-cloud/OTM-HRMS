# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


def _hours_to_hm(value):
    """Format a float number of hours (e.g. 8.7) as 'H:MM' (e.g. '8:42')
    for display, instead of a raw decimal that reads like minutes-past-
    the-hour (0.70 hr = 42 min, not 70 min)."""
    total_minutes = int(round((value or 0.0) * 60))
    hours, minutes = divmod(total_minutes, 60)
    return '%d:%02d' % (hours, minutes)


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    is_remote_work = fields.Boolean(
        string='Remote Work',
        help='Marks this attendance record as having been worked remotely '
             '(Work From Home), for reporting purposes.',
    )

    # Referenced by _compute_exceptions_for_employees() and
    # get_attendance_records_overview() below (Missed Clock Out / miss-punch
    # detection) as an ADDITIONAL signal alongside a plain missing check_out,
    # reserved for a future auto-close-on-conflicting-punch feature. Nothing
    # currently sets this to True - it must still be a real stored field
    # (store=True via the default Boolean) because it's used inside a
    # search() domain, not just read in Python.
    is_auto_closed_miss_punch = fields.Boolean(
        string='Auto-Closed (Miss Punch)',
        default=False,
        copy=False,
        help='Set when a later punch had to auto-close this record with a '
             'placeholder checkout because the employee never clocked out. '
             'Marks it as still needing a real correction via Regularize, '
             'distinct from a normal checkout.',
    )

    # --- HR-direct regularization (distinct from the employee-facing
    # approval-workflow logic.regularization.request) - a quick admin fix
    # for missed/wrong punches, applied immediately since HR is already
    # authorized, not requesting an exception. regularized_by being set
    # IS the marker that this record was HR-corrected.
    regularized_by = fields.Many2one('res.users', readonly=True, copy=False)
    regularized_date = fields.Datetime(readonly=True, copy=False)
    regularized_note = fields.Char(readonly=True, copy=False)

    def write(self, vals):
        result = super().write(vals)
        if 'check_out' in vals:
            for attendance in self:
                if attendance.check_out:
                    attendance._maybe_generate_comp_off()
        return result

    @api.model_create_multi
    def create(self, vals_list):
        attendances = super().create(vals_list)
        for attendance in attendances:
            if attendance.check_out:
                attendance._maybe_generate_comp_off()
        return attendances

    def _maybe_generate_comp_off(self):
        """Automatic Comp Off generation (Phase 5): if this attendance
        record shows the employee worked on a holiday, a week-off day, or
        put in significant overtime on a normal working day, a DRAFT Comp
        Off credit is created for them to review and submit - never
        auto-submitted, so the approval chain is still always honored.
        """
        self.ensure_one()
        employee = self.employee_id
        if not employee or not self.check_in:
            return
        CompOff = self.env['logic.comp.off'].sudo()
        if CompOff.search_count([('source_attendance_id', '=', self.id)]):
            return

        check_in_local = fields.Datetime.context_timestamp(employee, self.check_in)
        work_date = check_in_local.date()
        working_weekdays = employee._get_working_weekdays()
        holiday_dates = employee._get_holiday_dates(work_date, work_date)

        reason = False
        days = 0.0
        if work_date in holiday_dates:
            reason, days = 'holiday_worked', 1.0
        elif work_date.weekday() not in working_weekdays:
            reason, days = 'week_off_worked', 1.0
        elif hasattr(employee, '_attendance_target_hours'):
            target_hours = employee._attendance_target_hours()
            threshold = employee.company_id.logic_overtime_threshold_hours or 2.0
            if self.worked_hours >= target_hours + threshold:
                reason, days = 'overtime_worked', 0.5

        if not reason:
            return

        expiry_days = employee.company_id.logic_comp_off_expiry_days or 90
        CompOff.create({
            'employee_id': employee.id,
            'earned_date': work_date,
            'earned_reason': reason,
            'days': days,
            'source_attendance_id': self.id,
            'expiry_date': work_date + timedelta(days=expiry_days),
        })

    # --- Phase 6.5: daily attendance exceptions ---------------------------
    # Late Comers, Time Not Met, Missed Clock Out, Missed Clock In / Today's
    # Absentees. All reuse fields/methods already built in earlier phases
    # (is_late, is_left_early from attendance_live_counter;
    # _get_working_weekdays / _get_holiday_dates / _get_approved_leave_by_date
    # from Phase 4) rather than recomputing any of this a second time.
    @api.model
    def _compute_exceptions_for_employees(self, employees, on_date=None):
        on_date = on_date or fields.Date.context_today(self)
        day_start = fields.Datetime.to_string(datetime.combine(on_date, time.min))
        day_end = fields.Datetime.to_string(datetime.combine(on_date, time.max))

        todays_attendances = self.search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', day_start), ('check_in', '<=', day_end),
        ])
        attendance_by_employee = {}
        for attendance in todays_attendances:
            attendance_by_employee.setdefault(attendance.employee_id.id, self.browse())
            attendance_by_employee[attendance.employee_id.id] |= attendance

        late_comers, time_not_met, missed_clock_in = [], [], []

        for employee in employees:
            emp_attendances = attendance_by_employee.get(employee.id, self.browse())

            for attendance in emp_attendances:
                if attendance.is_late:
                    late_comers.append({
                        'employee_id': employee.id,
                        'employee_name': employee.name,
                        'check_in': fields.Datetime.to_string(attendance.check_in),
                        'late_by_hours': attendance.late_duration,
                    })
                if attendance.check_out and attendance.is_left_early:
                    time_not_met.append({
                        'employee_id': employee.id,
                        'employee_name': employee.name,
                        'worked_hours': attendance.worked_hours,
                        'short_by_hours': attendance.left_early_duration,
                    })

            if not emp_attendances:
                is_working_day = on_date.weekday() in employee._get_working_weekdays()
                is_holiday = bool(employee._get_holiday_dates(on_date, on_date))
                on_leave = bool(employee._get_approved_leave_by_date(on_date, on_date))
                if is_working_day and not is_holiday and not on_leave:
                    missed_clock_in.append({'employee_id': employee.id, 'employee_name': employee.name})

        # A "Missed Clock Out" is either a still-open record from an
        # earlier day, OR one that attendance_live_counter's punch-sync
        # auto-closed with a placeholder checkout (is_auto_closed_miss_punch)
        # so a later punch would not be blocked - that placeholder is not a
        # real checkout, so it must keep surfacing here exactly like an
        # unclosed session would, until HR regularizes it with the real time.
        old_open_attendances = self.search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '<', day_start),
            '|',
                ('check_out', '=', False),
                ('is_auto_closed_miss_punch', '=', True),
        ])
        missed_clock_out = [{
            'employee_id': attendance.employee_id.id,
            'employee_name': attendance.employee_id.name,
            'check_in': fields.Datetime.to_string(attendance.check_in),
            'attendance_id': attendance.id,
            'auto_closed': bool(attendance.is_auto_closed_miss_punch),
        } for attendance in old_open_attendances]

        return {
            'date': fields.Date.to_string(on_date),
            'late_comers': late_comers,
            'time_not_met': time_not_met,
            'missed_clock_out': missed_clock_out,
            'missed_clock_in': missed_clock_in,
            'today_absent_count': len(missed_clock_in),
        }

    def _get_my_exceptions_allowed_employees(self):
        """The set of employees the CALLING user is allowed to see
        exceptions for: HR Executives+ get the whole company, everyone
        else gets their direct reports plus themselves. Shared by both
        the data endpoint and the employee-filter dropdown, so the two
        can never drift out of sync with each other.
        """
        user = self.env.user
        if user.has_group('otm_leave_attendance.group_hr_executive'):
            return self.env['hr.employee'].search([
                ('company_id', '=', user.company_id.id), ('active', '=', True),
            ], order='name')
        me = user.employee_id
        if not me:
            raise UserError(_('No employee record is linked to your user account.'))
        return (self.env['hr.employee'].search([('parent_id', '=', me.id)], order='name') | me)

    @api.model
    def get_my_attendance_exceptions_data(self, on_date=None, employee_id=None):
        """RPC entry point for the Attendance Exceptions dashboard, scoped
        to what the calling user is allowed to see: HR Executives and
        above see the whole company, Reporting Managers see their direct
        reports (+ themselves). Always computed live from hr.attendance /
        logic.leave.request / working-day data at call time - never
        cached - so it reflects whatever has synced up to the moment of
        the call.

        :param on_date: 'YYYY-MM-DD' string, defaults to today.
        :param employee_id: optional single employee to narrow down to -
            filtered AFTER resolving the caller's own allowed scope
            (never a way to see someone outside your team just by
            passing an arbitrary id).
        """
        employees = self._get_my_exceptions_allowed_employees()
        if employee_id:
            employees = employees.filtered(lambda e: e.id == employee_id)
        target_date = fields.Date.from_string(on_date) if on_date else fields.Date.context_today(self)
        return self._compute_exceptions_for_employees(employees, on_date=target_date)

    @api.model
    def get_my_attendance_exceptions_employee_options(self):
        """Employees the calling user is allowed to filter by, for the
        dashboard's employee dropdown.
        """
        employees = self._get_my_exceptions_allowed_employees()
        return [{'id': employee.id, 'name': employee.name} for employee in employees]

    # --- All Attendance Records (Owl overview, separate from the plain
    # "Attendance Records" tree view reused from attendance_live_counter) ---
    @api.model
    def get_attendance_records_overview(self, date_from, date_to, employee_id=None):
        """One row per hr.attendance punch, within the caller's allowed
        scope (same _get_my_exceptions_allowed_employees() gate used by the
        Attendance Exceptions dashboard), matching the standard 'All
        Attendances' columns: Employee / Check In / Check Out / Worked
        Hours / Late Arrival / Late By (Hours) / Left Early / Left Early By
        (Hours) - reusing is_late/late_duration/is_left_early/
        left_early_duration from attendance_live_counter directly rather
        than recomputing any of it.
        """
        employees = self._get_my_exceptions_allowed_employees()
        if employee_id:
            employees = employees.filtered(lambda e: e.id == employee_id)
        if not employees:
            return {'rows': []}

        day_start = datetime.combine(fields.Date.from_string(date_from), time.min)
        day_end = datetime.combine(fields.Date.from_string(date_to), time.max)

        attendances = self.sudo().search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', day_start),
            ('check_in', '<=', day_end),
        ], order='check_in desc')

        rows = []
        for attendance in attendances:
            employee = attendance.employee_id
            check_in_local = fields.Datetime.context_timestamp(employee, attendance.check_in)
            check_out_local = (
                fields.Datetime.context_timestamp(employee, attendance.check_out)
                if attendance.check_out else False
            )
            is_miss_punch = bool(attendance.is_auto_closed_miss_punch) or not attendance.check_out
            rows.append({
                'attendance_id': attendance.id,
                'employee_id': employee.id,
                'employee_name': employee.name,
                'department': employee.department_id.name or '',
                'attendance_date': fields.Date.to_string(check_in_local.date()),
                'check_in': check_in_local.strftime('%d-%m-%Y %H:%M'),
                'check_out': (
                    'Miss Punch' if attendance.is_auto_closed_miss_punch
                    else (check_out_local.strftime('%d-%m-%Y %H:%M') if check_out_local else '')
                ),
                'worked_hours': _hours_to_hm(attendance.worked_hours),
                'is_late': bool(attendance.is_late),
                'late_by_hours': _hours_to_hm(attendance.late_duration),
                'is_left_early': bool(attendance.is_left_early),
                'left_early_by_hours': _hours_to_hm(attendance.left_early_duration),
                'is_miss_punch': is_miss_punch,
            })

        return {'rows': rows}

    # --- Absentees (Owl overview, same layout/pattern as All Attendance
    # Records above) ---------------------------------------------------------
    @api.model
    def get_absentees_overview(self, date_from, date_to, employee_id=None):
        """One row per employee per date, within [date_from, date_to], that
        employee was ABSENT: a working day for them (per their own
        resource.calendar), not a holiday, not on approved leave, with no
        attendance punch recorded, and not a future/today-in-progress date.
        Reuses the exact same day-status building blocks as the Attendance
        Dashboard's get_attendance_month_data() (_get_working_weekdays /
        _get_holiday_dates / _get_approved_leave_by_date) rather than
        inventing a second definition of "absent". Scoped via the same
        _get_my_exceptions_allowed_employees() gate used everywhere else on
        this dashboard.
        """
        employees = self._get_my_exceptions_allowed_employees()
        if employee_id:
            employees = employees.filtered(lambda e: e.id == employee_id)
        if not employees:
            return {'rows': []}

        start_date = fields.Date.from_string(date_from)
        end_date = fields.Date.from_string(date_to)
        today = fields.Date.context_today(self)

        day_start = datetime.combine(start_date, time.min)
        day_end = datetime.combine(end_date, time.max)

        attendances = self.sudo().search([
            ('employee_id', 'in', employees.ids),
            ('check_in', '>=', day_start),
            ('check_in', '<=', day_end),
        ])
        attended_dates_by_employee = {}
        for attendance in attendances:
            local_date = fields.Datetime.context_timestamp(attendance.employee_id, attendance.check_in).date()
            attended_dates_by_employee.setdefault(attendance.employee_id.id, set()).add(local_date)

        rows = []
        for employee in employees:
            working_weekdays = employee._get_working_weekdays()
            holiday_dates = employee._get_holiday_dates(start_date, end_date)
            leave_by_date = employee._get_approved_leave_by_date(start_date, end_date)
            attended_dates = attended_dates_by_employee.get(employee.id, set())

            current = start_date
            while current <= end_date:
                if (
                    current < today
                    and current.weekday() in working_weekdays
                    and current not in holiday_dates
                    and current not in leave_by_date
                    and current not in attended_dates
                ):
                    rows.append({
                        'employee_id': employee.id,
                        'employee_name': employee.name,
                        'department': employee.department_id.name or '',
                        'absent_date': fields.Date.to_string(current),
                        'weekday': current.strftime('%A'),
                    })
                current += timedelta(days=1)

        rows.sort(key=lambda row: (row['absent_date'], row['employee_name']), reverse=True)
        return {'rows': rows}

    # --- Live roster + manual checkout ----------------------------------------
    @api.model
    def get_my_currently_checked_in_data(self):
        """Everyone currently checked in (an open attendance record - check_in
        set, check_out not yet set), within the caller's allowed scope.
        Always reflects right now, regardless of any date filter elsewhere
        on the dashboard - "checked in" is inherently a live concept, not
        tied to a specific past date.
        """
        employees = self._get_my_exceptions_allowed_employees()
        # sudo(): a Reporting Manager doesn't have raw read access to
        # OTHER employees' hr.attendance records at the ORM level (core
        # hr_attendance's own officer/manager groups are a separate
        # hierarchy from ours - see attendance_live_counter's notes on
        # this same issue). The scope check above (allowed_employees) is
        # the real authorization gate here, not the raw ORM permission.
        open_attendances = self.sudo().search([
            ('employee_id', 'in', employees.ids),
            ('check_out', '=', False),
        ], order='check_in asc')
        now = fields.Datetime.now()
        result = []
        for attendance in open_attendances:
            elapsed_hours = (now - attendance.check_in).total_seconds() / 3600.0
            result.append({
                'attendance_id': attendance.id,
                'employee_id': attendance.employee_id.id,
                'employee_name': attendance.employee_id.name,
                'check_in': fields.Datetime.to_string(attendance.check_in),
                'worked_hours_so_far': elapsed_hours,
            })
        return result

    @api.model
    def action_manual_checkout(self, attendance_id):
        """Manually check out an employee who forgot to punch out -
        scoped to the caller's allowed employees (same check used for
        viewing). The frontend is expected to confirm with the user
        before calling this; it's a deliberate, irreversible-in-spirit
        action, not something to fire without confirmation.
        """
        employees = self._get_my_exceptions_allowed_employees()
        attendance = self.sudo().browse(attendance_id)
        if not attendance.exists():
            raise UserError(_('This attendance record no longer exists.'))
        if attendance.employee_id not in employees:
            raise UserError(_('You are not allowed to check out this employee.'))
        if attendance.check_out:
            raise UserError(_('%s is already checked out.') % attendance.employee_id.name)
        attendance.write({'check_out': fields.Datetime.now()})
        return {'status': 'ok', 'employee_name': attendance.employee_id.name}

    @api.model
    def _cron_check_missed_punches(self):
        """Scheduled daily: notifies (via Activity, assigned to the
        employee's manager and to HR Executives) about anyone who hasn't
        clocked in today, or who left an old punch clocked in without ever
        clocking out. Never sends duplicate activities for the same day.
        """
        for company in self.env['res.company'].search([]):
            employees = self.env['hr.employee'].search([
                ('company_id', '=', company.id), ('active', '=', True),
            ])
            if not employees:
                continue
            exceptions = self._compute_exceptions_for_employees(employees)
            for entry in exceptions['missed_clock_in']:
                employee = self.env['hr.employee'].browse(entry['employee_id'])
                employee._notify_attendance_exception(
                    _('%s has not clocked in today.') % employee.name
                )
            for entry in exceptions['missed_clock_out']:
                employee = self.env['hr.employee'].browse(entry['employee_id'])
                employee._notify_attendance_exception(
                    _('%s has an attendance record from %s that was never clocked out.')
                    % (employee.name, entry['check_in'])
                )

    def action_open_regularize_wizard(self):
        """Row-level 'Regularize' button on the All Attendances list - opens
        the wizard pre-filled with this exact record's employee and date,
        same flow as opening it from the Attendance Exceptions dashboard.
        """
        self.ensure_one()
        local_date = (
            fields.Datetime.context_timestamp(self.employee_id, self.check_in).date()
            if self.check_in else fields.Date.context_today(self)
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Regularize Attendance'),
            'res_model': 'logic.attendance.regularize.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_employee_id': self.employee_id.id,
                'default_attendance_date': local_date,
            },
        }
