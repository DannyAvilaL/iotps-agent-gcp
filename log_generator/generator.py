import os
import time
import random
import requests

PROXY_URL = os.getenv("PROXY_URL", "http://192.168.68.109:8000/api/logs")
API_KEY = os.getenv("RPI_API_KEY", "")
SERVER_ID = os.getenv("SERVER_ID", "srv-prod-01")
INTERVAL = float(os.getenv("INTERVAL_SEC", "3"))
SIMULATED_CPU = float(os.getenv("SIMULATED_CPU", "45"))

TEMPLATES = {
    "INFO": [
        ("api-gateway", "GET /api/v1/health 200 OK (18ms)"),
        ("auth-svc", "Token refreshed successfully for session pool"),
        ("db-pool", "Active connections 14/100 - latency nominal"),
    ],
    "WARN": [
        ("db-pool", "Connection pool utilization at 85%"),
        ("api-gateway", "High response latency detected: 2450ms"),
        ("jvm-worker", "GC pause exceeded 800ms threshold"),
    ],
    "ERROR": [
        ("jvm-worker", "OutOfMemoryError: Java heap space exhausted"),
        ("api-gateway", "503 Service Unavailable - upstream worker reset"),
        ("db-pool", "Timeout waiting for idle connection from pool"),
    ],
    "CRITICAL": [
        ("kernel", "CPU throttling detected - thermal/load limit reached"),
        ("storage", "Disk I/O timeout on /dev/nvme0n1p1 - read-only fallback"),
        ("cluster-mgr", "Node heartbeat missed 3 consecutive intervals"),
    ],
}

def pick_level(disk: float) -> str:
    if disk >= 45:
        return "INFO"
    if disk >= 30:
        return "WARN"
    if disk >= 20:
        return "ERROR"
    return "CRITICAL"

def main():
    headers = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
    print(f"[log-generator] Enviando logs a {PROXY_URL} cada {INTERVAL}s...")
    while True:
        disk = min(SIMULATED_CPU + random.uniform(-4.0, 4.0), random.randint(0, 80))
        level = pick_level(disk)
        service, message = random.choice(TEMPLATES[level])
        payload = {
            "server_id": SERVER_ID,
            "level": level,
            "service": service,
            "message": message,
            "disk_usage": round(disk, 2),
        }
        try:
            r = requests.post(PROXY_URL, json=payload, headers=headers, timeout=5)
            print(f"[{r.status_code}] {level} | DISK={payload['disk_usage']}% | {service}: {message}")
        except Exception as e:
            print(f"[ERROR] No se pudo conectar al proxy: {e}")
        time.sleep(INTERVAL)

if __name__ == "__main__":
    main()