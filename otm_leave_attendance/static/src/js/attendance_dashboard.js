/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart, useState } from "@odoo/owl";

const MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
];

const STATUS_LABELS = {
    present: "Present",
    absent: "Absent",
    week_off: "Week Off",
    holiday: "Holiday",
    leave: "Leave",
    upcoming: "-",
};

function formatHours(hours) {
    const totalMinutes = Math.round((hours || 0) * 60);
    const h = Math.floor(totalMinutes / 60);
    const m = totalMinutes % 60;
    return `${h}h ${m}m`;
}

function formatTime(datetimeStr) {
    if (!datetimeStr) {
        return "-";
    }
    const iso = datetimeStr.replace(" ", "T") + "Z";
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/**
 * LogicAttendanceDashboard
 * ==========================
 * Monthly attendance history + stats, distinct from
 * attendance_live_counter's real-time ticking counter (that one is about
 * "am I checked in right now"; this one is "how did last month look").
 *
 * One RPC call per month navigation - the whole month's data comes back
 * in a single get_my_attendance_month_data() call, no per-row or
 * per-second polling.
 */
export class LogicAttendanceDashboard extends Component {
    static template = "otm_leave_attendance.AttendanceDashboard";

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        const today = new Date();
        this.state = useState({
            loading: true,
            error: null,
            data: null,
            year: today.getFullYear(),
            month: today.getMonth() + 1,
        });
        onWillStart(() => this._loadData());
    }

    async _loadData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "hr.employee", "get_my_attendance_month_data", [this.state.year, this.state.month]
            );
            this.state.data = data;
            this.state.error = null;
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || error.message || "Unable to load attendance data.";
        } finally {
            this.state.loading = false;
        }
    }

    async onPrevMonth() {
        this.state.month -= 1;
        if (this.state.month < 1) {
            this.state.month = 12;
            this.state.year -= 1;
        }
        await this._loadData();
    }

    async onNextMonth() {
        this.state.month += 1;
        if (this.state.month > 12) {
            this.state.month = 1;
            this.state.year += 1;
        }
        await this._loadData();
    }

    onExportCsv() {
        const data = this.state.data;
        if (!data) {
            return;
        }
        const header = ["Date", "Day", "Check In", "Check Out", "Worked Hours", "Remark"];
        const lines = [header.join(",")];
        for (const day of data.days) {
            const row = [
                day.date,
                day.weekday,
                formatTime(day.check_in),
                formatTime(day.check_out),
                formatHours(day.worked_hours),
                day.remark,
            ];
            lines.push(row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(","));
        }
        const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `attendance_${data.year}_${String(data.month).padStart(2, "0")}.csv`;
        link.click();
        URL.revokeObjectURL(url);
    }

    async onRegularize(day) {
        await this.actionService.doAction(
            {
                type: "ir.actions.act_window",
                name: "Request Regularization",
                res_model: "logic.regularization.request",
                view_mode: "form",
                views: [[false, "form"]],
                target: "new",
                context: {
                    default_attendance_date: day.date,
                    default_attendance_id: day.attendance_id || false,
                    default_regularization_type: day.attendance_id ? "correction" : "missing_check_in",
                },
            },
            { onClose: () => this._loadData() }
        );
    }

    get monthLabel() {
        return `${MONTH_NAMES[this.state.month - 1]} ${this.state.year}`;
    }

    get rows() {
        if (!this.state.data) {
            return [];
        }
        return this.state.data.days.map((day) => ({
            ...day,
            checkInLabel: formatTime(day.check_in),
            checkOutLabel: formatTime(day.check_out),
            workedHoursLabel: day.worked_hours ? formatHours(day.worked_hours) : "-",
            remarkLabel: STATUS_LABELS[day.status] || day.remark,
            canRegularize: day.status === "present" || day.status === "absent",
        }));
    }

    get statsAverageWorkingHoursLabel() {
        return this.state.data ? formatHours(this.state.data.stats.average_working_hours) : "-";
    }
}

registry.category("actions").add("otm_leave_attendance.attendance_dashboard", LogicAttendanceDashboard);
