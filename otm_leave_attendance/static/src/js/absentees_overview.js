/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, useState, onWillStart } from "@odoo/owl";

/**
 * LogicAbsenteesOverview
 * =========================
 * "Absentees" in one plain Owl HTML table - same look/pattern as "All
 * Attendance Records" (attendance_records_overview.js), but one row per
 * employee per date they were absent (working day, not a holiday, not on
 * approved leave, no attendance punch) instead of one row per punch.
 * Separate screen/menu item, own action id.
 */
class LogicAbsenteesOverview extends Component {
    static template = "otm_leave_attendance.AbsenteesOverview";

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");

        const today = new Date();
        const monthStart = new Date(today.getFullYear(), today.getMonth(), 1);

        this.state = useState({
            dateFrom: this._fmt(monthStart),
            dateTo: this._fmt(today),
            employeeId: false,
            employees: [],
            search: "",
            rows: [],
            loading: true,
        });

        onWillStart(async () => {
            this.state.employees = await this.orm.call(
                "hr.attendance", "get_my_attendance_exceptions_employee_options", []
            );
            await this.loadData();
        });
    }

    _fmt(d) {
        return d.toISOString().slice(0, 10);
    }

    async loadData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "hr.attendance",
                "get_absentees_overview",
                [this.state.dateFrom, this.state.dateTo],
                { employee_id: this.state.employeeId || false }
            );
            this.state.rows = data.rows;
        } finally {
            this.state.loading = false;
        }
    }

    onDateChange(ev, field) {
        this.state[field] = ev.target.value;
        this.loadData();
    }

    onToday() {
        const today = this._fmt(new Date());
        this.state.dateFrom = today;
        this.state.dateTo = today;
        this.loadData();
    }

    onYesterday() {
        const yesterday = new Date();
        yesterday.setDate(yesterday.getDate() - 1);
        const y = this._fmt(yesterday);
        this.state.dateFrom = y;
        this.state.dateTo = y;
        this.loadData();
    }

    onEmployeeChange(ev) {
        this.state.employeeId = ev.target.value ? parseInt(ev.target.value) : false;
        this.loadData();
    }

    onSearchInput(ev) {
        this.state.search = ev.target.value;
    }

    get filteredRows() {
        const q = this.state.search.trim().toLowerCase();
        if (!q) {
            return this.state.rows;
        }
        return this.state.rows.filter(
            (row) =>
                row.employee_name.toLowerCase().includes(q) ||
                row.department.toLowerCase().includes(q)
        );
    }

    async onRegularize(row) {
        await this.actionService.doAction(
            "otm_leave_attendance.logic_attendance_regularize_wizard_action",
            {
                additionalContext: {
                    default_employee_id: row.employee_id,
                    default_attendance_date: row.absent_date,
                },
                onClose: () => this.loadData(),
            }
        );
    }

    onExportCsv() {
        const headers = ["Employee", "Department", "Date", "Day"];
        const escape = (value) => `"${String(value).replace(/"/g, '""')}"`;
        const lines = [headers.map(escape).join(",")];
        for (const row of this.filteredRows) {
            lines.push([
                row.employee_name,
                row.department,
                row.absent_date,
                row.weekday,
            ].map(escape).join(","));
        }
        const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = `absentees_${this.state.dateFrom}_to_${this.state.dateTo}.csv`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(link.href);
    }
}

registry.category("actions").add("otm_leave_attendance.absentees_overview", LogicAbsenteesOverview);
