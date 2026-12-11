{
    'name': 'Leave & Attendance Management System',
    'version': '19.0.1.0.0',
    'category': 'Human Resources',
    'summary': 'Enterprise-grade multi-level Leave & Attendance Management System',
    'description': """
Leave & Attendance Management System
======================================
A modern, configurable Leave & Attendance system built on top of Odoo 19
Community, designed for multi-branch, multi-company organizations with
unlimited configurable approval levels.

PHASE 1
-------
* Module scaffolding, security groups and record-rule foundation.
* Branch model (multi-branch support).
* Generic, reusable multi-level Approval Workflow engine
  (logic.approval.mixin / logic.approval.level / logic.approval.line),
  used by Leave Requests (Phase 3) and Attendance Regularization
  (Phase 5).
* Employee extensions (Branch assignment).

PHASE 2 (this release)
-----------------------
* Leave Type configuration: color/icon, min/max days, monthly accrual,
  carry forward with limit, gender/department/employment-type
  restrictions, half-day/hourly support, negative balance, attachment
  requirement, notice period, probation restriction, and its own
  configurable approval chain (reusing the Phase 1 approval engine).
* Holiday Management: national/state/regional/festival/branch/company
  holidays, branch-wise and department-wise scoping, calendar view, and
  an Excel (.xlsx) bulk import wizard.
* Leave Policy: reusable bundles of Leave Type allocations that can be
  applied in bulk to a set of employees in one click.
* Leave Allocation: per-employee allocated/used/balance tracking, with a
  simple draft/confirmed/refused lifecycle.

PHASE 3 (this release)
-----------------------
* Leave Request: full employee-facing application flow built on the
  Phase 1 approval engine - each Leave Type's own configured approval
  chain is walked automatically, one approver at a time.
* Real working-day calculation (respects the employee's actual work
  schedule and excludes holidays scoped to their branch/department), half
  day and hourly leave support.
* Submission-time validation: attachment requirement, gender/department/
  employment-type/probation restrictions, notice period, min/max days,
  leave balance (including other pending requests), and overlap/duplicate
  detection.
* Balance is deducted from the matching Leave Allocation only on final
  approval, and released again on cancellation of an approved request.
* Approve / Reject / Send Back directly from the request form, gated to
  whoever the current pending approver actually is.
* Chatter-based notifications: submitted / approved / rejected / waiting-
  on-next-approver messages, plus an explicit "Notify To" list of extra
  people subscribed as followers.
* Leave Calendar (color-coded by Leave Type) and a manager-facing Team
  Calendar for direct reports.

PHASE 4 (this release)
-----------------------
* Builds on top of the existing attendance_live_counter module (real-time
  clock in/out, eSSL biometric sync, late/early computation) instead of
  duplicating it - installing this module requires attendance_live_counter.
* Attendance History dashboard: a monthly, day-by-day table (Present /
  Absent / Week Off / Holiday / On Leave, computed live from attendance,
  holiday and leave data - never a separately-maintained ledger that can
  drift out of sync) with average working hours / in-time / out-time /
  paid-days stats and CSV export.
* Attendance Calendar (month view of actual check-in/check-out records).
* Remote Work flag on attendance records.
* Excel import for bulk HISTORICAL attendance backfill (distinct from
  attendance_live_counter's real-time biometric sync).
* Manual attendance entry reuses attendance_live_counter's existing
  editable "All Attendances" screen rather than rebuilding it.

PHASE 5 (this release)
-----------------------
* Shift Management: Morning/Evening/Night/Flexible/Rotational/General
  shift profiles with grace time, break time, min/max hours, and per-day
  working-day checkboxes. Rather than reinventing working-time rules,
  each Shift generates and manages its own resource.calendar, and
  assigning a Shift to an employee automatically keeps their
  resource_calendar_id AND attendance_office_start_time in sync - so
  Leave Request's working-day math, the Attendance Dashboard, and
  hr.attendance's own late-arrival computation all respect the shift
  with no changes needed to any of them.
* Attendance Regularization: Late Entry / Early Exit / Missing Check In /
  Missing Check Out / Forgot Punch / Correction requests, built on the
  same Phase 1 approval engine as Leave Requests. Wired directly into
  Phase 4's Attendance Dashboard - each day row now has a "Regularize"
  button that opens a pre-filled request.
* Comp Off: individually-earned credits with configurable expiry,
  approved through the same shared approval engine. Automatically
  generated (as a draft, never auto-submitted) when an employee works a
  holiday, a week-off day, or significant overtime. Approval tops up the
  balance of whichever Leave Type is marked "Used for Comp Off" - so
  spending a Comp Off credit reuses Phase 3's existing Leave Request flow
  unchanged rather than inventing a second, parallel "apply leave" system.

PHASE 6 (this release)
-----------------------
* Overview dashboard: a single landing page combining Time & Attendance
  (today's worked time, weekly Chart.js bar chart, running averages),
  Leave Balance & Holiday (balance chips, upcoming holidays, 6-month
  usage chart), a color-coded monthly Calendar (reusing Phase 4's
  day-status computation), and a Request Status Summary (Leave /
  Attendance Regularization / Work From Home, each with live
  Raised/Pending/Approved/Rejected counts and a "Raise Request" button),
  plus Birthday and Work Anniversary reminders.
* "Work From Home" is modeled as an ordinary Leave Type (flagged
  is_wfh_type) rather than a separate system, so its request/approval
  counts are genuine Leave Request data, not a parallel workflow.
* Uses Odoo's own bundled Chart.js (web.chartjs_lib, the same asset the
  built-in Graph view uses) rather than vendoring a separate charting
  library.
* Average Break Duration is honestly reported as zero: this system has
  never tracked break time anywhere, so a fabricated number would be
  actively misleading. The reference design's "Auto ClockOut" chart
  series was dropped for the same reason - no such concept exists here.

Later phases (Reports/Portal/Telegram Integration, Demo Data, Testing)
are delivered incrementally on top of this foundation.

ATTENDANCE EXCEPTIONS & NOTIFICATIONS (added on request)
----------------------------------------------------------
* Attendance Exceptions dashboard (Reporting Manager+): Late Comers, Time
  Not Met, Missed Clock Out, Missed Clock In / Today's Absentees - all
  reusing existing is_late/is_left_early/working-day logic rather than
  recomputing any of it.
* Daily scheduled job (Settings > Technical > Automation > Scheduled
  Actions > "Leave & Attendance: Check Missed Punches") automatically
  notifies each employee's manager and all HR Executives (via Activity)
  the moment someone hasn't clocked in, or has an old attendance record
  that was never clocked out - deduplicated so it won't spam the same
  notice twice in one day.

EMPLOYEE-FORM & BULK ACTIONS (added on request)
-------------------------------------------------
* Employee form: "Leave Allocations" smart button opens that employee's
  allocations directly (Shift was already a plain field on this form
  since Phase 5).
* Employees list: select multiple rows > Actions (gear icon) menu now
  offers "Set Shift" and "Set Leave Allocation" (HR Manager+), each a
  small wizard that applies to every selected employee in one step -
  writing Shift reuses the existing sync logic (working calendar,
  office start time) automatically; allocations created this way go
  straight to "confirmed" rather than "draft", since this is a direct,
  deliberate HR action.
    """,
    'author': 'Otomater',
    'license': 'LGPL-3',
    'depends': ['hr', 'mail', 'calendar', 'attendance_live_counter'],
    'data': [
        'security/otm_leave_attendance_groups.xml',
        'security/ir.model.access.csv',
        'security/otm_leave_attendance_rules.xml',
        'data/logic_attendance_exceptions_cron.xml',
        'views/logic_branch_views.xml',
        'views/logic_employment_type_views.xml',
        'views/logic_approval_level_views.xml',
        'views/logic_approval_line_views.xml',
        'views/hr_employee_views.xml',
        'views/logic_leave_type_views.xml',
        'data/logic_leave_type_auto_allocate_cron.xml',
        'data/logic_leave_type_monthly_accrual_cron.xml',
        'data/logic_leave_type_demo_data.xml',
        'views/logic_holiday_views.xml',
        'wizard/logic_holiday_import_wizard_views.xml',
        'views/logic_leave_policy_views.xml',
        'views/logic_leave_allocation_views.xml',
        'views/logic_leave_balance_overview_views.xml',
        'views/logic_attendance_records_overview_views.xml',
        'views/logic_absentees_overview_views.xml',
        'views/logic_leave_request_views.xml',
        'views/hr_attendance_views.xml',
        'wizard/logic_attendance_import_wizard_views.xml',
        'views/logic_attendance_dashboard_views.xml',
        'views/logic_shift_views.xml',
        'wizard/logic_employee_bulk_shift_wizard_views.xml',
        'wizard/logic_employee_bulk_leave_allocation_wizard_views.xml',
        'wizard/logic_attendance_regularize_wizard_views.xml',
        'views/logic_regularization_request_views.xml',
        'views/logic_comp_off_views.xml',
        'views/res_company_views.xml',
        'views/logic_overview_dashboard_views.xml',
        'views/logic_leave_balance_dashboard_views.xml',
        'views/logic_attendance_exceptions_dashboard_views.xml',
        'views/otm_leave_attendance_menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'otm_leave_attendance/static/src/scss/design_tokens.scss',
            'otm_leave_attendance/static/src/scss/attendance_dashboard.scss',
            'otm_leave_attendance/static/src/scss/overview_dashboard.scss',
            'otm_leave_attendance/static/src/scss/attendance_exceptions_dashboard.scss',
            'otm_leave_attendance/static/src/scss/leave_balance_dashboard.scss',
            'otm_leave_attendance/static/src/scss/leave_balance_overview.scss',
            'otm_leave_attendance/static/src/scss/attendance_records_overview.scss',
            'otm_leave_attendance/static/src/scss/absentees_overview.scss',
            'otm_leave_attendance/static/src/js/attendance_dashboard.js',
            'otm_leave_attendance/static/src/js/overview_dashboard.js',
            'otm_leave_attendance/static/src/js/attendance_exceptions_dashboard.js',
            'otm_leave_attendance/static/src/js/leave_balance_dashboard.js',
            'otm_leave_attendance/static/src/js/leave_balance_overview.js',
            'otm_leave_attendance/static/src/js/attendance_records_overview.js',
            'otm_leave_attendance/static/src/js/absentees_overview.js',
            'otm_leave_attendance/static/src/xml/attendance_dashboard.xml',
            'otm_leave_attendance/static/src/xml/overview_dashboard.xml',
            'otm_leave_attendance/static/src/xml/attendance_exceptions_dashboard.xml',
            'otm_leave_attendance/static/src/xml/leave_balance_dashboard.xml',
            'otm_leave_attendance/static/src/xml/leave_balance_overview.xml',
            'otm_leave_attendance/static/src/xml/attendance_records_overview.xml',
            'otm_leave_attendance/static/src/xml/absentees_overview.xml',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
