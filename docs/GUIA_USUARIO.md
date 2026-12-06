# Guía de Usuario — ITOps ReAct Agent

Esta guía describe cómo operar el sistema **ITOps ReAct Agent** desde la estación física **Arduino UNO Q**, el **Dashboard de Monitoreo (Streamlit)** y la **API REST**.

---

## 1. Operación desde la Estación Física (Arduino UNO Q)

La estación física permite simular condiciones de carga en disco, disparar diagnósticos del agente y aprobar acciones mediante **Human-in-the-Loop (HITL)**.

### Componentes de la Estación
* **Pantalla Circular #1 (GC9A01A - Disco):** Muestra el porcentaje disponible de disco (`DISK Avail %`) con código de color:
  * **Verde (> 45%):** Estado normal (`INFO`).
  * **Amarillo (11% – 45%):** Advertencia (`WARN` / `ERROR`).
  * **Rojo ($\le$ 10%):** Crítico (`CRITICAL`).
* **Pantalla Circular #2 (GC9A01A - Estado del Agente):**
  * `OK` (Verde): Sistema estable o ticket cerrado.
  * `THINKING` (Amarillo): El agente ReAct está consultando tools y razonando.
  * `HITL` (Cian): Se creó un ticket y se espera confirmación del operador.
  * `ERROR` / `ALERT` (Rojo): Error de comunicación o alerta crítica.
* **Pantalla LCD 16x2:** Muestra el ID del ticket (`TKT:INC-XXXXXX`), la acción recomendada o mensajes de estado.
* **Potenciómetro (`A0`):** Ajusta el porcentaje de disco simulado (0% a 100%).
* **Botón 1 (`D2` - Alerta):** Envía el evento a PostgreSQL y dispara el análisis del agente ReAct.
* **Botón 2 (`D3` - HITL):** Aprueba la acción recomendada y cierra el ticket activo.

### Flujo de Uso Paso a Paso
1. Gira el **potenciómetro** para simular un escenario (por ejemplo, baja a `8%` para simular estado `CRITICAL`).
2. Presiona el **Botón 1 (Alerta)**:
   * La pantalla de estado cambia a `THINKING` y el LCD muestra `Calling agent...`.
   * El agente consulta salud, logs y, si corresponde, ejecuta el workflow de remediación en GCP.
3. Revisa el resultado en pantalla:
   * **Si el sistema está estable:** La pantalla vuelve a `OK` y muestra `Sistema estable`.
   * **Si se generó un ticket:** La pantalla cambia a `HITL`, mostrando el número de ticket (`TKT:INC-...`) y la acción sugerida (`AUTO_RESTART_PENDING_HITL` o `ESCALATE_TO_L2`).
4. Para confirmar y cerrar el incidente, presiona el **Botón 2 (HITL)**:
   * El sistema actualiza el ticket a estado `CLOSED` en PostgreSQL y la pantalla muestra `CLOSED OK`.

---

## 2. Uso del Dashboard Web (Streamlit)

Accede desde tu navegador a: `http://localhost:8501`

### Secciones del Dashboard
1. **Indicador de Salud (Barra Superior):**
   * Muestra el estado de conexión con PostgreSQL en la Raspberry Pi (`🟢 PostgreSQL UP`) y la latencia en milisegundos.
   * Se actualiza automáticamente cada **30 segundos**, o de forma manual con el botón **Actualizar ahora**.
2. **KPIs Principales:**
   * **Trazas registradas:** Total de ejecuciones únicas (`trace_id`) del agente.
   * **Tickets abiertos:** Incidentes pendientes de cierre o confirmación HITL.
   * **Latencia promedio (ms):** Tiempo medio de respuesta de las operaciones registradas.
3. **Última Propuesta del Agente:**
   * Muestra el `Trace ID`, el `Ticket` generado, la `Acción recomendada` y el diagnóstico técnico redactado por el LLM.
4. **Tabla de Tickets ITSM:**
   * Listado en tiempo real de los tickets (`ticket_id`, `server_id`, `severity`, `diagnosis`, `recommended_action`, `status`, `created_at`).
5. **Auditoría ReAct (`agent_audit`):**
   * Selecciona cualquier `Trace ID` en el menú desplegable para inspeccionar cada paso (`step_1`, `step_2`, `final_response`), la herramienta invocada, su latencia y los payloads JSON exactos de entrada y salida.

---

## 3. Uso Directo vía API REST (Opcional)

Puedes invocar al agente directamente desde `curl` o Postman:

```bash
curl -X POST http://localhost:8080/api/agent/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "server_id": "srv-prod-01",
    "prompt": "Se reporta degradación en disco. Revisa salud, logs recientes y remedia si es crítico."
  }'
```

### Respuesta Esperada
Recibirás un objeto JSON con `trace_id`, `final_response`, `ticket_id` (o `null` si no hubo incidente crítico), `recommended_action`, `steps_used` y el detalle de `trace`.