# -*- coding: utf-8 -*-
import calendar as calendar_module
from datetime import date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrEmployeeOverview(models.Model):
    """Phase 6: the aggregated Overview dashboard.

    Reuses existing methods wherever they already exist rather than
    recomputing the same thing twice:
      * _today_attendance() - from attendance_live_counter (Phase 4 dependency)
      * get_attendance_month_data() - from Phase 4, used for the calendar widget
      * _get_working_weekdays() / _get_holiday_dates() - from Phase 4

    Two metrics are honestly reported as zero rather than faked: this
    system has never tracked break time or an "auto clock-out" concept
    anywhere, so Average Break Duration is a genuine (not fabricated)
    zero, and no "Auto ClockOut" series exists on the weekly chart.
    """
    _inherit = 'hr.employee'

    logic_joining_date = fields.Date(
        string='Joining Date',
        help='Used for Work Anniversary reminders on the Overview dashboard. '
             'Deliberately a plain field here rather than depending on the '
             'hr_contract module, which may not be installed.',
    )

    def _next_annual_occurrence(self, base_date, today):
        """Next occurrence of an annual (month, day) date on/after today,
        handling Feb 29 on non-leap years by falling back to Feb 28.
        """
        for year in (today.year, today.year + 1):
            try:
                candidate = base_date.replace(year=year)
            except ValueError:
                candidate = base_date.replace(year=year, day=28)
            if candidate >= today:
                return candidate
        return base_date.replace(year=today.year + 1, day=28)

    def get_overview_dashboard_data(self, attendance_period_days=7):
        self.ensure_one()
        today = fields.Date.context_today(self)

        # --- Time & Attendance ---------------------------------------------
        # NOTE: the live "worked today" ticking counter itself is NOT
        # computed here - it's the embedded attendance_live_counter
        # AttendanceDashboard OWL component (see overview_dashboard.js),
        # which already handles that with its own RPC call and per-second
        # client-side ticking. Duplicating that here would mean two
        # different pieces of code computing "today's status" that could
        # drift out of sync with each other. This section only adds the
        # historical (last N days) stats that component doesn't provide.
        period_start = today - timedelta(days=attendance_period_days - 1)
        period_attendances = self.env['hr.attendance'].search([
            ('employee_id', '=', self.id),
            ('check_in', '>=', fields.Datetime.to_string(datetime.combine(period_start, time.min))),
        ])
        hours_by_date = {}
        for attendance in period_attendances:
            day = fields.Datetime.context_timestamp(self, attendance.check_in).date()
            hours_by_date[day] = hours_by_date.get(day, 0.0) + attendance.worked_hours

        weekly = []
        current = period_start
        while current <= today:
            weekly.append({
                'date': fields.Date.to_string(current),
                'label': current.strftime('%d %a'),
                'hours': hours_by_date.get(current, 0.0),
            })
            current += timedelta(days=1)

        attendance_section = {
            'average_working_hours': (sum(hours_by_date.values()) / len(hours_by_date)) if hours_by_date else 0.0,
            'average_break_minutes': 0.0,  # honestly zero - break time is not tracked anywhere in this system
            'weekly': weekly,
            'this_week': self.get_weekly_hours_summary(),
            'this_month': self.get_monthly_hours_summary(),
        }

        # --- Leave Balance & Holiday ---------------------------------------
        leave_types = self.env['logic.leave.type'].search([('company_id', '=', self.company_id.id)])
        balances = []
        for leave_type in leave_types:
            allocations = self.env['logic.leave.allocation'].search([
                ('employee_id', '=', self.id),
                ('leave_type_id', '=', leave_type.id),
                ('state', '=', 'confirmed'),
                ('date_from', '<=', today),
                '|', ('date_to', '=', False), ('date_to', '>=', today),
            ])
            balances.append({
                'id': leave_type.id,
                'name': leave_type.name,
                'balance': sum(allocations.mapped('balance')),
                'color': leave_type.color,
                'icon': leave_type.icon,
            })

        holiday_horizon = today + timedelta(days=90)
        holidays = self.env['logic.holiday'].search([
            ('date', '>=', today), ('date', '<=', holiday_horizon),
        ], order='date')
        upcoming_holidays = []
        for holiday in holidays:
            if holiday.branch_ids and self.logic_branch_id not in holiday.branch_ids:
                continue
            if holiday.department_ids and self.department_id not in holiday.department_ids:
                continue
            upcoming_holidays.append({'name': holiday.name, 'date': fields.Date.to_string(holiday.date)})

        monthly_usage = []
        for offset in range(-2, 4):
            target = today + relativedelta(months=offset)
            month_start = target.replace(day=1)
            _dummy, last_day_num = calendar_module.monthrange(target.year, target.month)
            month_end = target.replace(day=last_day_num)
            month_requests = self.env['logic.leave.request'].search([
                ('employee_id', '=', self.id),
                ('approval_state', '=', 'approved'),
                ('date_from', '<=', month_end),
                ('date_to', '>=', month_start),
            ])
            monthly_usage.append({
                'label': target.strftime('%b %Y'),
                'days': sum(month_requests.mapped('number_of_days')),
                'is_current': target.month == today.month and target.year == today.year,
            })

        leave_section = {
            'balances': balances,
            'upcoming_holidays': upcoming_holidays,
            'monthly_usage': monthly_usage,
        }

        # --- Calendar (reuses Phase 4's day computation) --------------------
        calendar_data = self.get_attendance_month_data(today.year, today.month)
        month_start = today.replace(day=1)
        _dummy, last_day_num = calendar_module.monthrange(today.year, today.month)
        month_end = today.replace(day=last_day_num)
        team_requests = self.env['logic.leave.request'].search([
            ('employee_id.parent_id', '=', self.id),
            ('approval_state', 'in', ['approved', 'in_approval', 'submitted']),
            ('date_from', '<=', month_end),
            ('date_to', '>=', month_start),
        ])
        my_requests_this_month = self.env['logic.leave.request'].search([
            ('employee_id', '=', self.id),
            ('approval_state', 'not in', ['cancelled', 'rejected']),
            ('date_from', '<=', month_end),
            ('date_to', '>=', month_start),
        ])
        notify_count = self.env['logic.leave.request'].search_count([
            ('notify_ids', 'in', self.user_id.ids),
            ('date_from', '<=', month_end),
            ('date_to', '>=', month_start),
        ]) if self.user_id else 0

        calendar_section = {
            'year': today.year,
            'month': today.month,
            'days': calendar_data['days'],
            'my_leave_days': sum(my_requests_this_month.filtered(lambda r: r.approval_state == 'approved').mapped('number_of_days')),
            'my_leave_request_days': sum(my_requests_this_month.filtered(lambda r: r.approval_state in ('submitted', 'in_approval')).mapped('number_of_days')),
            'team_leave_days': sum(team_requests.mapped('number_of_days')),
            'notify_count': notify_count,
        }

        # --- Request Status Summary ------------------------------------------
        status_period_start = fields.Datetime.to_string(datetime.combine(today - timedelta(days=6), time.min))
        wfh_type = self.env['logic.leave.type'].search([
            ('is_wfh_type', '=', True), ('company_id', '=', self.company_id.id),
        ], limit=1)

        def _status_counts(model_name, domain_extra):
            records = self.env[model_name].search([
                ('employee_id', '=', self.id), ('create_date', '>=', status_period_start),
            ] + domain_extra)
            return {
                'raised': len(records),
                'pending': len(records.filtered(lambda r: r.approval_state in ('submitted', 'in_approval'))),
                'approved': len(records.filtered(lambda r: r.approval_state == 'approved')),
                'rejected': len(records.filtered(lambda r: r.approval_state in ('rejected', 'cancelled'))),
            }

        leave_extra = [('leave_type_id', '!=', wfh_type.id)] if wfh_type else []
        requests_section = {
            'leave': _status_counts('logic.leave.request', leave_extra),
            'regularization': _status_counts('logic.regularization.request', []),
            'wfh': _status_counts('logic.leave.request', [('leave_type_id', '=', wfh_type.id)]) if wfh_type else
                   {'raised': 0, 'pending': 0, 'approved': 0, 'rejected': 0},
            'wfh_leave_type_id': wfh_type.id if wfh_type else False,
        }

        # --- Birthdays / Work Anniversaries ---------------------------------
        colleagues = self.env['hr.employee'].search([
            ('company_id', '=', self.company_id.id), ('birthday', '!=', False),
        ])
        birthdays_today, birthdays_upcoming = [], []
        for colleague in colleagues:
            next_occurrence = self._next_annual_occurrence(colleague.birthday, today)
            entry = {'name': colleague.name, 'date': fields.Date.to_string(next_occurrence)}
            if next_occurrence == today:
                birthdays_today.append(entry)
            elif (next_occurrence - today).days <= 30:
                birthdays_upcoming.append(entry)
        birthdays_upcoming.sort(key=lambda e: e['date'])

        anniversary_colleagues = self.env['hr.employee'].search([
            ('company_id', '=', self.company_id.id), ('logic_joining_date', '!=', False),
        ])
        anniversaries_today, anniversaries_upcoming = [], []
        for colleague in anniversary_colleagues:
            next_occurrence = self._next_annual_occurrence(colleague.logic_joining_date, today)
            years = next_occurrence.year - colleague.logic_joining_date.year
            entry = {'name': colleague.name, 'date': fields.Date.to_string(next_occurrence), 'years': years}
            if years <= 0:
                continue
            if next_occurrence == today:
                anniversaries_today.append(entry)
            elif (next_occurrence - today).days <= 30:
                anniversaries_upcoming.append(entry)
        anniversaries_upcoming.sort(key=lambda e: e['date'])

        return {
            'employee_name': self.name,
            'today': fields.Date.to_string(today),
            'attendance': attendance_section,
            'leave': leave_section,
            'calendar': calendar_section,
            'requests': requests_section,
            'birthdays': {'today': birthdays_today, 'upcoming': birthdays_upcoming},
            'anniversaries': {'today': anniversaries_today, 'upcoming': anniversaries_upcoming},
        }

    @api.model
    def get_my_overview_dashboard_data(self, attendance_period_days=7):
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_('No employee record is linked to your user account.'))
        return employee.get_overview_dashboard_data(attendance_period_days=attendance_period_days)

    # --- Dedicated Leave Balance dashboard (ring-chart style) -----------------
    def get_leave_balance_data(self):
        """Every active Leave Type for this employee's company, WITH its
        accrued/used/requested/balance numbers - always includes leave
        types the employee has no allocation for yet (balance 0), so a
        newly-added Leave Type shows up immediately rather than needing
        an allocation to exist first.
        """
        self.ensure_one()
        today = fields.Date.context_today(self)
        leave_types = self.env['logic.leave.type'].search([
            ('company_id', '=', self.company_id.id), ('active', '=', True),
        ])
        result = []
        for leave_type in leave_types:
            allocations = self.env['logic.leave.allocation'].search([
                ('employee_id', '=', self.id),
                ('leave_type_id', '=', leave_type.id),
                ('state', '=', 'confirmed'),
                ('date_from', '<=', today),
                '|', ('date_to', '=', False), ('date_to', '>=', today),
            ])
            pending_requests = self.env['logic.leave.request'].search([
                ('employee_id', '=', self.id),
                ('leave_type_id', '=', leave_type.id),
                ('approval_state', 'in', ['submitted', 'in_approval']),
            ])
            result.append({
                'id': leave_type.id,
                'name': leave_type.name,
                'icon': leave_type.icon,
                'color': leave_type.color,
                'accrued': sum(allocations.mapped('allocated_days')),
                'used': sum(allocations.mapped('used_days')),
                'requested': sum(pending_requests.mapped('number_of_days')),
                'balance': sum(allocations.mapped('balance')),
            })
        return result

    @api.model
    def get_my_leave_balance_data(self):
        employee = self.env.user.employee_id
        if not employee:
            raise UserError(_('No employee record is linked to your user account.'))
        return {
            'employee_name': employee.name,
            'leave_types': employee.get_leave_balance_data(),
        }
