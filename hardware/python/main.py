import time
import requests
import threading
import os
from arduino.app_utils import App, Bridge

# Ajusta estas IPs a tu red local
WSL_ORCHESTRATOR_URL = "http://192.168.68.107:8080"
ANALYZE_ENDPOINT = f"{WSL_ORCHESTRATOR_URL}/api/agent/analyze"
APPROVE_ENDPOINT = f"{WSL_ORCHESTRATOR_URL}/approve"

RPI_PROXY_URL = "http://192.168.68.109:8000"
RPI_LOGS_ENDPOINT = f"{RPI_PROXY_URL}/api/logs"
# API Key de tu Raspberry Pi (usa variable de entorno o reemplaza el valor por defecto)
RPI_API_KEY = os.getenv("RPI_API_KEY", "")
RPI_HEADERS = {
    "Content-Type": "application/json",
    "X-API-Key": RPI_API_KEY,  # Si tu proxy usa Bearer, cambia a: "Authorization": f"Bearer {RPI_API_KEY}"
}

SERVER_ID = "srv-prod-01"
SERVICE_NAME = "itops-station"
HTTP_TIMEOUT_LLM = 180
HTTP_TIMEOUT_LOG = 5

last_ticket_id = None
disk_load = 0.0
alert_lock = threading.Lock()


def log(msg: str):
    print(f"[ITOps-UNOQ] {msg}", flush=True)


def notify_ui(state: str, line1: str, line2: str):
    try:
        Bridge.notify("update_ui", state, str(line1)[:16], str(line2)[:16])
    except Exception as e:
        log(f"WARN: Error en Bridge.notify(update_ui): {e}")


def cpu_to_level(cpu_val: float) -> str:
    """Mapea el PCT de Disco a los niveles exactos aceptados por LogIn y el agente ReAct."""
    if cpu_val <= 10 :
        return "CRITICAL"
    if cpu_val <= 20:
        return "ERROR"
    if cpu_val <= 45:
        return "WARN"
    return "INFO"


def send_log_to_rpi(level: str, message: str, disk_load: float, service: str = SERVICE_NAME):
    """Cumple exactamente con el schema LogIn del proxy en la Raspberry Pi."""
    disk_usage = float(max(0.0, min(100.0, disk_load)))
    log_payload = {
        "server_id": SERVER_ID,
        "level": level,
        "service": service,
        "message": message,
        "disk_usage": disk_usage,
    }
    try:
        r = requests.post(
            RPI_LOGS_ENDPOINT,
            json=log_payload,
            headers=RPI_HEADERS,
            timeout=HTTP_TIMEOUT_LOG,
        )
        log(f"RPi Log [{r.status_code}] -> body={r.text}")
        return r.status_code == 201
    except Exception as e:
        log(f"WARN: Error enviando log a RPi: {e}")
        return False


def _process_alert(cpu_val: int):
    global last_ticket_id, last_cpu
    last_cpu = float(cpu_val)
    level = cpu_to_level(last_cpu)

    # 1. Insertar primero el evento en PostgreSQL (RPi) para que el agente ReAct lo lea
    send_log_to_rpi(
        level=level,
        message=f"Alerta física desde UNO Q: Disco al {cpu_val}%",
        disk_load=last_cpu,
    )

    # 2. Invocar al orquestador ReAct en WSL2
    payload = {
        "server_id": SERVER_ID,
        "prompt": (
            f"Alerta de carga detectada desde estación física: Capacidad en disco al {cpu_val}% (nivel {level}). "
            "Diagnostica salud y logs recientes, y ejecuta remediación si corresponde."
        ),
    }
    log(f"POST {ANALYZE_ENDPOINT} -> payload={payload}")

    try:
        resp = requests.post(ANALYZE_ENDPOINT, json=payload, timeout=HTTP_TIMEOUT_LLM)
        log(f"HTTP {resp.status_code} | body={resp.text}")
        resp.raise_for_status()

        data = resp.json()
        last_ticket_id = data.get("ticket_id")
        action = data.get("recommended_action", "NONE")
        trace_id = data.get("trace_id", "N/A")

        if last_ticket_id:
            ui_state = "HITL"
            line1 = f"TKT:{last_ticket_id}"
            line2 = str(action)
        else:
            ui_state = "OK"
            line1 = f"OK ({trace_id})"
            line2 = "Sistema estable"

        send_log_to_rpi(
            level="INFO",
            message=f"Analisis completado trace={trace_id} ticket={last_ticket_id} action={action}",
            disk_load=last_cpu,
            service="itops-orchestrator",
        )
        notify_ui(ui_state, line1, line2)

    except requests.exceptions.Timeout:
        log("ERROR: Timeout esperando respuesta de /api/agent/analyze.")
        send_log_to_rpi("ERROR", "Timeout en /api/agent/analyze", last_cpu)
        notify_ui("ERROR", "HTTP Timeout", "Check Ollama/GCP")
    except requests.exceptions.ConnectionError as e:
        log(f"ERROR de conexión hacia {ANALYZE_ENDPOINT}: {e}")
        notify_ui("ERROR", "Conn Refused", "Check port 8080")
    except Exception as e:
        log(f"ERROR en _process_alert: {e}")
        send_log_to_rpi("ERROR", f"Error en trigger_alert: {e}", last_cpu)
        notify_ui("ERROR", "Agent Error", str(e))
    finally:
        alert_lock.release()


def trigger_alert(cpu: int):
    if not alert_lock.acquire(blocking=False):
        log("Análisis ya en curso; ignorando pulsación duplicada.")
        return {"status": "busy"}

    threading.Thread(target=_process_alert, args=(int(cpu),), daemon=True).start()
    return {"status": "accepted"}


def _process_approve(approved: bool):
    if not last_ticket_id:
        log("HITL presionado pero no hay ticket_id activo para cerrar.")
        notify_ui("OK", "No Active TKT", "Ready")
        return

    close_url = f"{RPI_PROXY_URL}/api/tickets/{last_ticket_id}/close"
    log(f"PATCH {close_url} -> cerrando ticket")
    try:
        r = requests.patch(
            close_url,
            json={"status": "CLOSED"},
            headers=RPI_HEADERS,
            timeout=HTTP_TIMEOUT_LOG,
        )
        log(f"RPi Close [{r.status_code}] -> body={r.text}")
        r.raise_for_status()

        send_log_to_rpi(
            level="INFO",
            message=f"Ticket {last_ticket_id} cerrado via HITL en estación física",
            disk_load=last_cpu,
            service="hitl-operator",
        )
        notify_ui("OK", f"TKT:{last_ticket_id}", "CLOSED OK")
    except Exception as e:
        log(f"ERROR cerrando ticket {last_ticket_id}: {e}")
        notify_ui("ERROR", "Close Failed", str(e))


def approve_action(approved: int):
    threading.Thread(target=_process_approve, args=(bool(approved),), daemon=True).start()
    return {"status": "accepted"}


Bridge.provide("trigger_alert", trigger_alert)
Bridge.provide("approve_action", approve_action)

log(f"ITOps Agent Station listo | Analyze: {ANALYZE_ENDPOINT} | Logs: {RPI_LOGS_ENDPOINT}")
App.run()