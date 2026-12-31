# -*- coding: utf-8 -*-
"""
fk_push.py
==========
Receiver for the "FK" HTTP push protocol used by some Lana/LanaTime devices
(e.g. LT-1000PRO) instead of ADMS/iclock. The device POSTs to "/" with
headers such as request_code / trans_id / dev_id and a JSON body:

    request_code: realtime_glog
    trans_id: RTLogSendAction
    dev_id: <Cloud ID>
    body: <4 binary bytes>{"user_id":"1","io_time":"20261231143155",
                           "io_mode":285212681,"verify_mode":1073741824,...}

nginx maps POST / (on the device's IP-only server block) to /fk/cdata.
The device is identified by its Cloud ID (stored in the registry's
"Serial" field). The reply format is a best effort: the device resends a
punch until it accepts the reply, so repeated identical punches are
de-duplicated by (device, user, io_time).
"""
import json
import logging
from datetime import datetime

from odoo import http
from odoo.http import request

from .iclock_push import LOCAL_TZ, _to_utc_string

_logger = logging.getLogger(__name__)


def _hdr(headers, name):
    """Device headers contain underscores, which Odoo's WSGI server drops.
    nginx re-sends them as X-Fk-<Name> (e.g. dev_id -> X-Fk-Dev-Id)."""
    return headers.get("X-Fk-" + name.replace("_", "-")) or headers.get(name, "")


class FkPushController(http.Controller):

    def _reply(self, headers_in, code="OK"):
        trans_id = _hdr(headers_in, "trans_id")
        dev_id = _hdr(headers_in, "dev_id")
        body = json.dumps({"response_code": code, "result": code})
        return request.make_response(body, headers=[
            ("Content-Type", "application/octet-stream"),
            ("response_code", code),
            ("trans_id", trans_id),
            ("cloud_id", dev_id),
            ("blk_no", "0"),
            ("blk_len", str(len(body))),
        ])

    @http.route("/fk/cdata", type="http", auth="none", methods=["GET", "POST"], csrf=False, save_session=False)
    def fk_cdata(self, **kwargs):
        env = request.env(su=True)
        h = request.httprequest.headers
        dev_id = _hdr(h, "dev_id")
        code = _hdr(h, "request_code")
        ip = (h.get("X-Forwarded-For") or request.httprequest.remote_addr or "").split(",")[0].strip()
        raw = request.httprequest.get_data() or b""
        _logger.info("fk: request_code=%s trans_id=%s dev_id=%s bytes=%d",
                     code, _hdr(h, "trans_id"), dev_id, len(raw))

        device = env["otm.iclock.device"]._touch(dev_id, ip)
        if not device or not device.approved:
            _logger.warning("fk: dev_id=%s not approved - approve it in Biometric Devices", dev_id)
            return self._reply(h)

        if code == "realtime_glog":
            start, end = raw.find(b"{"), raw.rfind(b"}")
            try:
                data = json.loads(raw[start:end + 1].decode("utf-8", "ignore"))
                user_id = str(data["user_id"])
                local_dt = datetime.strptime(data["io_time"], "%Y%m%d%H%M%S")
            except Exception:
                _logger.warning("fk: could not parse realtime_glog body: %r", raw[:300])
                return self._reply(h)

            ref = "fk:%s:%s:%s" % (dev_id, user_id, data["io_time"])
            if device.purpose == "door":
                Log = env["otm.iclock.log"]
                if not Log.search_count([("ref", "=", ref)]):
                    employee = env["hr.employee"].search([("attendance_device_id", "=", user_id)], limit=1)
                    Log.create({
                        "device_id": device.id, "pin": user_id,
                        "employee_id": employee.id or False,
                        "punch_time": _to_utc_string(local_dt),
                        "status_code": str(data.get("io_mode", "")),
                        "direction": "unknown",
                        "verify_mode": str(data.get("verify_mode", "")),
                        "ref": ref,
                    })
                    env["otm.iclock.device"]._touch(dev_id, ip, pushed=1)
            else:
                secret = env["ir.config_parameter"].sudo().get_param("attendance_live_counter.essl_sync_secret") or ""
                res = env["hr.employee"].sync_essl_punch(secret, user_id, _to_utc_string(local_dt), ref)
                if res.get("status") == "ok":
                    env["otm.iclock.device"]._touch(dev_id, ip, pushed=1)
        else:
            _logger.info("fk: unhandled request_code=%r headers=%s", code, dict(h))
        return self._reply(h)
