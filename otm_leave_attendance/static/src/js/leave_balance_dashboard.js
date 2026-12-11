/** @odoo-module **/

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";
import { Component, onMounted, onWillStart, onWillUnmount, onWillUpdateProps, useRef, useState } from "@odoo/owl";

const USED_COLOR = "#f97316";
const REQUESTED_COLOR = "#a855f7";
const REMAINING_COLOR = "#3b82f6";
const EMPTY_COLOR = "#e5e7eb";

/**
 * LeaveBalanceRing
 * ===================
 * One donut ring for one Leave Type: Used / Requested / Remaining as
 * proportional segments, with the Balance number overlaid in the center
 * (a plain CSS-positioned div, not a Chart.js plugin - simplest reliable
 * way to get center text on a doughnut chart).
 *
 * Each card gets its OWN Component (rather than one shared canvas) since
 * Owl's useRef only supports one static ref per component - this is the
 * standard Owl pattern for "a chart per repeated list item".
 */
class LeaveBalanceRing extends Component {
    static template = "otm_leave_attendance.LeaveBalanceRing";
    static props = { leaveType: Object };

    setup() {
        this.canvasRef = useRef("canvas");
        this.chart = null;
        onMounted(() => this._renderChart(this.props.leaveType));
        onWillUpdateProps((nextProps) => this._renderChart(nextProps.leaveType));
        onWillUnmount(() => {
            if (this.chart) {
                this.chart.destroy();
            }
        });
    }

    _renderChart(leaveType) {
        if (!this.canvasRef.el) {
            return;
        }
        if (this.chart) {
            this.chart.destroy();
        }
        const used = Math.max(0, leaveType.used);
        const requested = Math.max(0, leaveType.requested);
        const remaining = Math.max(0, leaveType.balance);
        const hasAny = used + requested + remaining > 0;
        this.chart = new Chart(this.canvasRef.el, {
            type: "doughnut",
            data: {
                labels: ["Used", "Requested", "Remaining"],
                datasets: [{
                    data: hasAny ? [used, requested, remaining] : [1],
                    backgroundColor: hasAny ? [USED_COLOR, REQUESTED_COLOR, REMAINING_COLOR] : [EMPTY_COLOR],
                    borderWidth: 0,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "72%",
                plugins: {
                    legend: { display: false },
                    tooltip: { enabled: hasAny },
                },
            },
        });
    }

    get balanceLabel() {
        return Math.round(this.props.leaveType.balance * 100) / 100;
    }
}

/**
 * LogicLeaveBalanceDashboard
 * =============================
 * Full-page (own menu item, not nested inside Overview) grid of ring
 * cards - one per active Leave Type, always shown even at zero balance
 * so a newly-configured Leave Type is immediately visible.
 */
export class LogicLeaveBalanceDashboard extends Component {
    static template = "otm_leave_attendance.LeaveBalanceDashboard";
    static components = { LeaveBalanceRing };

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.state = useState({ loading: true, error: null, data: null });
        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this._loadData();
        });
    }

    async _loadData() {
        this.state.loading = true;
        try {
            const data = await this.orm.call("hr.employee", "get_my_leave_balance_data", []);
            this.state.data = data;
            this.state.error = null;
        } catch (error) {
            this.state.error = (error && error.data && error.data.message) || error.message || "Unable to load leave balance data.";
        } finally {
            this.state.loading = false;
        }
    }

    async onApplyLeave(leaveTypeId) {
        await this.actionService.doAction(
            {
                type: "ir.actions.act_window",
                name: "Apply Leave",
                res_model: "logic.leave.request",
                view_mode: "form",
                views: [[false, "form"]],
                target: "new",
                context: { default_leave_type_id: leaveTypeId },
            },
            { onClose: () => this._loadData() }
        );
    }

    formatDays(value) {
        return Math.round((value || 0) * 100) / 100;
    }
}

registry.category("actions").add("otm_leave_attendance.leave_balance_dashboard", LogicLeaveBalanceDashboard);
