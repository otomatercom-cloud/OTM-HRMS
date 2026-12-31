# -*- coding: utf-8 -*-
"""
iclock_push.py
================
Receives attendance punches PUSHED directly by a biometric device, using
the widely-used "iclock"/ADMS push protocol (the protocol used by ZKTeco
devices and many rebranded clones - including devices sold with
vendor-branded software such as LanaTime/LanaTechTime, which several
Indian resellers bundle with the same underlying hardware/firmware).

WHY THIS EXISTS, AS WELL AS essl_bridge.py
-------------------------------------------
essl_bridge.py POLLS a local SQL Server database that the device's own
desktop software (eTimeTrackLite) writes to - it needs a Windows machine
running that software, plus the bridge script, both kept alive 24x7.

A push-capable device instead calls Odoo directly and immediately over
HTTP, in real time, with no separate script to keep running at all. If
the device loses connectivity, it buffers the punch on-device and
resends once connectivity is back (device/firmware behaviour, not
anything this controller needs to handle).

DEVICE-SIDE SETUP
------------------
On the device's own menu (usually under Comm. > Cloud Server Setting, or
ADMS Setting - exact wording varies by vendor/firmware), set:
    Server Address : this Odoo server's domain (e.g. hrms.logiceducation.org)
    Server Port     : 443 if the device supports HTTPS, else 80
    Enable Domain Name : Yes (if the device has this toggle, so it uses
                          the domain above over HTTPS rather than a bare
                          IP over HTTP)
Most device firmware is hardcoded to call /iclock/cdata and
/iclock/getrequest regardless of any "path" field you're given to fill
in, so nothing else needs configuring on the device for those two paths
to be reached - but see "IF THE DEVICE'S PATH DIFFERS" below.

ACCESS CONTROL
---------------
This endpoint is necessarily auth='none' (unauthenticated, Odoo-user-wise)
since the device has no Odoo login of its own, unlike essl_bridge.py's
API-key login. Before a push is trusted, the device's serial number (SN)
must be listed in Settings > Attendances > Live Attendance Counter >
"Allowed Push Device Serials" (res.company.iclock_allowed_serials) - a
push from an unlisted serial is logged and rejected. A serial number is
not secret (it's often printed on a label on the device itself), so this
is a basic access-control layer, not cryptographic security - for a
device reachable from the open internet, also restrict the path at the
firewall/reverse-proxy to the device's own public IP where possible.

IF THE DEVICE'S PUSH FORMAT DIFFERS FROM WHAT'S PARSED HERE
--------------------------------------------------------------
The ATTLOG line format parsed below (PIN, time, status, verify-mode, ...,
tab-separated) is the documented standard, but some firmware/vendor
builds vary field order or separator. Every line that fails to parse is
logged at WARNING level with the full raw text (see _parse_attlog_line
callers below) - nothing is silently dropped. If real pushes from your
device show up in the Odoo log as "could not parse ATTLOG line", send
that exact logged line back for the parser to be adjusted - don't guess
a fix without seeing the real data.

TIMEZONE
---------
Like essl_bridge.py, this assumes the device's own clock is set to
Asia/Kolkata (edit LOCAL_TZ_NAME below if that's ever not the case) and
converts to UTC before calling hr.employee.sync_essl_punch, which always
expects a UTC string.
"""

import hashlib
import logging
import re
from datetime import datetime

import pytz

from odoo import fields, http
from odoo.http import request

_logger = logging.getLogger(__name__)

LOCAL_TZ_NAME = "Asia/Kolkata"
LOCAL_TZ = pytz.timezone(LOCAL_TZ_NAME)

# Standard iclock ATTLOG field order. Only the first two (PIN, time) are
# actually used by this integration - the rest are logged for visibility
# but not currently acted on.
_ATTLOG_FIELDS = ["pin", "time", "status", "verify", "work_code"]


def _to_utc_string(local_naive_dt):
    localized = LOCAL_TZ.localize(local_naive_dt)
    utc_dt = localized.astimezone(pytz.utc).replace(tzinfo=None)
    return utc_dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_attlog_line(line):
    """One push line -> (device_id, naive local datetime), or None if it
    doesn't look like a punch line at all (blank, header noise, etc.) -
    callers log the raw line whenever this returns None so nothing is
    silently lost.
    """
    parts = re.split(r"\t+", line)
    if len(parts) < 2:
        parts = re.split(r" {2,}", line)
    if len(parts) < 2:
        return None

    device_id = parts[0].strip()
    time_str = parts[1].strip()
    if not device_id:
        return None

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return device_id, datetime.strptime(time_str, fmt)
        except ValueError:
            continue
    return None


def _parse_extra(line):
    parts = re.split(r"\t+", line)
    if len(parts) < 2:
        parts = re.split(r" {2,}", line)
    status = parts[2].strip() if len(parts) > 2 else ""
    verify = parts[3].strip() if len(parts) > 3 else ""
    return status, verify


class IclockPushController(http.Controller):

    def _is_serial_allowed(self, env, serial):
        # Approved registered devices, plus the legacy comma-separated
        # company field. Unknown serials are auto-listed (not approved)
        # by _touch so an admin can approve them from the Devices list.
        if env["otm.iclock.device"].search_count([("serial", "=", serial), ("approved", "=", True)]):
            return True
        companies = env["res.company"].sudo().search([])
        allowed_raw = ",".join(filter(None, companies.mapped("iclock_allowed_serials")))
        return serial in {s.strip() for s in allowed_raw.split(",") if s.strip()}

    def _device_ref(self, serial, raw_line):
        fingerprint = hashlib.md5(raw_line.encode("utf-8", "ignore")).hexdigest()[:12]
        return f"iclock:{serial}:{fingerprint}"

    @http.route("/iclock/cdata", type="http", auth="none", methods=["GET", "POST"], csrf=False, save_session=False)
    def iclock_cdata(self, **kwargs):
        env = request.env(su=True)
        serial = kwargs.get("SN") or kwargs.get("sn") or "unknown"
        ip = request.httprequest.headers.get("X-Forwarded-For", request.httprequest.remote_addr or "").split(",")[0].strip()
        device_rec = env["otm.iclock.device"]._touch(serial, ip)

        if request.httprequest.method == "GET":
            # Device handshake/registration ping on first contact, or
            # periodically to refresh its own config - just acknowledge
            # so the device considers itself connected. No punch data in
            # a GET; the actual log push always arrives as POST below.
            _logger.info("iclock: handshake GET from SN=%s", serial)
            return request.make_response("OK", headers=[("Content-Type", "text/plain")])

        if not self._is_serial_allowed(env, serial):
            _logger.warning(
                "iclock: rejected push from unlisted serial SN=%s - add it to "
                "Settings > Attendances > Live Attendance Counter > Allowed "
                "Push Device Serials once you've confirmed this is your device.",
                serial,
            )
            return request.make_response("OK", headers=[("Content-Type", "text/plain")])

        table = (kwargs.get("table") or "").upper()
        if table and table != "ATTLOG":
            # OPERLOG / userinfo / fingerprint-template pushes etc. - not
            # attendance punches. Acknowledge so the device doesn't keep
            # retrying, but there's nothing to sync.
            _logger.info("iclock: ignoring non-ATTLOG push table=%s SN=%s", table, serial)
            return request.make_response("OK", headers=[("Content-Type", "text/plain")])

        body = request.httprequest.get_data(as_text=True) or ""
        secret = env["ir.config_parameter"].sudo().get_param("attendance_live_counter.essl_sync_secret") or ""

        synced = duplicate = errors = 0
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            parsed = _parse_attlog_line(line)
            if not parsed:
                _logger.warning(
                    "iclock: could not parse ATTLOG line from SN=%s - sending this "
                    "exact line back lets the parser be corrected: %r",
                    serial, raw_line,
                )
                errors += 1
                continue

            device_id, local_dt = parsed
            device_ref = self._device_ref(serial, line)
            if device_rec and device_rec.purpose == "door":
                # Door device: log entry/exit only, never touch attendance.
                try:
                    if env["otm.iclock.log"].search_count([("ref", "=", device_ref)]):
                        duplicate += 1
                        continue
                    status_code, verify = _parse_extra(line)
                    employee = env["hr.employee"].search([("attendance_device_id", "=", device_id)], limit=1)
                    env["otm.iclock.log"].create({
                        "device_id": device_rec.id, "pin": device_id,
                        "employee_id": employee.id or False,
                        "punch_time": _to_utc_string(local_dt),
                        "status_code": status_code,
                        "direction": env["otm.iclock.log"]._direction_from_status(status_code),
                        "verify_mode": verify, "ref": device_ref,
                    })
                    synced += 1
                except Exception:
                    _logger.exception("iclock: error saving door log SN=%s line=%r", serial, raw_line)
                    errors += 1
                continue
            try:
                result = env["hr.employee"].sync_essl_punch(
                    secret, device_id, _to_utc_string(local_dt), device_ref,
                )
            except Exception:
                _logger.exception(
                    "iclock: error syncing push punch device_id=%s time=%s SN=%s",
                    device_id, local_dt, serial,
                )
                errors += 1
                continue

            status = result.get("status")
            if status == "ok":
                synced += 1
            elif status == "duplicate":
                duplicate += 1
            else:
                _logger.warning(
                    "iclock: punch not applied device_id=%s time=%s SN=%s: %s",
                    device_id, local_dt, serial, result.get("message"),
                )
                errors += 1

        env["otm.iclock.device"]._touch(serial, ip, pushed=synced)
        _logger.info(
            "iclock: SN=%s push batch done - %d synced, %d duplicate, %d errors",
            serial, synced, duplicate, errors,
        )
        # The device only needs a 200 "OK" body to consider the batch
        # delivered and stop retrying it - no structured response expected.
        return request.make_response("OK", headers=[("Content-Type", "text/plain")])

    @http.route("/iclock/getrequest", type="http", auth="none", methods=["GET"], csrf=False, save_session=False)
    def iclock_getrequest(self, **kwargs):
        serial = kwargs.get("SN") or kwargs.get("sn") or "unknown"
        ip = request.httprequest.headers.get("X-Forwarded-For", request.httprequest.remote_addr or "").split(",")[0].strip()
        env = request.env(su=True)
        device = env["otm.iclock.device"]._touch(serial, ip)
        if device and device.approved:
            cmds = env["otm.iclock.command"].search(
                [("device_id", "=", device.id), ("state", "=", "pending")], order="id", limit=10)
            if cmds:
                cmds.write({"state": "sent", "sent_date": fields.Datetime.now()})
                body = "\n".join("C:%d:%s" % (c.id, c.command) for c in cmds)
                return request.make_response(body, headers=[("Content-Type", "text/plain")])
        # The device periodically asks "any commands queued for me?"
        # (e.g. remote reboot, time sync, remote user enrollment). Odoo
        # never queues device commands, so always answer empty - a
        # device still expects SOME response here to consider itself
        # online with the server, even though there's nothing to send.
        return request.make_response("OK", headers=[("Content-Type", "text/plain")])

    @http.route("/iclock/devicecmd", type="http", auth="none", methods=["POST"], csrf=False, save_session=False)
    def iclock_devicecmd(self, **kwargs):
        # The device reports the result of commands it fetched, one per
        # line: ID=<id>&Return=<code>&CMD=<name>
        env = request.env(su=True)
        serial = kwargs.get("SN") or kwargs.get("sn") or ""
        device = env["otm.iclock.device"].search([("serial", "=", serial), ("approved", "=", True)], limit=1)
        if device:
            for line in (request.httprequest.get_data(as_text=True) or "").splitlines():
                params = dict(p.split("=", 1) for p in line.strip().split("&") if "=" in p)
                try:
                    cmd_id, code = int(params.get("ID", "")), int(params.get("Return", "-1"))
                except ValueError:
                    continue
                env["otm.iclock.command"].search(
                    [("id", "=", cmd_id), ("device_id", "=", device.id)])._ack(code)
        return request.make_response("OK", headers=[("Content-Type", "text/plain")])
