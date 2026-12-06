import os
import uuid
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor, Json
from fastapi import FastAPI, Header, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import Any, Optional
import time
from contextlib import closing
from fastapi.responses import JSONResponse

app = FastAPI(title="RPi4 ITOps Data Proxy", version="1.0.0")

API_KEY = os.getenv("RPI_API_KEY", "")
DB_DSN = os.getenv("DATABASE_URL","")

def verify_key(x_api_key: str = Header(...)):
    if x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API Key")

def get_conn():
    return psycopg2.connect(DB_DSN, cursor_factory=RealDictCursor)

# --- Schemas ---
class LogIn(BaseModel):
    server_id: str = "srv-prod-01"
    level: str = Field(..., pattern="^(INFO|WARN|ERROR|CRITICAL)$")
    service: str
    message: str
    disk_usage: float = Field(..., ge=0, le=100)

class TicketIn(BaseModel):
    idempotency_key: str
    server_id: str
    severity: str = Field(..., pattern="^(P1|P2|P3|P4)$")
    diagnosis: str
    recommended_action: Optional[str] = "INVESTIGATE"

class AuditIn(BaseModel):
    trace_id: str
    step_name: str
    tool_name: Optional[str] = None
    input_payload: Optional[dict[str, Any]] = None
    output_payload: Optional[dict[str, Any]] = None
    latency_ms: Optional[int] = None
    success: bool = True

class TicketCloseIn(BaseModel):
    status: str = Field("CLOSED", pattern="^(CLOSED|RESOLVED)$")
    
    
# --- Endpoints ---

@app.post("/api/audit", dependencies=[Depends(verify_key)], status_code=201)
def insert_audit(payload: AuditIn):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO public.agent_audit
                (trace_id, step_name, tool_name, input_payload, output_payload, latency_ms, success)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, created_at;
            """,
            (
                payload.trace_id,
                payload.step_name,
                payload.tool_name,
                Json(payload.input_payload) if payload.input_payload is not None else None,
                Json(payload.output_payload) if payload.output_payload is not None else None,
                payload.latency_ms,
                payload.success,
            ),
        )
        row = cur.fetchone()
    return {"inserted": True, "id": row["id"], "created_at": str(row["created_at"])}

@app.patch("/api/tickets/{ticket_id}/close", dependencies=[Depends(verify_key)])
def close_ticket(ticket_id: str, payload: TicketCloseIn = TicketCloseIn()):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE itsm_tickets
            SET status = %s
            WHERE ticket_id = %s
            RETURNING ticket_id, status;
            """,
            (payload.status, ticket_id),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    return {"closed": True, **row}


@app.get("/health")
def health():
    t0 = time.time()
    try:
        with closing(psycopg2.connect(DB_DSN, connect_timeout=3, cursor_factory=RealDictCursor)) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        latency_ms = int((time.time() - t0) * 1000)
        return {"status": "ok", "database": "up", "latency_ms": latency_ms}
    except Exception as e:
        return JSONResponse(
            status_code=503,
            content={"status": "error", "database": "down", "detail": str(e)},
        )

@app.post("/api/logs", dependencies=[Depends(verify_key)], status_code=201)
def insert_log(payload: LogIn):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO server_logs (server_id, level, service, message, disk_usage)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, created_at;
            """,
            (payload.server_id, payload.level, payload.service, payload.message, payload.disk_usage),
        )
        row = cur.fetchone()
    return {"inserted": True, "id": row["id"], "created_at": str(row["created_at"])}

@app.get("/api/logs/{server_id}", dependencies=[Depends(verify_key)])
def get_logs(server_id: str, limit: int = 10):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, server_id, level, service, message, disk_usage, created_at
            FROM server_logs
            WHERE server_id = %s
            ORDER BY created_at DESC
            LIMIT %s;
            """,
            (server_id, limit),
        )
        rows = cur.fetchall()
    error_count = sum(1 for r in rows if r["level"] in ("ERROR", "CRITICAL"))
    return {"server_id": server_id, "count": len(rows), "error_count": error_count, "logs": rows}

@app.get("/api/health/{server_id}", dependencies=[Depends(verify_key)])
def get_server_health(server_id: str):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT disk_usage, level, created_at
            FROM server_logs
            WHERE server_id = %s
            ORDER BY created_at DESC
            LIMIT 1;
            """,
            (server_id,),
        )
        row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Server not found")
    return {
        "server_id": server_id,
        "disk_usage": float(row["disk_usage"]),
        "status": row["level"],
        "last_seen": str(row["created_at"]),
    }

@app.post("/api/tickets", dependencies=[Depends(verify_key)])
def create_ticket(payload: TicketIn):
    with get_conn() as conn, conn.cursor() as cur:
        # Verificar idempotencia primero
        cur.execute(
            "SELECT ticket_id, status, created_at FROM itsm_tickets WHERE idempotency_key = %s;",
            (payload.idempotency_key,),
        )
        existing = cur.fetchone()
        if existing:
            return {"idempotent_hit": True, **existing}

        ticket_id = f"INC-{uuid.uuid4().hex[:6].upper()}"
        cur.execute(
            """
            INSERT INTO itsm_tickets (ticket_id, idempotency_key, server_id, severity, diagnosis, recommended_action)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING ticket_id, status, created_at;
            """,
            (
                ticket_id,
                payload.idempotency_key,
                payload.server_id,
                payload.severity,
                payload.diagnosis,
                payload.recommended_action,
            ),
        )
        row = cur.fetchone()
    return {"idempotent_hit": False, **row}

@app.get("/api/audit", dependencies=[Depends(verify_key)])
def list_audit(limit: int = 50):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, trace_id, step_name, tool_name, input_payload,
                   output_payload, latency_ms, success, created_at
            FROM public.agent_audit
            ORDER BY created_at DESC, id DESC
            LIMIT %s;
            """,
            (limit,),
        )
        rows = cur.fetchall()
    return {"count": len(rows), "audits": rows}


@app.get("/api/tickets", dependencies=[Depends(verify_key)])
def list_tickets(limit: int = 20):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT ticket_id, server_id, severity, diagnosis,
                   recommended_action, status, created_at
            FROM itsm_tickets
            ORDER BY created_at DESC
            LIMIT %s;
            """,
            (limit,),
        )
        rows = cur.fetchall()
    return {"count": len(rows), "tickets": rows}
