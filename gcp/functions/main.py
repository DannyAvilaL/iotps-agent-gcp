import os
import json
import time
import logging
from datetime import datetime, timezone
import requests
import functions_framework

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("itops-tools")

RPI_PROXY_URL = os.getenv("RPI_PROXY_URL", "").rstrip("/")
API_KEY = os.getenv("RPI_API_KEY", "")

HEADERS = {
    "X-API-Key": API_KEY,
    "Content-Type": "application/json",
}

def _log_event(tool: str, status: str, latency_ms: int, extra: dict = None):
    entry = {
        "severity": "INFO" if status == "ok" else "ERROR",
        "tool_name": tool,
        "status": status,
        "latency_ms": latency_ms,
        **(extra or {}),
    }
    print(json.dumps(entry))

def _json_resp(body: dict, code: int = 200):
    return (json.dumps(body), code, {"Content-Type": "application/json"})

# ---------------------------------------------------------
# 1. get_server_logs
# ---------------------------------------------------------
@functions_framework.http
def get_server_logs(request):
    t0 = time.time()
    data = request.get_json(silent=True) or {}
    server_id = data.get("server_id")
    limit = int(data.get("limit", 10))

    if not server_id:
        return _json_resp({"error": "Missing required field: server_id"}, 400)

    try:
        r = requests.get(
            f"{RPI_PROXY_URL}/api/logs/{server_id}",
            params={"limit": limit},
            headers=HEADERS,
            timeout=10,
        )
        r.raise_for_status()
        res = r.json()
        ms = int((time.time() - t0) * 1000)
        _log_event("get_server_logs", "ok", ms, {"server_id": server_id, "error_count": res.get("error_count")})
        return _json_resp(res, 200)
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        _log_event("get_server_logs", "error", ms, {"error": str(e)})
        return _json_resp({"error": "Upstream proxy error", "detail": str(e)}, 502)

# ---------------------------------------------------------
# 2. get_server_health
# ---------------------------------------------------------
@functions_framework.http
def get_server_health(request):
    t0 = time.time()
    data = request.get_json(silent=True) or {}
    server_id = data.get("server_id")

    if not server_id:
        return _json_resp({"error": "Missing required field: server_id"}, 400)

    try:
        r = requests.get(f"{RPI_PROXY_URL}/api/health/{server_id}", headers=HEADERS, timeout=10)
        r.raise_for_status()
        res = r.json()
        ms = int((time.time() - t0) * 1000)
        _log_event("get_server_health", "ok", ms, {"server_id": server_id, "disk_usage": res.get("disk_usage")})
        return _json_resp(res, 200)
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        _log_event("get_server_health", "error", ms, {"error": str(e)})
        return _json_resp({"error": "Upstream proxy error", "detail": str(e)}, 502)

# ---------------------------------------------------------
# 3. check_maintenance_window
# ---------------------------------------------------------
@functions_framework.http
def check_maintenance_window(request):
    t0 = time.time()
    data = request.get_json(silent=True) or {}
    server_id = data.get("server_id")
    force_open = data.get("force_open", False)  # Útil para demos

    if not server_id:
        return _json_resp({"error": "Missing required field: server_id"}, 400)

    # Ventana simulada: permitida de 22:00 a 06:00 UTC o si force_open=True
    hour_utc = datetime.now(timezone.utc).hour
    allowed = force_open or (hour_utc >= 22 or hour_utc < 6)

    res = {
        "server_id": server_id,
        "allowed": allowed,
        "window": "22:00-06:00 UTC",
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    ms = int((time.time() - t0) * 1000)
    _log_event("check_maintenance_window", "ok", ms, {"server_id": server_id, "allowed": allowed})
    return _json_resp(res, 200)

# ---------------------------------------------------------
# 4. create_itsm_ticket (Idempotente)
# ---------------------------------------------------------
@functions_framework.http
def create_itsm_ticket(request):
    t0 = time.time()
    data = request.get_json(silent=True) or {}
    required = ["idempotency_key", "server_id", "severity", "diagnosis"]
    missing = [k for k in required if not data.get(k)]

    if missing:
        return _json_resp({"error": f"Missing fields: {', '.join(missing)}"}, 400)

    try:
        r = requests.post(f"{RPI_PROXY_URL}/api/tickets", json=data, headers=HEADERS, timeout=10)
        r.raise_for_status()
        res = r.json()
        ms = int((time.time() - t0) * 1000)
        _log_event("create_itsm_ticket", "ok", ms, {"ticket_id": res.get("ticket_id"), "idempotent_hit": res.get("idempotent_hit")})
        return _json_resp(res, 200)
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        _log_event("create_itsm_ticket", "error", ms, {"error": str(e)})
        return _json_resp({"error": "Failed to create ticket", "detail": str(e)}, 502)

# ---------------------------------------------------------
# 5. send_oncall_alert
# ---------------------------------------------------------
@functions_framework.http
def send_oncall_alert(request):
    t0 = time.time()
    data = request.get_json(silent=True) or {}
    ticket_id = data.get("ticket_id")
    message = data.get("message")
    channel = data.get("channel", "oncall-default")

    if not ticket_id or not message:
        return _json_resp({"error": "Missing ticket_id or message"}, 400)

    delivered = True
    mode = "mock_log"
    if WEBHOOK_URL:
        try:
            r = requests.post(WEBHOOK_URL, json={"content": f"[{ticket_id}] {message}"}, timeout=5)
            r.raise_for_status()
            mode = "webhook"
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            _log_event("send_oncall_alert", "error", ms, {"ticket_id": ticket_id, "error": str(e)})
            return _json_resp({"delivered": False, "error": str(e)}, 502)

    ms = int((time.time() - t0) * 1000)
    res = {"delivered": delivered, "mode": mode, "channel": channel, "ticket_id": ticket_id, "latency_ms": ms}
    _log_event("send_oncall_alert", "ok", ms, res)
    return _json_resp(res, 200)