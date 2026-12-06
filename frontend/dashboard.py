import os
import requests
import pandas as pd
import streamlit as st
from datetime import datetime

RPI_PROXY_URL = os.getenv("RPI_PROXY_URL", "http://<IP_RPI>:5000")
RPI_API_KEY = os.getenv("RPI_API_KEY", "")
HEADERS = {"X-API-Key": RPI_API_KEY}

st.set_page_config(page_title="ITOps Agent Monitor", layout="wide")
st.title("ITOps ReAct Agent — Propuestas y Auditoría")


def check_db_health() -> tuple[bool, str]:
    try:
        r = requests.get(f"{RPI_PROXY_URL}/health", timeout=30)
        data = r.json()
        if r.status_code == 200 and data.get("database") == "up":
            return True, f"PostgreSQL UP ({data.get('latency_ms', 0)} ms)"
        return False, f"PostgreSQL DOWN: {data.get('detail', r.text)}"
    except Exception as e:
        return False, f"Proxy RPi inaccesible ({RPI_PROXY_URL}): {e}"


def fetch_json(path: str):
    r = requests.get(f"{RPI_PROXY_URL}{path}", headers=HEADERS, timeout=5)
    r.raise_for_status()
    return r.json()


@st.fragment(run_every="30s")
def live_monitor():
    now_str = datetime.now().strftime("%H:%M:%S")
    db_ok, db_msg = check_db_health()

    col_status, col_btn = st.columns([4, 1])
    with col_status:
        if db_ok:
            st.success(f"🟢 {db_msg} · Última actualización: {now_str} (auto cada 30s)")
        else:
            st.error(f"🔴 {db_msg} · Intento: {now_str} (reintentando en 30s)")
    with col_btn:
        if st.button("Actualizar ahora", use_container_width=True):
            st.rerun(scope="fragment")

    if not db_ok:
        return

    try:
        audits = fetch_json("/api/audit?limit=100")["audits"]
        tickets = fetch_json("/api/tickets?limit=30")["tickets"]
    except Exception as e:
        st.error(f"Error consultando /api/audit o /api/tickets: {e}")
        return

    # --- KPIs ---
    open_tickets = [t for t in tickets if t.get("status") not in ("CLOSED", "RESOLVED")]
    unique_traces = len({a["trace_id"] for a in audits})
    avg_latency = (
        int(sum(a["latency_ms"] for a in audits if a.get("latency_ms")) / max(1, len(audits)))
        if audits
        else 0
    )

    k1, k2, k3 = st.columns(3)
    k1.metric("Trazas registradas", unique_traces)
    k2.metric("Tickets abiertos", len(open_tickets))
    k3.metric("Latencia promedio (ms)", avg_latency)

    st.divider()

    # --- 1. Última propuesta del agente ---
    st.subheader("Última propuesta del agente")
    final_steps = [a for a in audits if "final_response" in a.get("step_name")]

    if final_steps:
        latest = final_steps[0]
        out = latest.get("output_payload") or {}
        c1, c2, c3 = st.columns(3)
        c1.info(f"**Trace ID:** `{latest['trace_id']}`")
        c2.info(f"**Ticket:** `{out.get('ticket_id') or 'Sin ticket'}`")
        c3.info(f"**Acción recomendada:** `{out.get('remediation_proposal', 'NONE')}`")

        c4, c5 = st.columns(2)
        with c4:
            st.write("**Diagnóstico**")
            st.write(out.get("root_cause", "Sin texto de respuesta"))
        with c5:
            st.write("**Respuesta del agente:**")
            st.write(out.get("final_response", "Sin texto de respuesta."))
    else:
        st.warning("Aún no hay registros `final_response` en `agent_audit`.")

    st.divider()

    # --- 2. Tickets ITSM ---
    st.subheader("Tickets ITSM")
    if tickets:
        st.dataframe(pd.DataFrame(tickets), use_container_width=True, hide_index=True)
    else:
        st.info("No hay tickets registrados todavía.")

    st.divider()

    # --- 3. Trazabilidad de agent_audit ---
    st.subheader("Auditoría ReAct (`agent_audit`)")
    if audits:
        trace_ids = list(dict.fromkeys(a["trace_id"] for a in audits))
        selected_trace = st.selectbox("Filtrar por Trace ID", trace_ids, key="selected_trace")
        steps = sorted(
            [a for a in audits if a["trace_id"] == selected_trace],
            key=lambda x: x["id"],
        )

        for s in steps:
            icon = "✅" if s.get("success") else "❌"
            label = (
                f"{icon} {s['step_name']} | Tool: {s.get('tool_name') or 'LLM'} "
                f"| {s.get('latency_ms') or 0} ms"
            )
            with st.expander(label, expanded=(s["step_name"] == "final_response")):
                col_in, col_out = st.columns(2)
                with col_in:
                    st.caption("Input Payload")
                    st.json(s.get("input_payload") or {})
                with col_out:
                    st.caption("Output Payload")
                    st.json(s.get("output_payload") or {})
    else:
        st.info("La tabla `agent_audit` todavía no tiene registros.")


live_monitor()