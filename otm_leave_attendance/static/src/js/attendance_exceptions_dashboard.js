/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, onWillStart, useState } from "@odoo/owl";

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

function toDateInputValue(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, "0");
    const d = String(date.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
}

/**
 * LogicAttendanceExceptionsDashboard
 * =====================================
 * Attendance exceptions for managers/HR: Late Comers, Time Not Met,
 * Missed Clock Out, Missed Clock In / Absentees - for any date (not just
 * today), and optionally narrowed to one employee. Also shows who is
 * LIVE right now (an open, uncompleted attendance record) with a manual
 * Check Out action for forgotten punches.
 *
 * Always computed live on each call - changing the date or employee
 * filter (or clicking Refresh) triggers a fresh RPC call, never reads
 * from a cache. The "currently checked in" list always reflects right
 * now regardless of the date filter, since "checked in" is inherently a
 * live concept, not something that applies to a past date.
 */
export class LogicAttendanceExceptionsDashboard extends Component {
    static template = "otm_leave_attendance.AttendanceExceptionsDashboard";

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.actionService = useService("action");
        this.state = useState({
            loading: true,
            error: null,
            data: null,
            employeeOptions: [],
            selectedDate: toDateInputValue(new Date()),
            selectedEmployeeId: "",
            currentlyCheckedIn: [],
            checkoutPendingId: null,
        });
        onWillStart(async () => {
            await this._loadEmployeeOptions();
            await Promise.all([this._loadData(), this._loadCurrentlyCheckedIn()]);
        });
    }

    async _loadEmployeeOptions() {
        try {
            this.state.employeeOptions = await this.orm.call(
                "hr.attendance", "get_my_attendance_exceptions_employee_options", []
            );
        } catch (error) {
            // Non-fatal - the dashboard still works without the filter
            // dropdown populated, just log it rather than blocking load.
            console.error("Could not load employee filter options:", error);
        }
    }

    async _loadData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call(
                "hr.attendance", "get_my_attendance_exceptions_data",
                [this.state.selectedDate, this.state.selectedEmployeeId ? parseInt(this.state.selectedEmployeeId, 10) : false]
            );
            this.state.data = data;
            this.state.error = null;
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || error.message || "Unable to load exceptions data.";
        } finally {
            this.state.loading = false;
        }
    }

    async _loadCurrentlyCheckedIn() {
        try {
            this.state.currentlyCheckedIn = await this.orm.call(
                "hr.attendance", "get_my_currently_checked_in_data", []
            );
        } catch (error) {
            console.error("Could not load the currently-checked-in list:", error);
        }
    }

    async onRefresh() {
        await Promise.all([this._loadData(), this._loadCurrentlyCheckedIn()]);
    }

    async onRegularize(employeeId) {
        await this.actionService.doAction(
            "otm_leave_attendance.logic_attendance_regularize_wizard_action",
            {
                additionalContext: {
                    default_employee_id: employeeId,
                    default_attendance_date: this.state.selectedDate,
                },
                onClose: () => this.onRefresh(),
            },
        );
    }

    async onManualCheckout(entry) {
        const confirmed = window.confirm(
            `Check out ${entry.employee_name} now?\n\n` +
            "Only do this if they genuinely forgot to punch out - this will " +
            "close their attendance record with the current time as Check Out."
        );
        if (!confirmed) {
            return;
        }
        this.state.checkoutPendingId = entry.attendance_id;
        try {
            await this.orm.call("hr.attendance", "action_manual_checkout", [entry.attendance_id]);
            this.notification.add(`${entry.employee_name} has been checked out.`, { type: "success" });
            await Promise.all([this._loadData(), this._loadCurrentlyCheckedIn()]);
        } catch (error) {
            const message = (error && error.data && error.data.message) || error.message || "Could not check out this employee.";
            this.notification.add(message, { type: "danger" });
        } finally {
            this.state.checkoutPendingId = null;
        }
    }

    onExportCsv() {
        const data = this.state.data;
        if (!data) {
            return;
        }
        const rows = [["Category", "Employee", "Detail"]];
        for (const entry of data.missed_clock_in) {
            rows.push(["Missed Clock In / Absent", entry.employee_name, ""]);
        }
        for (const entry of data.late_comers) {
            rows.push([
                "Late Comer", entry.employee_name,
                `In at ${formatTime(entry.check_in)} - late by ${formatHours(entry.late_by_hours)}`,
            ]);
        }
        for (const entry of data.time_not_met) {
            rows.push([
                "Time Not Met", entry.employee_name,
                `Worked ${formatHours(entry.worked_hours)} - short by ${formatHours(entry.short_by_hours)}`,
            ]);
        }
        for (const entry of data.missed_clock_out) {
            rows.push([
                "Missed Clock Out", entry.employee_name,
                `Checked in ${formatTime(entry.check_in)}, never checked out`,
            ]);
        }

        const csvLines = rows.map((row) =>
            row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(",")
        );
        const blob = new Blob([csvLines.join("\n")], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = `attendance_exceptions_${data.date}.csv`;
        link.click();
        URL.revokeObjectURL(url);
    }

    async onDateChange(ev) {
        this.state.selectedDate = ev.target.value;
        await this._loadData();
    }

    async onShiftDate(deltaDays) {
        const current = new Date(this.state.selectedDate + "T00:00:00");
        current.setDate(current.getDate() + deltaDays);
        this.state.selectedDate = toDateInputValue(current);
        await this._loadData();
    }

    async onToday() {
        this.state.selectedDate = toDateInputValue(new Date());
        await this._loadData();
    }

    async onEmployeeChange(ev) {
        this.state.selectedEmployeeId = ev.target.value;
        await this._loadData();
    }

    formatTime(value) {
        return formatTime(value);
    }

    formatHours(value) {
        return formatHours(value);
    }

    isEmployeeSelected(employeeId) {
        return String(employeeId) === this.state.selectedEmployeeId;
    }

    isCheckoutPending(attendanceId) {
        return this.state.checkoutPendingId === attendanceId;
    }
}

registry.category("actions").add("otm_leave_attendance.attendance_exceptions_dashboard", LogicAttendanceExceptionsDashboard);
