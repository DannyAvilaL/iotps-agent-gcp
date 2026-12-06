from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from app.agent_react import run_react_agent

app = FastAPI(title="ITOps ReAct Agent Orchestrator", version="1.0.0")

class AnalyzeRequest(BaseModel):
    server_id: str = "srv-prod-01"
    prompt: str = "Alerta de carga alta detectada desde estación física. Diagnostica y actúa."

@app.get("/health")
def health():
    return {"status": "ok"}

@app.post("/api/agent/analyze")
def analyze(req: AnalyzeRequest):
    try:
        return run_react_agent(req.server_id, req.prompt)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))