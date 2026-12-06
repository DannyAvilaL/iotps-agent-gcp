# Guía de Administrador — ITOps ReAct Agent

Esta guía cubre la instalación, configuración segura de secretos, despliegue en **Raspberry Pi 4**, **Docker (WSL2/Linux)** y **Google Cloud Platform (GCP)**, así como la operación del pipeline **CI/CD** y resolución de problemas.

---

## 1. Prerrequisitos de Infraestructura

* **Host Principal (WSL2 / Linux):** Docker, Docker Compose y **Ollama** instalado localmente con el modelo descargado:
  ```bash
  ollama pull qwen2.5:3b
  ```
* **Raspberry Pi 4:** Python 3.11+, PostgreSQL 14+ y conectividad accesible desde la red local y/o túnel seguro (ej. ngrok o Cloudflare Tunnel) para las Cloud Functions de GCP.
* **Google Cloud Platform (GCP):** Proyecto activo con las APIs habilitadas:
  * Cloud Functions API (`cloudfunctions.googleapis.com`)
  * Cloud Workflows API (`workflows.googleapis.com`, `workflowexecutions.googleapis.com`)
  * Cloud Build API (`cloudbuild.googleapis.com`)
* **Service Account de GCP:** Cuenta de servicio con rol `Workflows Invoker` (`roles/workflows.invoker`), descargada en `./secrets/gcp-sa.json` (nunca versionada en Git).

---

## 2. Gestión de Variables de Entorno y Secrets

1. Copia la plantilla `.env.example` a `.env` en la raíz del repositorio:
   ```bash
   cp .env.example .env
   ```
2. Completa los valores reales en `.env`:
   ```env
   PROJECT_ID=tu-gcp-project-id
   REGION=us-central1
   OLLAMA_URL=http://host.docker.internal:11434/api/chat
   OLLAMA_MODEL=qwen2.5:3b
   RPI_PROXY_URL=http://<IP_O_DOMINIO_RPI>:8000
   RPI_API_KEY=<API_KEY_SEGURA_GENERADA>
   DATABASE_URL=dbname=itops_agent user=pi password=<PASSWORD_SEGURA> host=localhost port=5432
   ALERT_WEBHOOK_URL=
   ```
3. **Política de Seguridad:**
   * Verifica que `.env` y `secrets/` estén listados en `.gitignore`.
   * Rota `RPI_API_KEY` periódicamente actualizándola en `.env`, en los secretos de GitHub Actions y en las variables de entorno de las Cloud Functions.

---

## 3. Despliegue de la Capa de Datos (Raspberry Pi 4)

1. Crea la base de datos y aplica el esquema SQL:
   ```bash
   createdb itops_agent
   psql -d itops_agent -f rpi_proxy/schema.sql
   ```
2. Instala dependencias y levanta el proxy FastAPI con las variables de entorno cargadas:
   ```bash
   cd rpi_proxy
   pip install -r requirements.txt
   export RPI_API_KEY="<TU_API_KEY>"
   export DATABASE_URL="dbname=itops_agent user=pi password=<TU_PASSWORD> host=localhost port=5432"
   uvicorn app:app --host 0.0.0.0 --port 8000
   ```
3. Verifica la salud del servicio:
   ```bash
   curl http://localhost:8000/health
   ```

---

## 4. Despliegue Serverless en GCP

### Despliegue de las 5 Cloud Functions (Gen 2)
```bash
export GCP_REGION="us-central1"
export RPI_PROXY_PUBLIC_URL="https://<tu-tunel-o-dominio-rpi>"

for fn in get_server_logs get_server_health check_maintenance_window create_itsm_ticket send_oncall_alert; do
  gcloud functions deploy $fn \
    --gen2 \
    --runtime=python312 \
    --region=$GCP_REGION \
    --source=./gcp/functions \
    --entry-point=$fn \
    --trigger-http \
    --allow-unauthenticated \
    --set-env-vars RPI_PROXY_URL=$RPI_PROXY_PUBLIC_URL,RPI_API_KEY=$RPI_API_KEY
done
```

### Despliegue del Cloud Workflow
```bash
gcloud workflows deploy itsm-remediation-workflow \
  --location=$GCP_REGION \
  --source=./gcp/workflows/remediation.yaml
```

---

## 5. Despliegue de Servicios Contenerizados (Docker Compose)

Desde la raíz del repositorio:

```bash
docker compose --env-file .env up -d --build
```

Servicios levantados:
* `itops-orchestrator` en el puerto `8080` (`/health`, `/api/agent/analyze`).
* `itops-dashboard` en el puerto `8501`.

Para ejecutar las pruebas unitarias localmente:
```bash
cd orchestrator
pytest -v
```

---

## 6. Configuración de CI/CD (GitHub Actions)

El workflow `.github/workflows/ci-cd.yaml` automatiza pruebas, escaneo de seguridad con **Trivy** y despliegue en GCP. Configura los siguientes **Secrets** y **Variables** en *Settings $\rightarrow$ Secrets and variables $\rightarrow$ Actions* de tu repositorio:

* **Secrets:**
  * `GCP_SA_KEY`: Contenido JSON de la Service Account con permisos de despliegue en Cloud Functions y Workflows.
  * `RPI_PROXY_URL`: URL pública/accesible del proxy en la Raspberry Pi.
  * `RPI_API_KEY`: Clave de autenticación del proxy.
* **Variables:**
  * `GCP_REGION`: Región de despliegue (ej. `us-central1`).

---

## 7. Observabilidad y Troubleshooting

| Síntoma | Causa Probable | Solución |
| :--- | :--- | :--- |
| `422 Unprocessable Entity` al enviar logs desde UNO Q | Desajuste de campo (`cpu_load` vs `disk_usage`) | Confirmar que `hardware/python/main.py` envía `"disk_usage"` conforme a `LogIn` en `rpi_proxy/app.py`. |
| El agente devuelve `Límite de pasos ReAct alcanzado` en el paso 1 | Error de indentación en el bucle `for` de `agent_react.py` | Verificar que el `return` del guardrail esté fuera del bucle `for step in range(...)`. |
| `502 Upstream proxy error` en Cloud Functions | El proxy RPi está caído o el túnel expiró | Revisar `curl <RPI_PROXY_URL>/health` y logs en **GCP Cloud Logging** filtrando por `tool_name`. |
| Timeout llamando a Ollama desde Docker | `host.docker.internal` bloqueado o Ollama escuchando solo en `127.0.0.1` | Configurar `OLLAMA_HOST=0.0.0.0` en el host y verificar `extra_hosts` en `docker-compose.yaml`. |
| Dashboard no muestra la última propuesta | No se registró el paso `final_response` en `agent_audit` | Confirmar que `_send_audit(..., step_name="final_response")` se ejecuta cuando `not tool_calls`. |