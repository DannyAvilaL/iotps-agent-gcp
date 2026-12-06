import os
import json
import time
import uuid
from pathlib import Path
import requests
import google.auth
from google.auth.transport.requests import Request as GoogleRequest

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://host.docker.internal:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
GCP_PROJECT = os.getenv("GCP_PROJECT_ID", "")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
WORKFLOW_NAME = os.getenv("GCP_WORKFLOW_NAME", "itsm-remediation-workflow")
FUNCTIONS_BASE = os.getenv("GCP_FUNCTIONS_BASE", f"https://{GCP_REGION}-{GCP_PROJECT}.cloudfunctions.net")
MAX_STEPS = int(os.getenv("MAX_REACT_STEPS", "5"))

RPI_PROXY_URL = os.getenv("RPI_PROXY_URL", "http://192.168.68.109:8000")
RPI_API_KEY = os.getenv("RPI_API_KEY", "")


TOOLS_SCHEMA = json.loads((Path(__file__).parent / "tools_schema.json").read_text(encoding="utf-8"))

SYSTEM_PROMPT = """Eres un Agente Senior de Soporte de TI (ITOps).
Sigue el patrón ReAct:
1. Primero consulta la salud del servidor (get_server_health) y sus logs recientes (get_server_logs).
2. Analiza si existe una falla real (ERROR o CRITICAL).
3. Si hay falla grave (P1 o P2), invoca trigger_remediation_workflow con un diagnóstico técnico conciso.
4. Si todo está normal (INFO/WARN sin errores críticos), NO crees tickets y responde que el sistema está estable.
Responde al final con un JSON o resumen claro indicando estado, causa raíz y ticket_id (si aplica)."""


def _send_audit(
    trace_id: str,
    step_name: str,
    tool_name: str | None = None,
    input_payload: dict | None = None,
    output_payload: dict | None = None,
    latency_ms: int | None = None,
    success: bool = True,
):
    try:
        requests.post(
            f"{RPI_PROXY_URL}/api/audit",
            json={
                "trace_id": trace_id,
                "step_name": step_name,
                "tool_name": tool_name,
                "input_payload": input_payload,
                "output_payload": output_payload,
                "latency_ms": latency_ms,
                "success": success,
            },
            headers={"X-API-Key": RPI_API_KEY, "Content-Type": "application/json"},
            timeout=5,
        )
    except Exception as e:
        print(f"[AUDIT WARN] No se pudo escribir en agent_audit: {e}", flush=True)


def _get_gcp_token() -> str:
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(GoogleRequest())
    return creds.token


def _run_gcp_workflow(args: dict, trace_id: str) -> dict:
    token = _get_gcp_token()
    url = (
        f"https://workflowexecutions.googleapis.com/v1/"
        f"projects/{GCP_PROJECT}/locations/{GCP_REGION}/workflows/{WORKFLOW_NAME}/executions"
    )
    payload = {
        "argument": json.dumps({
            "server_id": args["server_id"],
            "severity": args["severity"],
            "diagnosis": args["diagnosis"],
            "idempotency_key": f"evt-{trace_id}",
        })
    }
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    r = requests.post(url, json=payload, headers=headers, timeout=15)
    r.raise_for_status()
    exec_name = r.json()["name"]

    # Polling breve hasta que el workflow termine (máx ~15s)
    poll_url = f"https://workflowexecutions.googleapis.com/v1/{exec_name}"
    for _ in range(15):
        pr = requests.get(poll_url, headers=headers, timeout=10)
        pr.raise_for_status()
        state = pr.json().get("state")
        if state == "SUCCEEDED":
            return json.loads(pr.json().get("result", "{}"))
        if state in ("FAILED", "CANCELLED"):
            return {"error": f"Workflow {state}", "detail": pr.json().get("error")}
        time.sleep(1)
    return {"status": "TIMEOUT", "execution": exec_name}


def execute_tool(name: str, args: dict, trace_id: str) -> tuple[dict, bool, int]:
    t0 = time.time()
    try:
        if name == "get_server_logs":
            r = requests.post(f"{FUNCTIONS_BASE}/get_server_logs", json=args, timeout=15)
            r.raise_for_status()
            return r.json(), True, int((time.time() - t0) * 1000)

        if name == "get_server_health":
            r = requests.post(f"{FUNCTIONS_BASE}/get_server_health", json=args, timeout=15)
            r.raise_for_status()
            return r.json(), True, int((time.time() - t0) * 1000)

        if name == "trigger_remediation_workflow":
            res = _run_gcp_workflow(args, trace_id)
            return res, ("error" not in res), int((time.time() - t0) * 1000)

        return {"error": f"Tool desconocida: {name}"}, False, int((time.time() - t0) * 1000)
    except Exception as e:
        return {"error": str(e)}, False, int((time.time() - t0) * 1000)


def run_react_agent(server_id: str, user_prompt: str) -> dict:
    trace_id = uuid.uuid4().hex[:8]
    t_start = time.time()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Servidor: {server_id}. Solicitud: {user_prompt}"},
    ]
    trace_steps = []
    ticket_id = None
    recommended_action = "NONE"

    for step in range(1, MAX_STEPS + 1):
        resp = requests.post(
            OLLAMA_URL,
            json={
                "model": OLLAMA_MODEL,
                "messages": messages,
                "tools": TOOLS_SCHEMA,
                "stream": False,
                "options": {"temperature": 0.1},
            },
            timeout=90,
        )
        resp.raise_for_status()
        msg = resp.json()["message"]
        messages.append(msg)

        tool_calls = msg.get("tool_calls") or []
        if not tool_calls:
            # El agente terminó su razonamiento
            total_ms = int((time.time() - t_start) * 1000)
            _send_audit(
                trace_id=trace_id,
                step_name="final_response",
                tool_name=None,
                input_payload={"server_id": server_id, "prompt": user_prompt},
                output_payload={
                    "ticket_id": ticket_id,
                    "recommended_action": recommended_action,
                    "final_response": msg.get("content", ""),
                },
                latency_ms=total_ms,
                success=True,
            )
            return {
                "trace_id": trace_id,
                "server_id": server_id,
                "final_response": msg.get("content", ""),
                "ticket_id": ticket_id,
                "recommended_action": recommended_action,
                "steps_used": step,
                "total_latency_ms": total_ms,
                "trace": trace_steps,
            }

        for tc in tool_calls:
            fn_name = tc["function"]["name"]
            fn_args = tc["function"].get("arguments", {})
            if isinstance(fn_args, str):
                fn_args = json.loads(fn_args)

            result, ok, latency_ms = execute_tool(fn_name, fn_args, trace_id)

            _send_audit(
                trace_id=trace_id,
                step_name=f"step_{step}",
                tool_name=fn_name,
                input_payload=fn_args,
                output_payload=result if isinstance(result, dict) else {"raw": result},
                latency_ms=latency_ms,
                success=ok,
            )

            if fn_name == "trigger_remediation_workflow" and ok:
                ticket_id = result.get("ticket_id")
                recommended_action = result.get("recommended_action", "REVIEW")

            trace_steps.append({
                "step": step,
                "tool": fn_name,
                "args": fn_args,
                "success": ok,
                "latency_ms": latency_ms,
            })
            messages.append({
                "role": "tool",
                "name": fn_name,
                "content": json.dumps(result),
            })

        
        return {
        "trace_id": trace_id,
        "server_id": server_id,
        "final_response": "Límite de pasos ReAct alcanzado (Guardrail).",
        "ticket_id": ticket_id,
        "recommended_action": recommended_action,
        "steps_used": MAX_STEPS,
        "total_latency_ms": int((time.time() - t_start) * 1000),
        "trace": trace_steps,
    }