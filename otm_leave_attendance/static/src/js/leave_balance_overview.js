/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { Component, useState, onWillStart } from "@odoo/owl";

/**
 * LogicLeaveBalanceOverview
 * ==========================
 * "All Employees Leave Balance" in one plain HTML table - every employee as
 * a row, every Leave Type as a column, Balance as the cell value. Built as
 * a simple Owl component (same pattern as the other dashboards in this
 * module) instead of the standard Odoo pivot view, which is powerful but
 * unfamiliar to non-technical HR users opening it for the first time.
 */
class LogicLeaveBalanceOverview extends Component {
    static template = "otm_leave_attendance.LeaveBalanceOverview";

    setup() {
        this.orm = useService("orm");

        this.state = useState({
            departmentId: false,
            departments: [],
            leaveTypes: [],
            rows: [],
            search: "",
            loading: true,
        });

        onWillStart(async () => {
            await this.loadData();
        });
    }

    async loadData() {
        this.state.loading = true;
        const data = await this.orm.call(
            "logic.leave.allocation",
            "get_leave_balance_overview",
            [],
            { department_id: this.state.departmentId || false }
        );
        this.state.leaveTypes = data.leave_types;
        this.state.rows = data.rows;
        this.state.departments = data.departments;
        this.state.loading = false;
    }

    onDepartmentChange(ev) {
        this.state.departmentId = ev.target.value ? parseInt(ev.target.value) : false;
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

    cellClass(value) {
        if (value <= 0) {
            return "obl-cell-zero";
        }
        if (value <= 2) {
            return "obl-cell-low";
        }
        return "obl-cell-ok";
    }

    formatValue(value) {
        return (Math.round(value * 100) / 100).toString();
    }
}

registry.category("actions").add("otm_leave_attendance.leave_balance_overview", LogicLeaveBalanceOverview);
