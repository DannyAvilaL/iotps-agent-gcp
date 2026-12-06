CREATE TABLE IF NOT EXISTS server_logs (
    id SERIAL PRIMARY KEY,
    server_id VARCHAR(50) NOT NULL,
    level VARCHAR(16) NOT NULL CHECK (level IN ('INFO', 'WARN', 'ERROR', 'CRITICAL')),
    service VARCHAR(64) NOT NULL,
    message TEXT NOT NULL,
    disk_usage NUMERIC(5,2),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_server_logs_srv_time
    ON server_logs (server_id, created_at DESC);

CREATE TABLE IF NOT EXISTS itsm_tickets (
    id SERIAL PRIMARY KEY,
    ticket_id VARCHAR(32) UNIQUE NOT NULL,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    server_id VARCHAR(50) NOT NULL,
    severity VARCHAR(8) NOT NULL CHECK (severity IN ('P1', 'P2', 'P3', 'P4')),
    diagnosis TEXT NOT NULL,
    recommended_action VARCHAR(64),
    status VARCHAR(32) DEFAULT 'OPEN',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS agent_audit (
    id SERIAL PRIMARY KEY,
    trace_id VARCHAR(64) NOT NULL,
    step_name VARCHAR(64) NOT NULL,
    tool_name VARCHAR(64),
    input_payload JSONB,
    output_payload JSONB,
    latency_ms INTEGER,
    success BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
