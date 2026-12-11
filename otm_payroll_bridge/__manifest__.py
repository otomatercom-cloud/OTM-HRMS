# -*- coding: utf-8 -*-
{
    'name': 'Otomater Payroll Bridge',
    'version': '19.0.1.0.0',
    'category': 'Human Resources',
    'summary': 'Syncs approved Leave & Attendance leave to Payroll (hr_payroll_community) automatically',
    'description': """
Otomater Payroll Bridge
==========================
Integration layer between Otomater's `otm_leave_attendance` module and
Cybrosys's Open HRMS `hr_payroll_community` module. The two systems are
built around completely separate leave models by design -
otm_leave_attendance uses its own logic.leave.request /
logic.leave.type, while hr_payroll_community's worked-days computation
reads from Odoo's core hr.leave / hr.leave.type (via employee.list_leaves()
and employee.get_work_days_data()). Without this bridge, approving leave
in Leave & Attendance has NO effect on payroll - it would just look like
a normal, fully-paid working day.

WHAT THIS MODULE DOES
------------------------
* Adds a "Payroll Time Off Type" field to each Leave Type (Configuration >
  Leave Types > Payroll tab) - map it to an equivalent core Time Off Type,
  or leave blank if that Leave Type should NOT affect payroll at all.
* When a Leave Request with a mapped Leave Type gets approved, automatically
  creates a matching core hr.leave record (pre-approved) so
  hr_payroll_community's existing worked-days logic picks it up correctly -
  no changes to hr_payroll_community's own code.
* When that Leave Request is later cancelled, the matching hr.leave record
  is cancelled too, keeping the two systems in sync in both directions.

SETUP REQUIRED (one-time, per Leave Type you want reflected in payroll)
---------------------------------------------------------------------------
1. Time Off app > Configuration > Time Off Types: create or pick the
   matching core Time Off Type for each Otomater Leave Type.
2. On that core Time Off Type, set "Requires allocation" to No. Balance
   checking stays entirely inside Leave & Attendance (logic.leave.allocation)
   - the core Time Off Type here exists ONLY so Payroll's existing logic
   has something to read, not to duplicate balance tracking in two places.
3. Configuration > Leave Types (Leave & Attendance) > open a Leave Type >
   Payroll tab > set "Payroll Time Off Type" to the core type from step 1.
    """,
    'author': 'Otomater',
    'company': 'Otomater',
    'website': 'https://otomater.com',
    'license': 'OPL-1',
    'depends': ['otm_leave_attendance', 'hr_payroll_community', 'hr_holidays'],
    'data': [
        'views/logic_leave_type_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
