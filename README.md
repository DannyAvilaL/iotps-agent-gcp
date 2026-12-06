# ITOps ReAct Agent — Arquitectura de Agentes con Serverless y Tools

**Curso:** Diseño de Infraestructura Escalable – BSG Institute  
**Proyecto:** Proyecto 3 – LLM Agentic Architecture with Serverless Tools Integration  
**Modalidad:** LLM Agents (ReAct) + Serverless (GCP Cloud Functions & Workflows) + Tool-Calling + Edge IoT (Arduino UNO Q / Raspberry Pi 4)

---

## 1. Definición del Caso de Uso

### Escenario
**Agente Autónomo de Soporte de TI (ITOps) con Human-in-the-Loop (HITL)** orientado al monitoreo, diagnóstico de causa raíz y remediación automatizada de incidentes de infraestructura (saturación de disco, degradación de servicios y errores críticos en servidores productivos como `srv-prod-01`).

### Usuarios Objetivo
* **Operadores NOC / L1:** Reciben alertas en tiempo real desde la estación física IoT (Arduino UNO Q) y el dashboard web, y aprueban o cierran tickets críticos mediante HITL.
* **Ingenieros SRE / L2:** Auditan la trazabilidad completa de decisiones del agente, administran las funciones serverless en GCP y revisan escalamientos fuera de ventana de mantenimiento.

### Flujo de Tareas del Agente
1. Se dispara una alerta (desde el botón físico de la estación UNO Q, el generador de logs o vía API REST).
2. El **Orquestador ReAct** consulta la salud actual del servidor (`get_server_health`) y los logs recientes (`get_server_logs`) a través de **GCP Cloud Functions**.
3. El LLM razona sobre los hallazgos:
   * Si el estado es `INFO` o `WARN` sin errores críticos: responde que el sistema está estable y **no** crea tickets.
   * Si detecta fallas `ERROR` o `CRITICAL` (severidad `P1` o `P2`): invoca el workflow serverless `trigger_remediation_workflow`.
4. **Google Cloud Workflows** evalúa la ventana de mantenimiento, decide la acción recomendada (`AUTO_RESTART_PENDING_HITL`, `ESCALATE_TO_L2` o `SCHEDULE_MAINTENANCE`), crea un ticket ITSM **idempotente** y envía la alerta al canal de guardia.
5. El operador revisa la propuesta en el **Dashboard Streamlit** o en las pantallas físicas del UNO Q y confirma el cierre/ejecución vía **HITL**.

### Límites del Sistema
* **Guardrail de pasos:** Máximo `5` iteraciones ReAct (`MAX_REACT_STEPS=5`) para evitar bucles infinitos.
* **Sin remediación destructiva automática:** Las acciones críticas (`AUTO_RESTART_PENDING_HITL`) requieren confirmación humana (HITL).
* **Alcance de datos:** Opera sobre el repositorio de telemetría e ITSM gestionado por el proxy de datos en Raspberry Pi 4 (`PostgreSQL`).

### Inputs / Outputs
* **Input (`POST /api/agent/analyze`):**
  ```json
  {
    "server_id": "srv-prod-01",
    "prompt": "Alerta de carga detectada desde estación física: Capacidad en disco al 8% (nivel CRITICAL). Diagnostica salud y logs recientes, y ejecuta remediación si corresponde."
  }
  ```
* **Output (`200 OK`):**
  ```json
  {
    "trace_id": "a1b2c3d4",
    "server_id": "srv-prod-01",
    "final_response": "Se detectó nivel CRITICAL por saturación de disco (8% disponible) y errores de I/O. Se creó el ticket INC-9F2A1B.",
    "ticket_id": "INC-9F2A1B",
    "recommended_action": "AUTO_RESTART_PENDING_HITL",
    "steps_used": 3,
    "total_latency_ms": 2840,
    "trace": []
  }
  ```

### KPIs del Sistema
| KPI | Definición | Meta |
| :--- | :--- | :--- |
| **Task Success Rate** | % de incidentes diagnosticados y resueltos/escalados correctamente | $\ge 92\%$ |
| **Tool-Call Success Rate** | % de invocaciones a Cloud Functions y Workflows con respuesta `200 OK` | $\ge 98\%$ |
| **Latencia de resolución** | Tiempo total extremo a extremo (`total_latency_ms`) | $< 8{,}000\text{ ms}$ |
| **Pasos promedio por tarea** | Promedio de iteraciones ReAct por `trace_id` | $\le 3.5\text{ pasos}$ |
| **Errores manejados correctamente** | % de fallos de red/upstream capturados sin caídas del orquestador | $100\%$ |

---

## 2. Selección del Modelo e Infraestructura

### Modelo Seleccionado
* **LLM Principal:** `qwen2.5:3b` (con soporte configurable para `qwen2.5:7b`) ejecutado de forma **self-hosted en Ollama** (`temperature=0.1`).

### Justificación Técnica
* **Capacidad de razonamiento y tool-calling nativo:** La familia Qwen 2.5 ofrece soporte nativo de *function calling* estructurado en JSON con alta adherencia a esquemas (`tools_schema.json`), incluso en tamaños compactos de 3B–7B parámetros.
* **Velocidad y costo:** Al ejecutarse localmente en Ollama, el costo por token es **$0.00 USD** y la latencia por paso en hardware local se mantiene entre 400 ms y 1,500 ms.
* **Privacidad:** Los logs internos de servidores y diagnósticos operativos no se envían a APIs de terceros para inferencia.
* **Riesgos y restricciones:** Modelos de 3B pueden perder contexto en prompts muy extensos o alucinar argumentos de tools si el esquema no es estricto. Se mitiga limitando el historial, fijando `temperature=0.1`, validando contratos JSON en las Cloud Functions y aplicando `MAX_REACT_STEPS=5`.

---

## 3. Patrón de Diseño LLM (Agentic)

* **Patrón Principal:** **ReAct (Reason + Act) + Tool-Calling**
* **Patrones Complementarios:**
  * **Guardrail Pattern:** Límite duro de iteraciones (`MAX_REACT_STEPS=5`) y validación estricta de severidades (`P1`–`P4`) y niveles (`INFO`–`CRITICAL`).
  * **Human-in-the-Loop (HITL):** Confirmación física/manual antes de cerrar o ejecutar remediaciones críticas.

### Diagrama de Flujo ReAct

```mermaid
flowchart TD
    A[Inicio: Prompt + server_id] --> B[LLM Ollama qwen2.5]
    B --> C{¿Solicita Tool Call?}
    C -- Sí --> D[Ejecutar Tool Serverless en GCP]
    D --> E[Registrar paso en agent_audit]
    E --> F[Agregar Observation a messages]
    F --> G{¿step < MAX_STEPS?}
    G -- Sí --> B
    G -- No --> H[Guardrail: Abortar bucle y retornar estado]
    C -- No --> I[Registrar final_response en agent_audit]
    I --> J[Retornar Diagnóstico + ticket_id + action]
```

### Trade-offs del Patrón ReAct
* **Ventajas:** Alta transparencia (cada pensamiento y llamada queda auditada en `agent_audit`), adaptabilidad dinámica según lo que devuelven los logs y facilidad de depuración.
* **Desventajas:** Mayor latencia acumulada al requerir múltiples rondas contra el LLM (3 a 4 llamadas por incidente) frente a un flujo determinista fijo.

---

## 4. Arquitectura Lógica de la Solución

Flujo principal: **Usuario / Estación IoT $\rightarrow$ Orquestador ReAct $\rightarrow$ LLM (Ollama) $\rightarrow$ GCP Cloud Functions $\rightarrow$ GCP Workflows $\rightarrow$ RPi4 Data Proxy (PostgreSQL) $\rightarrow$ LLM $\rightarrow$ Usuario / Dashboard**.

```mermaid
flowchart LR
    subgraph Edge["Capa Edge / Usuario"]
        UNO[Arduino UNO Q<br/>Pantallas + Botones HITL]
        UI[Dashboard Streamlit<br/>:8501]
        GEN[Log Generator<br/>Docker]
    end

    subgraph Core["Capa Orquestación (Docker / WSL2)"]
        ORCH[Orchestrator FastAPI<br/>ReAct Agent :8080]
        LLM[Ollama Local<br/>qwen2.5:3b :11434]
    end

    subgraph GCP["Capa Serverless (Google Cloud Platform)"]
        WF[Cloud Workflows<br/>itsm-remediation-workflow]
        CF1[CF: get_server_logs]
        CF2[CF: get_server_health]
        CF3[CF: check_maintenance_window]
        CF4[CF: create_itsm_ticket]
        CF5[CF: send_oncall_alert]
        LOG[Cloud Logging]
    end

    subgraph Data["Capa Datos (Raspberry Pi 4)"]
        PROXY[RPi Data Proxy<br/>FastAPI :8000]
        DB[(PostgreSQL<br/>logs, tickets, audit)]
    end

    UNO -->|POST /api/agent/analyze| ORCH
    UNO -->|POST /api/logs & PATCH close| PROXY
    GEN -->|POST /api/logs| PROXY
    UI -->|GET /api/audit & /api/tickets| PROXY

    ORCH <-->|Tool Calling| LLM
    ORCH -->|HTTP POST| CF1
    ORCH -->|HTTP POST| CF2
    ORCH -->|Execute + Poll| WF
    ORCH -->|POST /api/audit| PROXY

    WF --> CF3
    WF --> CF4
    WF --> CF5

    CF1 & CF2 & CF4 -->|X-API-Key| PROXY
    CF1 & CF2 & CF3 & CF4 & CF5 --> LOG
    PROXY --> DB
```
### Mapa de Pines y Periféricos (Arduino UNO Q)

| Componente | Pines / Dirección | Interfaz | Función en la Estación ITOps |
| :--- | :--- | :--- | :--- |
| **Pantalla TFT GC9A01A #1** | `CS: D10`, `DC: D9`, `RST: D8` | SPI (4 MHz) | Muestra el medidor de espacio disponible (`DISK Avail %`) con código de color: Rojo ($\le 10\%$), Amarillo ($\le 45\%$) y Verde ($> 45\%$). |
| **Pantalla TFT GC9A01A #2** | `CS: D7`, `DC: D6`, `RST: D5` | SPI (4 MHz) | Indica el estado actual del agente ReAct: `OK` (Verde), `THINKING` (Amarillo), `HITL` (Cian) y `ALERT`/`ERROR` (Rojo). |
| **Pantalla LCD 16x2** | Dirección `0x27` (alt. `0x3F`) | I2C (`SDA`/`SCL`) | Despliega mensajes de estado en 2 líneas de 16 caracteres (alertas, `ticket_id`, acción recomendada y confirmaciones). |
| **Botón de Alerta (`BTN_ALERT`)** | `D2` (`INPUT_PULLUP`) | Digital (Debounce 350 ms) | Envía el valor actual del potenciómetro al puente Python mediante `Bridge.call("trigger_alert", disk)` para iniciar el diagnóstico. |
| **Botón HITL (`BTN_HITL`)** | `D3` (`INPUT_PULLUP`) | Digital (Debounce 350 ms) | Aprueba y cierra el ticket activo (Human-in-the-Loop) mediante `Bridge.call("approve_action", 1)`. |
| **Potenciómetro (`POT_PIN`)** | `A0` | Analógica (`0–1023` $\rightarrow$ `0–100%`) | Simula el porcentaje de disco disponible en el servidor; refresca el medidor cuando el cambio es $\ge 2\%$. |

**Nota de cableado:** Ambos pines `CS` (`D10` y `D7`) se inicializan en `HIGH` antes de arrancar el bus SPI para evitar colisiones entre las dos pantallas GC9A01A[cite: 3].


---

## 5. Catálogo de Tools Serverless y Contratos JSON

Todas las funciones están desplegadas en **GCP Cloud Functions (Gen 2, Python 3.12)** con logging estructurado en JSON y manejo de errores (`400 Bad Request`, `502 Bad Gateway`).

| Tool / Función | Endpoint / Uso | Idempotente | Input JSON | Output JSON (200 OK) |
| :--- | :--- | :---: | :--- | :--- |
| `get_server_logs` | Consulta últimos $N$ logs del servidor | Sí | `{"server_id": "srv-prod-01", "limit": 5}` | `{"server_id", "count", "error_count", "logs": [...]}` |
| `get_server_health` | Consulta uso de disco y último estado | Sí | `{"server_id": "srv-prod-01"}` | `{"server_id", "disk_usage", "status", "last_seen"}` |
| `check_maintenance_window` | Evalúa ventana permitida (22:00–06:00 UTC) | Sí | `{"server_id": "srv-prod-01", "force_open": false}` | `{"server_id", "allowed": true, "window", "checked_at_utc"}` |
| `create_itsm_ticket` | Crea ticket ITSM deduplicado por `idempotency_key` | **Sí** | `{"idempotency_key", "server_id", "severity", "diagnosis", "recommended_action"}` | `{"idempotent_hit": false, "ticket_id": "INC-XXXXXX", "status": "OPEN"}` |
| `send_oncall_alert` | Envía alerta a Webhook (Slack/Discord) o modo mock | Sí | `{"ticket_id", "message", "channel"}` | `{"delivered": true, "mode", "channel", "ticket_id", "latency_ms"}` |

### Códigos de Error Estandarizados
* `400`: Campos requeridos faltantes en el payload JSON.
* `401`: `X-API-Key` inválida en la comunicación con `rpi_proxy`.
* `404`: Servidor o ticket no encontrado en PostgreSQL.
* `502`: Error de conectividad o timeout hacia el proxy upstream o webhook externo.

---

## 6. Orquestación de Workflows Serverless (GCP Workflows)

El workflow `itsm-remediation-workflow` (`gcp/workflows/remediation.yaml`) orquesta la remediación multi-paso con **reintentos exponenciales** (`max_retries: 3`, `initial_delay: 1s`, `max_delay: 10s`, `multiplier: 2`) y tolerancia a fallos en la notificación.

```mermaid
flowchart TD
    S1[init: Cargar parámetros e idempotency_key] --> S2[validate_window<br/>POST check_maintenance_window<br/>Retry x3 backoff]
    S2 --> S3{decide_action}
    S3 -->|P1 & allowed=true| A1[AUTO_RESTART_PENDING_HITL]
    S3 -->|P1 & allowed=false| A2[ESCALATE_TO_L2]
    S3 -->|Otros casos| A3[SCHEDULE_MAINTENANCE]
    A1 & A2 & A3 --> S4[create_ticket<br/>POST create_itsm_ticket<br/>Retry x3 backoff]
    S4 --> S5[notify_oncall<br/>POST send_oncall_alert]
    S5 -->|Éxito| S6[finish: Retornar resumen]
    S5 -->|Error capturado| S5E[sys.log WARNING<br/>delivered=false]
    S5E --> S6
```

---

## 7. Contenerización, Seguridad y CI/CD

* **Docker Multi-stage y Non-root:** Los servicios `orchestrator`, `frontend` y `log_generator` utilizan imágenes `python:3.12-slim` / `3.11-slim`, construcción multi-stage y usuario sin privilegios (`appuser`, UID 1000).
* **Gestión de Secrets:** Todas las credenciales (`RPI_API_KEY`, `DATABASE_URL`, `GCP_SA_KEY`) se inyectan mediante variables de entorno externas (`.env` excluido de Git) y volúmenes de solo lectura (`/run/secrets/gcp-sa.json:ro`).
* **Pipeline CI/CD (`.github/workflows/ci-cd.yaml`):**
  1. Ejecución automática de pruebas unitarias (`pytest`).
  2. Construcción de imágenes Docker.
  3. Escaneo de vulnerabilidades con **Trivy** (`CRITICAL,HIGH`).
  4. Despliegue automático de las 5 Cloud Functions y el Cloud Workflow en `main`.

---

## 8. Optimización de Costos y Performance (FinOps)

### Comparativa de Costos por 1,000 Tokens y por 1,000 Incidentes
Suponiendo un promedio de **1,800 tokens de entrada y 400 tokens de salida** por incidente (3 pasos ReAct):

| Modelo | Costo Input / 1k tokens | Costo Output / 1k tokens | Costo por 1,000 incidentes | Latencia promedio |
| :--- | :---: | :---: | :---: | :---: |
| **Qwen 2.5 3B (Ollama Local)** | **$0.0000** | **$0.0000** | **$0.00 USD** | ~2.5 s |
| Gemini 2.0 Flash (Vertex AI) | $0.0001 | $0.0004 | $0.34 USD | ~1.8 s |
| GPT-4o mini (Azure OpenAI) | $0.00015 | $0.0006 | $0.51 USD | ~2.1 s |
| GPT-4o (Azure OpenAI) | $0.0025 | $0.0100 | $8.50 USD | ~3.5 s |

### Costo Serverless en GCP (Capa Gratuita vs Producción)
* **Cloud Functions:** 2 millones de invocaciones gratuitas/mes. Cada incidente consume entre 2 y 5 invocaciones ($\approx \$0.0000004$ USD/invocación fuera del free tier).
* **Cloud Workflows:** 5,000 pasos internos gratuitos/mes ($0.01 USD por cada 1,000 pasos adicionales).

### Estrategias FinOps Aplicadas
1. **Small-First:** Uso de `qwen2.5:3b` para triage rutinario, reservando modelos mayores (`7b` o cloud) solo para escalamientos complejos.
2. **Reducción de profundidad ReAct:** `MAX_REACT_STEPS=5` y `limit=5` en consulta de logs para mantener el contexto compacto.
3. **Idempotencia:** Evita creación duplicada de tickets y re-ejecuciones innecesarias de alertas mediante `idempotency_key = evt-{trace_id}`.
4. **Caché sugerida (roadmap):** Caché TTL de 30 s en `get_server_health` para ráfagas de alertas simultáneas.

---

## 9. Observabilidad, Logs y Auditoría

* **Cloud Logging (GCP):** Cada Cloud Function emite logs estructurados en JSON con `severity`, `tool_name`, `status`, `latency_ms` y metadatos del incidente.
* **Auditoría End-to-End (`agent_audit` en PostgreSQL):** Registra cada paso (`step_1`, `step_2`, ..., `final_response`) con `trace_id`, `tool_name`, `input_payload`, `output_payload`, `latency_ms` y `success`.
* **Dashboard en Tiempo Real (Streamlit):** Visualiza salud de PostgreSQL, trazas registradas, tickets abiertos, latencia promedio y desglose paso a paso por `trace_id`.

---

## 10. Pruebas, Resultados y Riesgos

### Pruebas Automatizadas
Ubicadas en `orchestrator/tests/test_agent.py`:
* `test_health_endpoint`: Verifica disponibilidad del servicio (`/health` $\rightarrow$ `200 OK`).
* `test_analyze_contract`: Valida contrato JSON de `/api/agent/analyze`, generación de `ticket_id` y cumplimiento del guardrail (`steps_used <= 5`).

### Riesgos y Mitigaciones
| Riesgo | Impacto | Mitigación Implementada |
| :--- | :--- | :--- |
| Bucle infinito del agente ReAct | Alto | Límite estricto `MAX_REACT_STEPS=5` |
| Tickets duplicados por reintentos de red | Medio | Constraint `UNIQUE(idempotency_key)` en PostgreSQL |
| Caída del servicio de alertas (Webhook) | Bajo | Bloque `except` en Cloud Workflows que registra `WARNING` sin abortar el ticket |
| Exposición de credenciales | Crítico | Variables `.env` externas, `.gitignore` y escaneo Trivy en CI/CD |

---

## Documentación Adicional
* [Guía de Usuario (`docs/GUIA_USUARIO.md`)](docs/GUIA_USUARIO.md)
* [Guía de Administrador (`docs/GUIA_ADMINISTRADOR.md`)](docs/GUIA_ADMINISTRADOR.md)