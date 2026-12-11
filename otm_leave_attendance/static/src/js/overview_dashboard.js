/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";
import { Component, onMounted, onPatched, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { AttendanceDashboard } from "@attendance_live_counter/js/attendance_dashboard";

const WEEKDAY_HEADERS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
];

function formatHours(hours) {
    const totalMinutes = Math.round((hours || 0) * 60);
    const h = Math.floor(totalMinutes / 60);
    const m = totalMinutes % 60;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00`;
}

function formatDateLabel(dateStr) {
    const d = new Date(dateStr + "T00:00:00");
    return `${d.getDate()}-${MONTH_NAMES[d.getMonth()].slice(0, 3)}-${d.getFullYear()}`;
}

/**
 * LogicOverviewDashboard
 * ========================
 * The "Overview" landing dashboard: Time & Attendance, Leave Balance &
 * Holiday, Calendar, and Request Status Summary widgets, backed by a
 * single get_my_overview_dashboard_data() RPC call.
 *
 * Two Chart.js bar charts (attendance week, leave-usage-by-month) use
 * Odoo's own bundled Chart.js via loadBundle("web.chartjs_lib") - the
 * exact same mechanism the built-in Graph view uses, not a separately
 * vendored charting library.
 */
export class LogicOverviewDashboard extends Component {
    static template = "otm_leave_attendance.OverviewDashboard";
    static components = { AttendanceDashboard };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.attendanceChartRef = useRef("attendanceChart");
        this.leaveChartRef = useRef("leaveChart");
        this.attendanceChart = null;
        this.leaveChart = null;

        this.state = useState({
            loading: true,
            error: null,
            data: null,
        });

        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this._loadData();
        });

        // onMounted/onPatched (not a setTimeout guess) - these fire only
        // AFTER Owl has actually finished inserting/updating the DOM, so
        // the <canvas> elements are guaranteed to exist by the time this
        // runs. _renderCharts() itself is a safe no-op if state.data isn't
        // loaded yet or a canvas ref isn't there, so calling it on every
        // patch is cheap and correct rather than racy.
        onMounted(() => this._renderCharts());
        onPatched(() => this._renderCharts());

        onWillUnmount(() => {
            if (this.attendanceChart) {
                this.attendanceChart.destroy();
            }
            if (this.leaveChart) {
                this.leaveChart.destroy();
            }
        });
    }

    async _loadData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("hr.employee", "get_my_overview_dashboard_data", [7]);
            this.state.data = data;
            this.state.error = null;
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || error.message || "Unable to load dashboard data.";
        } finally {
            this.state.loading = false;
        }
    }

    _renderCharts() {
        if (!this.state.data) {
            return;
        }
        this._renderAttendanceChart();
        this._renderLeaveChart();
    }

    _renderAttendanceChart() {
        if (!this.attendanceChartRef.el) {
            return;
        }
        if (this.attendanceChart) {
            this.attendanceChart.destroy();
        }
        const weekly = this.state.data.attendance.weekly;
        this.attendanceChart = new Chart(this.attendanceChartRef.el, {
            type: "bar",
            data: {
                labels: weekly.map((d) => d.label),
                datasets: [{
                    label: "Work Hours",
                    data: weekly.map((d) => Math.round(d.hours * 100) / 100),
                    backgroundColor: "#22c55e",
                    borderRadius: 4,
                    maxBarThickness: 36,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: true, position: "bottom" } },
                scales: {
                    y: { beginAtZero: true, title: { display: true, text: "Hours" } },
                },
            },
        });
    }

    _renderLeaveChart() {
        if (!this.leaveChartRef.el) {
            return;
        }
        if (this.leaveChart) {
            this.leaveChart.destroy();
        }
        const monthly = this.state.data.leave.monthly_usage;
        this.leaveChart = new Chart(this.leaveChartRef.el, {
            type: "bar",
            data: {
                labels: monthly.map((d) => d.label),
                datasets: [{
                    label: "Leave Days",
                    data: monthly.map((d) => d.days),
                    backgroundColor: monthly.map((d) => (d.is_current ? "#3b82f6" : "#93c5fd")),
                    borderRadius: 4,
                    maxBarThickness: 36,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: true, position: "bottom" } },
                scales: {
                    y: { beginAtZero: true },
                },
            },
        });
    }

    async onRaiseLeaveRequest() {
        await this._openRequestForm("logic.leave.request", {});
    }

    async onApplyLeaveForType(leaveTypeId) {
        await this._openRequestForm("logic.leave.request", { default_leave_type_id: leaveTypeId });
    }

    async onRaiseWfhRequest() {
        const wfhTypeId = this.state.data.requests.wfh_leave_type_id;
        if (!wfhTypeId) {
            this.actionService.doAction({
                type: "ir.actions.client",
                tag: "display_notification",
                params: {
                    title: "No Work From Home Leave Type configured",
                    message: 'Mark one Leave Type as "Used for Work From Home" in Configuration > Leave Types first.',
                    type: "warning",
                },
            });
            return;
        }
        await this._openRequestForm("logic.leave.request", { default_leave_type_id: wfhTypeId });
    }

    async onRaiseRegularization() {
        await this._openRequestForm("logic.regularization.request", {});
    }

    async _openRequestForm(resModel, context) {
        await this.actionService.doAction(
            {
                type: "ir.actions.act_window",
                name: "New Request",
                res_model: resModel,
                view_mode: "form",
                views: [[false, "form"]],
                target: "new",
                context,
            },
            { onClose: () => this._loadData() }
        );
    }

    get calendarWeeks() {
        const data = this.state.data;
        if (!data) {
            return [];
        }
        const firstOfMonth = new Date(data.calendar.year, data.calendar.month - 1, 1);
        const leadingBlanks = firstOfMonth.getDay();
        const cells = [];
        for (let i = 0; i < leadingBlanks; i++) {
            cells.push(null);
        }
        for (const day of data.calendar.days) {
            cells.push(day);
        }
        while (cells.length % 7 !== 0) {
            cells.push(null);
        }
        const weeks = [];
        for (let i = 0; i < cells.length; i += 7) {
            weeks.push(cells.slice(i, i + 7));
        }
        return weeks;
    }

    get weekdayHeaders() {
        return WEEKDAY_HEADERS;
    }

    get calendarMonthLabel() {
        const data = this.state.data;
        return data ? `${MONTH_NAMES[data.calendar.month - 1]} ${data.calendar.year}` : "";
    }

    get averageWorkingHoursLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.average_working_hours) : "-";
    }

    get averageBreakLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.average_break_minutes / 60) : "-";
    }

    get thisWeekRequiredLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.this_week.required_hours) : "-";
    }

    get thisWeekWorkedLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.this_week.worked_hours) : "-";
    }

    get thisWeekBalanceLabel() {
        if (!this.state.data) {
            return "-";
        }
        const balance = this.state.data.attendance.this_week.balance_hours;
        const sign = balance > 0 ? "+" : balance < 0 ? "-" : "";
        return sign + formatHours(Math.abs(balance));
    }

    get thisWeekBalanceStatus() {
        if (!this.state.data) {
            return "even";
        }
        const balance = this.state.data.attendance.this_week.balance_hours;
        if (balance < -0.01) {
            return "short";
        }
        if (balance > 0.01) {
            return "surplus";
        }
        return "even";
    }

    get thisMonthRequiredLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.this_month.required_hours) : "-";
    }

    get thisMonthWorkedLabel() {
        return this.state.data ? formatHours(this.state.data.attendance.this_month.worked_hours) : "-";
    }

    get thisMonthBalanceLabel() {
        if (!this.state.data) {
            return "-";
        }
        const balance = this.state.data.attendance.this_month.balance_hours;
        const sign = balance > 0 ? "+" : balance < 0 ? "-" : "";
        return sign + formatHours(Math.abs(balance));
    }

    get thisMonthBalanceStatus() {
        if (!this.state.data) {
            return "even";
        }
        const balance = this.state.data.attendance.this_month.balance_hours;
        if (balance < -0.01) {
            return "short";
        }
        if (balance > 0.01) {
            return "surplus";
        }
        return "even";
    }

    formatBalance(value) {
        return Math.round((value || 0) * 100) / 100;
    }

    formatHolidayDate(dateStr) {
        return formatDateLabel(dateStr);
    }

    formatPersonDate(dateStr) {
        const d = new Date(dateStr + "T00:00:00");
        return `${MONTH_NAMES[d.getMonth()].slice(0, 3)}-${d.getFullYear()}`;
    }
}

registry.category("actions").add("otm_leave_attendance.overview_dashboard", LogicOverviewDashboard);
