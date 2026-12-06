from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_health_endpoint():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}

@patch("app.main.run_react_agent")
def test_analyze_contract(mock_agent):
    mock_agent.return_value = {
        "trace_id": "abc12345",
        "server_id": "srv-prod-01",
        "final_response": "Ticket creado por OutOfMemoryError.",
        "ticket_id": "INC-999999",
        "recommended_action": "AUTO_RESTART_PENDING_HITL",
        "steps_used": 3,
        "total_latency_ms": 1420,
        "trace": [],
    }
    r = client.post("/api/agent/analyze", json={"server_id": "srv-prod-01", "prompt": "Test"})
    assert r.status_code == 200
    body = r.json()
    assert body["ticket_id"] == "INC-999999"
    assert body["steps_used"] <= 5