# -*- coding: utf-8 -*-
import calendar as calendar_module
from datetime import date, datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrEmployeeAttendance(models.Model):
    """Phase 4 additions to hr.employee: shared helpers for computing
    working days / holidays (used by both Leave Requests and the
    Attendance Dashboard below), and the monthly attendance aggregation
    itself.

    Deliberately built as an on-the-fly computation rather than a stored
    "daily ledger" table: a day's status (Present / Absent / Week Off /
    Holiday / On Leave) depends on data from three different models
    (hr.attendance, logic.holiday, logic.leave.request) that all change
    independently, so computing it live avoids ever needing to keep a
    separate table in sync with all three.
    """
    _inherit = 'hr.employee'

    # --- Shared helpers (also used by logic.leave.request, Phase 3) --------
    def _get_working_weekdays(self):
        """Return the set of Python weekday() ints (Monday=0) this
        employee actually works, from their resource.calendar, or a
        Monday-Friday default if none is configured.
        """
        self.ensure_one()
        calendar_rec = self.resource_calendar_id
        if calendar_rec and calendar_rec.attendance_ids:
            return {int(a.dayofweek) for a in calendar_rec.attendance_ids}
        return {0, 1, 2, 3, 4}

    def _get_holiday_dates(self, date_from, date_to):
        """Return the set of holiday dates in [date_from, date_to] that
        apply to this employee, honoring branch/department scoping.
        """
        self.ensure_one()
        holidays = self.env['logic.holiday'].search([
            ('date', '>=', date_from), ('date', '<=', date_to),
        ])
        dates = set()
        for holiday in holidays:
            if holiday.branch_ids and self.logic_branch_id not in holiday.branch_ids:
                continue
            if holiday.department_ids and self.department_id not in holiday.department_ids:
                continue
            dates.add(holiday.date)
        return dates

    def _get_approved_leave_by_date(self, date_from, date_to):
        """Return {date: logic.leave.request} for this employee's approved
        leaves overlapping [date_from, date_to] (one entry per calendar day)."""
        self.ensure_one()
        requests = self.env['logic.leave.request'].search([
            ('employee_id', '=', self.id),
            ('approval_state', '=', 'approved'),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        result = {}
        for request in requests:
            current = max(request.date_from, date_from)
            last = min(request.date_to, date_to)
            while current <= last:
                result[current] = request
                current += timedelta(days=1)
        return result

    def _get_pending_leave_by_date(self, date_from, date_to):
        """Same as _get_approved_leave_by_date, but for leave requests still
        awaiting approval (submitted/in_approval) - used by the Attendance
        Dashboard so an employee who has ALREADY APPLIED for leave sees
        their leave type there instead of a misleading "Absent" while the
        approval is still pending. Deliberately kept separate from the
        approved-only lookup used elsewhere (e.g. the Attendance
        Exceptions dashboard, which should only excuse someone from a
        "missing clock in" flag once their leave is actually approved).
        """
        self.ensure_one()
        requests = self.env['logic.leave.request'].search([
            ('employee_id', '=', self.id),
            ('approval_state', 'in', ['submitted', 'in_approval']),
            ('date_from', '<=', date_to),
            ('date_to', '>=', date_from),
        ])
        result = {}
        for request in requests:
            current = max(request.date_from, date_from)
            last = min(request.date_to, date_to)
            while current <= last:
                result[current] = request
                current += timedelta(days=1)
        return result

    # --- Attendance Dashboard (monthly history + stats) -----------------------
    def get_attendance_month_data(self, year, month):
        """Return the data the Attendance Dashboard OWL widget needs for
        one calendar month: one row per day plus aggregate stats. Single
        RPC call per month navigation - no per-second polling involved.
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        _dummy, last_day_num = calendar_module.monthrange(year, month)
        month_start = date(year, month, 1)
        month_end = date(year, month, last_day_num)

        working_weekdays = self._get_working_weekdays()
        holiday_dates = self._get_holiday_dates(month_start, month_end)
        approved_leave_by_date = self._get_approved_leave_by_date(month_start, month_end)
        pending_leave_by_date = self._get_pending_leave_by_date(month_start, month_end)

        attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', self.id),
            ('check_in', '>=', fields.Datetime.to_string(month_start)),
            ('check_in', '<', fields.Datetime.to_string(month_end + timedelta(days=1))),
        ])
        attendance_by_date = {}
        for attendance in attendances:
            local_date = fields.Datetime.context_timestamp(self, attendance.check_in).date()
            attendance_by_date.setdefault(local_date, attendance)

        days = []
        worked_hours_list = []
        check_in_hours_list = []
        check_out_hours_list = []
        paid_days = 0.0

        current = month_start
        while current <= month_end:
            attendance = attendance_by_date.get(current)
            approved_leave_request = approved_leave_by_date.get(current)
            pending_leave_request = pending_leave_by_date.get(current)
            is_week_off = current.weekday() not in working_weekdays
            is_holiday = current in holiday_dates

            if attendance:
                status = 'present'
                remark = 'Present'
                worked_hours_list.append(attendance.worked_hours)
                check_in_local = fields.Datetime.context_timestamp(self, attendance.check_in)
                check_in_hours_list.append(check_in_local.hour + check_in_local.minute / 60.0)
                if attendance.check_out:
                    check_out_local = fields.Datetime.context_timestamp(self, attendance.check_out)
                    check_out_hours_list.append(check_out_local.hour + check_out_local.minute / 60.0)
                paid_days += 1.0
            elif approved_leave_request:
                status = 'leave'
                remark = approved_leave_request.leave_type_id.name
                paid_days += 1.0 if approved_leave_request.date_from != approved_leave_request.date_to else approved_leave_request.number_of_days
            elif is_holiday:
                status = 'holiday'
                remark = 'Holiday'
                paid_days += 1.0
            elif is_week_off:
                status = 'week_off'
                remark = 'Week Off'
                paid_days += 1.0
            elif pending_leave_request:
                # Applied for, but not approved yet - shown so it isn't
                # mistaken for a plain unexplained absence, but NOT counted
                # in paid_days since it isn't confirmed.
                status = 'leave_pending'
                remark = '%s (Pending)' % pending_leave_request.leave_type_id.name
            elif current >= today:
                status = 'upcoming'
                remark = '-'
            else:
                status = 'absent'
                remark = 'Absent'

            days.append({
                'date': fields.Date.to_string(current),
                'weekday': current.strftime('%a'),
                'attendance_id': attendance.id if attendance else False,
                'check_in': fields.Datetime.to_string(attendance.check_in) if attendance and attendance.check_in else False,
                'check_out': fields.Datetime.to_string(attendance.check_out) if attendance and attendance.check_out else False,
                'worked_hours': attendance.worked_hours if attendance else 0.0,
                'is_late': bool(attendance.is_late) if attendance else False,
                'is_remote_work': bool(attendance.is_remote_work) if attendance else False,
                'status': status,
                'remark': remark,
            })
            current += timedelta(days=1)

        def _avg_hour_to_label(values):
            if not values:
                return '-'
            avg = sum(values) / len(values)
            hour = int(avg)
            minute = int(round((avg - hour) * 60))
            period = 'AM' if hour < 12 else 'PM'
            display_hour = hour % 12 or 12
            return '%02d:%02d %s' % (display_hour, minute, period)

        stats = {
            'average_working_hours': (sum(worked_hours_list) / len(worked_hours_list)) if worked_hours_list else 0.0,
            'average_in_time': _avg_hour_to_label(check_in_hours_list),
            'average_out_time': _avg_hour_to_label(check_out_hours_list),
            'paid_days': paid_days,
        }

        return {
            'employee_name': self.name,
            'year': year,
            'month': month,
            'days': days,
            'stats': stats,
        }

    @api.model
    def get_my_attendance_month_data(self, year, month):
        """Model-level wrapper (same @api.model pattern as
        attendance_live_counter's get_my_attendance_dashboard_data):
        resolves to the current user's own employee, so the OWL widget
        never needs to know an employee id.
        """
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_('No employee record is linked to your user account.'))
        return employee.get_attendance_month_data(year, month)

    # --- Missed-punch notifications (used by hr.attendance's daily cron) ---
    def _get_hr_notification_recipients(self):
        self.ensure_one()
        recipients = self.env['res.users']
        hr_group = self.env.ref('otm_leave_attendance.group_hr_executive', raise_if_not_found=False)
        if hr_group:
            recipients |= hr_group.all_user_ids.filtered(lambda u: u.company_id.id == self.company_id.id)
        if self.parent_id and self.parent_id.user_id:
            recipients |= self.parent_id.user_id
        return recipients

    def _notify_attendance_exception(self, summary):
        """Schedule a to-do Activity on this employee's record for each HR
        Executive and their direct manager, describing the exception.
        Guarded against duplicates: won't create the same summary twice
        for the same employee on the same day, however many times the
        cron runs.
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        existing = self.env['mail.activity'].search([
            ('res_model', '=', 'hr.employee'), ('res_id', '=', self.id),
            ('summary', '=', summary), ('date_deadline', '=', today),
        ], limit=1)
        if existing:
            return
        for user in self._get_hr_notification_recipients():
            self.activity_schedule(
                'mail.mail_activity_data_todo',
                summary=summary,
                user_id=user.id,
                date_deadline=today,
            )

    # --- Weekly hours balance (make-up-time tracking) --------------------
    def get_weekly_hours_summary(self):
        """Required-vs-worked hours for the current week (Monday-Sunday).

        The point: with a shift that has different clock times on
        different days, what actually matters isn't hitting an exact
        clock-in/out time each day - it's the TOTAL hours across the
        week. If someone works 30 minutes short on Monday, that shows up
        here as a shortfall they can make up later in the same week by
        working a bit extra another day, rather than being judged purely
        day-by-day.

        Required hours is the FULL WEEK's target (target hours/day times
        every working day in the week, minus holidays and approved
        leave) - a constant for the whole week, not a running total that
        only grows as days pass. Worked hours naturally only reflects
        days that have actually happened (no attendance exists yet for
        future days), so Balance will read as a large negative number
        early in the week and close in toward zero as the week
        progresses - that's expected, not a bug: it's "how far from this
        week's goal am I so far", not "am I behind pace today".
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        week_start = today - timedelta(days=today.weekday())  # Monday
        week_end = week_start + timedelta(days=6)  # Sunday

        working_weekdays = self._get_working_weekdays()
        holiday_dates = self._get_holiday_dates(week_start, week_end)
        leave_dates = self._get_approved_leave_by_date(week_start, week_end)
        target_hours_per_day = self._attendance_target_hours() if hasattr(self, '_attendance_target_hours') else 8.0

        attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', self.id),
            ('check_in', '>=', fields.Datetime.to_string(datetime.combine(week_start, time.min))),
            ('check_in', '<', fields.Datetime.to_string(datetime.combine(week_end + timedelta(days=1), time.min))),
        ])
        worked_by_date = {}
        for attendance in attendances:
            local_date = fields.Datetime.context_timestamp(self, attendance.check_in).date()
            worked_by_date[local_date] = worked_by_date.get(local_date, 0.0) + attendance.worked_hours

        required_hours = 0.0
        worked_hours = 0.0
        current = week_start
        while current <= week_end:
            is_working_day = current.weekday() in working_weekdays
            is_holiday = current in holiday_dates
            on_leave = current in leave_dates
            if is_working_day and not is_holiday and not on_leave:
                required_hours += target_hours_per_day
            worked_hours += worked_by_date.get(current, 0.0)
            current += timedelta(days=1)

        return {
            'week_start': fields.Date.to_string(week_start),
            'week_end': fields.Date.to_string(week_end),
            'required_hours': required_hours,
            'worked_hours': worked_hours,
            'balance_hours': worked_hours - required_hours,
        }

    @api.model
    def get_my_weekly_hours_summary(self):
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_('No employee record is linked to your user account.'))
        return employee.get_weekly_hours_summary()

    def get_monthly_hours_summary(self):
        """Required-vs-worked hours for the current calendar month - same
        idea as get_weekly_hours_summary() above, just scoped to the whole
        month instead of the week. Required hours is the FULL MONTH's
        target (target hours/day times every working day in the month,
        minus holidays and approved leave) - a constant for the whole
        month, not a running total that only grows as days pass. See
        get_weekly_hours_summary()'s docstring for why Balance reads as a
        large negative number early on and closes in toward zero as the
        month progresses - same reasoning, just a longer period.
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        month_start = today.replace(day=1)
        last_day = calendar_module.monthrange(today.year, today.month)[1]
        month_end = today.replace(day=last_day)

        working_weekdays = self._get_working_weekdays()
        holiday_dates = self._get_holiday_dates(month_start, month_end)
        leave_dates = self._get_approved_leave_by_date(month_start, month_end)
        target_hours_per_day = self._attendance_target_hours() if hasattr(self, '_attendance_target_hours') else 8.0

        attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', self.id),
            ('check_in', '>=', fields.Datetime.to_string(datetime.combine(month_start, time.min))),
            ('check_in', '<', fields.Datetime.to_string(datetime.combine(month_end + timedelta(days=1), time.min))),
        ])
        worked_by_date = {}
        for attendance in attendances:
            local_date = fields.Datetime.context_timestamp(self, attendance.check_in).date()
            worked_by_date[local_date] = worked_by_date.get(local_date, 0.0) + attendance.worked_hours

        required_hours = 0.0
        worked_hours = 0.0
        current = month_start
        while current <= month_end:
            is_working_day = current.weekday() in working_weekdays
            is_holiday = current in holiday_dates
            on_leave = current in leave_dates
            if is_working_day and not is_holiday and not on_leave:
                required_hours += target_hours_per_day
            worked_hours += worked_by_date.get(current, 0.0)
            current += timedelta(days=1)

        return {
            'month_start': fields.Date.to_string(month_start),
            'month_end': fields.Date.to_string(month_end),
            'required_hours': required_hours,
            'worked_hours': worked_hours,
            'balance_hours': worked_hours - required_hours,
        }

    @api.model
    def get_my_monthly_hours_summary(self):
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_('No employee record is linked to your user account.'))
        return employee.get_monthly_hours_summary()
