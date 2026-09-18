# Plan Maestro de Desarrollo — AtlasAI v2
### *The Autonomous Geospatial Intelligence & Orchestration Gateway*
> Revisado 2026-09-15 — basado en análisis completo del código fuente actual

---

## 1. Visión y Arquitectura del Sistema

AtlasAI es un **Gateway y Agente Orquestador Geoespacial Autónomo** diseñado para unificar la captura, procesamiento, análisis y modelado de datos geográficos multiescala:

- **Sensores Remotos y Satelitales**: Sentinel-2, Landsat 8/9, MODIS, Planet, CBERS, etc.
- **Fotogrametría y LiDAR**: Nubes de puntos (LAS/LAZ), mallas 3D, modelos digitales de elevación y superficie (DTM/DSM/CHM).
- **Servidores e Infraestructura GIS**: QGIS Server / PyQGIS headless, ArcGIS Pro Server & Bridge, PostGIS, SpatiaLite, GeoServer.
- **Memoria y Grafos de Conocimiento**: Obsidian Vault (episódica + linaje), Graphify (grafo relacional con God Nodes), NotebookLM / Notion AI (síntesis + reportes).

```
                        ┌────────────────────────────────────────────────────┐
                        │                 LLM CLIENTS                        │
                        │    (Claude, Gemini, Antigravity, Cursor, OpenCode) │
                        └─────────────────────┬──────────────────────────────┘
                                              │ MCP Protocol (stdio / SSE)
                                              ▼
                        ┌────────────────────────────────────────────────────┐
                        │               ATLAS AI GATEWAY v2                  │
                        │  Router · CircuitBreaker · PathGuard               │
                        │  Self-Correction Loop · AsyncEventBus              │
                        │  MemoryFirstPolicy · JobOrchestrator               │
                        └────────┬──────────────┬─────────────┬─────────────┘
                                 │              │             │
          ┌──────────────────────┴──┐   ┌───────┴───────┐  ┌─┴────────────────────┐
          ▼                         ▼   ▼               ▼  ▼                      ▼
  ┌───────────────┐   ┌─────────────────────┐  ┌──────────────────┐  ┌────────────────────┐
  │ GEOSPATIAL    │   │ REMOTE SENSING /    │  │ KNOWLEDGE ENGINE │  │ OUTPUT & REPORTING │
  │ CORE          │   │ PHOTOGRAMMETRY      │  │ Obsidian · Graph │  │ PDF · GeoJSON      │
  │ QGIS, ArcGIS, │   │ LiDAR, ODM, SNAP,  │  │ify · NotebookLM  │  │ Maps · Dashboard   │
  │ PostGIS,      │   │ Earth Engine        │  │ Brain BASE/LEARN │  │ SSE · WebSocket    │
  │ SpatiaLite    │   │                     │  │                  │  │ Real-time Workflow │
  └───────────────┘   └─────────────────────┘  └──────────────────┘  └────────────────────┘
```

---

## 2. Reglas de Oro (aplica a todo LLM y Subagente)

1. **Check-First antes de crear**: `graphify query` → `obsidian/AtlasAI/Scripts/` → `list_generated_scripts`. Crear código es el último recurso.
2. **CRS homogéneo**: Toda operación multi-capa requiere validación y reproyección automática antes de ejecutar.
3. **Contrato obligatorio de scripts**: Encabezado `SCRIPT_ID / DESCRIPTION / INPUTS / OUTPUTS / DEPENDENCIES / EPSG_TARGET`.
4. **Memory-First**: Todo aprendizaje (errores, soluciones, patrones, decisiones) se persiste en Atlas Memory inmediatamente. Nunca se descarta sin guardar.
5. **Doble Cerebro**: BASE (`obsidian/AtlasAI/`) versionado; APRENDIZAJE (`~/.atlasai/brain_learning/`) dinámico.
6. **Self-Correction Loop**: Máximo 3 reintentos autónomos → registro en `errores_frecuentes.md` → solicitar ayuda.
7. **Linaje siempre**: Todo producto (mapa, vector, raster, reporte, PDF) documentado en `obsidian/AtlasAI/Logs/`.
8. **PathGuard estricto**: Sin ejecución fuera de rutas autorizadas. Sin comandos destructivos sin confirmación explícita.

---

## 3. Estado Actual del Código (análisis 2026-09-15)

### ✅ Implementado y funcional
| Componente | Archivo | Estado |
|---|---|---|
| Gateway orquestador async | `atlas_ai/main.py` | ✓ Full async, hot-reload, supervisión |
| BackendClient MCP | `atlas_ai/gateway/client.py` | ✓ Async streams, queue dispatch |
| Router de herramientas | `atlas_ai/gateway/router.py` | ✓ Async, rutas tool→server |
| Sandbox de ejecución | `atlas_ai/executor/sandbox.py` | ✓ Async subprocess, timeout, cleanup |
| WebUI FastAPI + SSE | `atlas_ai/views/webui/server.py` | ✓ SSE logs/jobs, folder browser |
| CLI argparse | `atlas_ai/views/cli/main.py` | ✓ Sync, subcomandos |
| Doble Cerebro | `atlas_ai/tools/knowledge.py` | ✓ BASE/LEARNING, mode switch |
| Vault Manager | `atlas_ai/gateway/vault.py` | ✓ Lineage logs, script cards, ingest |

### ❌ Gaps críticos a resolver
| Gap | Impacto | Prioridad |
|---|---|---|
| Sin retry/backoff en `BackendClient` | Proceso queda muerto ante falla transitoria | P1 |
| Sin circuit breaker en `Router` | LLM recibe errores en cascada | P1 |
| Sin exportación PDF | No se pueden entregar reportes autónomos | P1 |
| WebUI polling SSE 0.8s — sin WebSocket | Latencia en workflow en tiempo real | P2 |
| CLI completamente síncrono | No puede mostrar progreso async ni cancelar | P2 |
| Sin límites de recursos en Sandbox | CPU/RAM ilimitados; riesgo de DoS | P2 |
| Vault sin archivado automático | Logs/notas acumulan indefinidamente | P3 |
| Sin métricas de salud de backends | Caja negra; no hay observabilidad | P3 |
| Sin cifrado de vault | Secretos en texto plano si se loguean | P3 |

---

## 4. Plan de Desarrollo por Fases

---

### Fase 1 — Resiliencia del Core Async (Semanas 1-2)
> *Objetivo: el gateway nunca se queda mudo ante fallos transitorios.*

#### 1.1 Exponential Backoff en `BackendClient`
**Archivo:** `atlas_ai/gateway/client.py`

El método `connect()` falla definitivamente en timeout. Agregar un bucle interno con backoff:

```python
# Patrón a implementar en BackendClient.connect()
async def _connect_with_backoff(self, max_attempts: int = 5) -> None:
    delay = 1.0
    for attempt in range(max_attempts):
        try:
            await self._connect_once()
            return
        except Exception as exc:
            if attempt == max_attempts - 1:
                raise
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)   # cap en 30s
```

#### 1.2 Circuit Breaker en `Router`
**Archivo:** `atlas_ai/gateway/router.py`

Después de N errores consecutivos en un backend, marcarlo como OPEN (no intentar más por T segundos):

```python
# Estado: CLOSED → OPEN → HALF_OPEN → CLOSED
class CircuitBreaker:
    def __init__(self, threshold: int = 5, timeout: float = 60.0): ...
    async def call(self, coro): ...   # lanza BackendDownError si OPEN
```

#### 1.3 AsyncEventBus
**Nuevo archivo:** `atlas_ai/core/event_bus.py`

Bus de eventos interno para desacoplar componentes. Permite que WebUI, Vault y el Job Orchestrator reciban notificaciones sin polling:

```python
class EventBus:
    async def publish(self, event: str, payload: dict) -> None: ...
    def subscribe(self, event: str, handler: Callable) -> None: ...

# Eventos: tool_called, job_started, job_done, backend_up, backend_down, script_saved
```

---

### Fase 2 — JobOrchestrator y Workflow en Tiempo Real (Semanas 3-4)
> *Objetivo: cada tarea que ejecuta el agente tiene estado, progreso y linaje visibles.*

#### 2.1 JobOrchestrator
**Nuevo archivo:** `atlas_ai/core/job_orchestrator.py`

Centraliza el ciclo de vida de todos los trabajos (scripts, consultas SQL, pipelines):

```python
@dataclass
class Job:
    id: str                          # UUID
    name: str                        # descripción humana
    status: Literal["pending","running","success","error","cancelled"]
    steps: list[JobStep]             # pasos del workflow
    started_at: datetime
    finished_at: datetime | None
    output_files: list[Path]
    memory_note: str | None          # nota guardada en Obsidian al finalizar
    parent_job_id: str | None        # para sub-trabajos

class JobOrchestrator:
    async def start(self, job: Job) -> AsyncIterator[JobEvent]: ...
    async def cancel(self, job_id: str) -> None: ...
    async def list_jobs(self) -> list[Job]: ...
```

Regla Memory-First: al completar cada Job (éxito o error), el orquestador llama `vault.log_execution()` automáticamente sin que el agente lo pida.

#### 2.2 WebSocket para Workflow Graph
**Archivo:** `atlas_ai/views/webui/server.py`

Agregar endpoint WebSocket junto al SSE existente para el grafo de workflow en tiempo real:

```python
@app.websocket("/ws/workflow")
async def ws_workflow(websocket: WebSocket):
    await websocket.accept()
    async with event_bus.subscribe("job_*") as events:
        async for event in events:
            await websocket.send_json({
                "type": event.name,
                "job_id": event.payload["id"],
                "step": event.payload.get("step"),
                "status": event.payload.get("status"),
                "timestamp": event.payload["ts"]
            })
```

#### 2.3 Vista de Workflow en Tiempo Real (WebUI)
**Archivo:** `atlas_ai/views/webui/views/workflow.py` *(nuevo)*

Panel visual con dos secciones:
- **Grafo de Dependencias** (D3.js / vis.js): nodos = herramientas MCP, aristas = llamadas activas. Colores: verde=OK, rojo=error, amarillo=en ejecución.
- **Timeline de Pasos**: barra de progreso por Job con tiempos de cada paso.

```
┌─────────────────── WORKFLOW EN TIEMPO REAL ───────────────────┐
│  [Gateway] ──→ [QGIS:run_processing] ──→ [Obsidian:log]       │
│       │                                                        │
│       └──→ [PostGIS:query] ──→ [Sandbox:validate]             │
│                                                                │
│  ● Job #a1b2  NDVI Analysis       ██████████░░  83%  2m 14s   │
│  ● Job #c3d4  Buffer PostGIS      ████████████  100% 0m 48s ✓ │
└────────────────────────────────────────────────────────────────┘
```

---

### Fase 3 — Exportación PDF y Reportes Autónomos (Semanas 5-6)
> *Objetivo: el agente puede generar y entregar reportes PDF sin intervención humana.*

#### 3.1 Motor de Reportes PDF
**Nuevo archivo:** `atlas_ai/reporting/pdf_report.py`

Usar `weasyprint` (CSS→PDF, ideal para layouts cartográficos) con fallback a `reportlab`:

```python
class ReportBuilder:
    def __init__(self, title: str, template: str = "default"): ...

    def add_section(self, heading: str, body: str) -> "ReportBuilder": ...
    def add_map(self, geojson_or_path: str, title: str = "") -> "ReportBuilder": ...
    def add_table(self, df_or_rows, headers: list[str]) -> "ReportBuilder": ...
    def add_chart(self, chart_type: str, data: dict) -> "ReportBuilder": ...
    def add_lineage(self, job: Job) -> "ReportBuilder": ...  # linaje automático
    async def export_pdf(self, output_path: Path) -> Path: ...
    async def export_html(self, output_path: Path) -> Path: ...
```

**Templates disponibles:**
- `default` — reporte ejecutivo con portada, índice, secciones y pie de página.
- `cartographic` — layout con mapa principal, leyenda y metadatos EPSG.
- `lidar` — perfil de nube de puntos + estadísticas de elevación.
- `time_series` — gráficas de evolución temporal de índices espectrales.

#### 3.2 Herramienta MCP `generate_report`
**Archivo:** `atlas_ai/gateway/local_tools.py`

Exponer el motor de reportes como herramienta MCP del gateway:

```python
@mcp_tool
async def generate_report(
    title: str,
    sections: list[dict],          # {heading, body, map?, table?, chart?}
    output_format: Literal["pdf","html"] = "pdf",
    template: str = "default",
    job_id: str | None = None,     # adjunta linaje del job automáticamente
) -> dict:
    """Genera un reporte PDF/HTML listo para entregar al usuario."""
```

#### 3.3 Endpoint de descarga en WebUI
**Archivo:** `atlas_ai/views/webui/server.py`

```python
@app.get("/api/reports/{filename}")
async def download_report(filename: str):
    path = reports_dir() / filename
    return FileResponse(path, media_type="application/pdf")
```

---

### Fase 4 — CLI Async y UX Mejorada (Semanas 7-8)
> *Objetivo: la CLI muestra progreso en tiempo real y puede cancelar operaciones.*

#### 4.1 CLI Async con Rich
**Archivo:** `atlas_ai/views/cli/main.py`

Migrar el dispatcher a async y usar `rich` para progress bars y paneles:

```python
# Reemplazar argparse puro por Typer (async-friendly) o asyncio.run() global
async def main_async() -> None:
    args = parse_args()
    handler = HANDLERS[args.command]
    await handler(args)          # todos los handlers son async

def main() -> None:
    asyncio.run(main_async())
```

**Comandos nuevos a agregar:**

| Comando | Descripción |
|---|---|
| `atlas-ai run <tool> [params]` | Ejecuta herramienta MCP con progress en tiempo real |
| `atlas-ai jobs` | Lista jobs activos/recientes con estado |
| `atlas-ai jobs watch <id>` | Sigue un job en vivo (streaming output) |
| `atlas-ai report <job_id>` | Genera PDF del último job |
| `atlas-ai memory search <query>` | Busca en Obsidian + Learning Brain |
| `atlas-ai memory save <nota>` | Guarda nota directamente en memoria |
| `atlas-ai graphify sync` | Actualiza el grafo de conocimiento |
| `atlas-ai brains export <dest>` | Exporta cerebro BASE a ZIP |
| `atlas-ai doctor` | Diagnóstico de salud de todos los backends |

#### 4.2 UX: Rich Progress + Live Panel
**Archivo:** `atlas_ai/views/cli/ux.py`

```python
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, TimeElapsedColumn
from rich.table import Table

async def live_job_view(job_id: str) -> None:
    """Panel en vivo con estado del job, steps y logs recientes."""
    with Live(generate_layout(job_id), refresh_per_second=4) as live:
        async for event in orchestrator.stream(job_id):
            live.update(generate_layout(job_id, event))
```

---

### Fase 5 — Mejoras al Sandbox y Seguridad (Semanas 9-10)
> *Objetivo: el sandbox es seguro ante scripts maliciosos y no consume recursos ilimitados.*

#### 5.1 Límites de Recursos
**Archivo:** `atlas_ai/executor/sandbox.py`

```python
@dataclass
class ResourceLimits:
    cpu_seconds: float = 60.0
    memory_mb: int = 512
    max_files: int = 50
    max_output_bytes: int = 500_000

# En Windows: JobObject via ctypes
# En Linux: resource.setrlimit + cgroups
async def run_python(self, code: str, limits: ResourceLimits | None = None) -> SandboxResult:
    limits = limits or ResourceLimits()
    ...
```

#### 5.2 AST Pre-Execution Inspector
**Nuevo archivo:** `atlas_ai/executor/ast_inspector.py`

```python
BLOCKED_CALLS = {
    "os.system", "os.popen", "subprocess.Popen", "subprocess.run",
    "subprocess.call", "socket.socket", "eval", "exec",
    "ctypes.cdll", "ctypes.windll", "__import__",
    "importlib.import_module",
}

def inspect(code: str) -> list[SecurityViolation]:
    """Retorna lista de violaciones. Lista vacía = seguro."""
    tree = ast.parse(code)
    visitor = _CallVisitor(BLOCKED_CALLS)
    visitor.visit(tree)
    return visitor.violations
```

#### 5.3 SQL Injection Guard para PostGIS y SpatiaLite
**Nuevo archivo:** `atlas_ai/executor/sql_guard.py`

```python
BLOCKED_PATTERNS = [
    r";\s*(DROP|DELETE|TRUNCATE|ALTER|CREATE)\s",
    r"--\s",          # comentario SQL clásico de inyección
    r"\/\*.*\*\/",    # comentario de bloque
    r"xp_cmdshell",   # SQL Server
    r"LOAD_FILE\s*\(", r"INTO\s+OUTFILE",
]

def validate_query(sql: str) -> None:
    """Lanza SQLInjectionError si detecta patrones peligrosos."""
```

---

### Fase 6 — Fotogrametría, LiDAR y Sensores Remotos (Semanas 11-14)
> *Objetivo: subagentes especializados para adquisición y procesamiento de datos complejos.*

#### 6.1 Subagente LiDAR (`lidar_mcp`)
**Nuevo directorio:** `atlas_ai/builtin_mcps/lidar/`

Herramientas expuestas:
- `classify_ground` — filtro de suelo (PDAL SMRF/PMF)
- `generate_dem` — DTM/DSM/CHM a partir de nube clasificada
- `extract_canopy_height` — modelo de altura de dosel (CHM = DSM − DTM)
- `point_density` — mapa de densidad de puntos por m²
- `las_info` — estadísticas del archivo (puntos, clases, bounds, EPSG)

#### 6.2 Subagente de Sensores Remotos (`remote_sensing_mcp`)
**Nuevo directorio:** `atlas_ai/builtin_mcps/remote_sensing/`

Herramientas:
- `search_stac` — búsqueda por BBOX, fecha y cobertura de nubes
- `download_sentinel2` — descarga banda por banda con filtro <15% nubes
- `atmospheric_correction` — corrección radiométrica (DOS1/Sen2Cor)
- `compute_index` — NDVI, NDWI, NBR, EVI, SAVI, NDRE con contrato de salida
- `change_detection` — diferencia temporal entre dos fechas

#### 6.3 Subagente ODM (`odm_mcp`)
**Nuevo directorio:** `atlas_ai/builtin_mcps/odm/`

Herramientas:
- `start_reconstruction` — lanzar pipeline ODM con parámetros
- `get_task_status` — monitoreo de progreso (streaming)
- `download_outputs` — ortomosaico, nube de puntos, malla 3D
- `list_tasks` — proyectos ODM activos

---

### Fase 7 — Observabilidad y Salud del Sistema (Semana 15)
> *Objetivo: visibilidad total de lo que hace el gateway en todo momento.*

#### 7.1 Métricas de Backend
**Nuevo archivo:** `atlas_ai/core/metrics.py`

```python
@dataclass
class BackendMetrics:
    name: str
    status: Literal["up","down","degraded"]
    uptime_s: float
    tool_calls_total: int
    tool_calls_success: int
    tool_calls_error: int
    avg_latency_ms: float
    last_error: str | None
    circuit_state: Literal["closed","open","half_open"]
```

**Endpoint WebUI:**
```
GET /api/health       → { backends: [...BackendMetrics], jobs_active: N }
GET /api/metrics      → Prometheus-compatible text format (opcional)
```

#### 7.2 Dashboard de Salud en WebUI
**Archivo:** `atlas_ai/views/webui/views/system.py`

Expandir la vista de sistema actual con:
- Tarjetas de estado por backend (QGIS, PostGIS, SpatiaLite, Obsidian, ArcGIS)
- Contador de herramientas disponibles por backend
- Histograma de latencia (últimas 100 llamadas)
- Estado del circuit breaker (CLOSED / OPEN / HALF-OPEN)
- Alertas automáticas en WebUI si un backend cae

---

### Fase 8 — Archivado, Búsqueda y Exportación de Memoria (Semana 16)
> *Objetivo: la memoria del agente es navegable, buscable y exportable.*

#### 8.1 Archivado Automático del Vault
**Archivo:** `atlas_ai/gateway/vault.py`

Agregar política de archivado: logs más viejos de N días se comprimen a ZIP:

```python
async def archive_old_logs(self, older_than_days: int = 30) -> int:
    """Comprime logs antiguos. Retorna número de archivos comprimidos."""
```

#### 8.2 Búsqueda Semántica en Memoria
**Nuevo archivo:** `atlas_ai/tools/memory_search.py`

```python
async def search_memory(
    query: str,
    sources: list[Literal["scripts","logs","memoria","docs","learning"]] = None,
    limit: int = 10,
) -> list[MemoryResult]:
    """Busca en Obsidian y Brain Learning. Retorna fragmentos relevantes."""
```

Implementación: `grep` sobre vault + `graphify query` para contexto relacional.

#### 8.3 Memory-First Hook en el Gateway
**Archivo:** `atlas_ai/gateway/router.py`

Después de cada `call_tool()` exitoso con resultado que incluya aprendizaje (ej. corrección de script, nueva metodología), guardar automáticamente en memoria:

```python
# Patrón: post-call hook
async def call_tool(self, name, args):
    result = await self._dispatch(name, args)
    await self._memory_first_hook(name, args, result)   # siempre
    return result

async def _memory_first_hook(self, tool: str, args: dict, result):
    if _should_persist(result):                          # heurística
        await vault.log_execution(task=tool, ...)
```

---

## 5. Mejoras de Código Inmediatas (Quick Wins)

Estas mejoras no requieren nuevas fases — se pueden hacer hoy sobre el código existente:

### QW-1: Backoff en `BackendClient.connect()`
**Archivo:** `atlas_ai/gateway/client.py` — agregar retry loop en `connect()` con `asyncio.sleep(delay * 2^attempt)`.

### QW-2: Límite de buffer en `api_job_stream`
**Archivo:** `atlas_ai/views/webui/server.py` — el buffer de historial de job no tiene límite. Agregar `maxlen=500` al deque para no saturar clientes que se conectan tarde.

### QW-3: Validación de nombres de herramienta en Router
**Archivo:** `atlas_ai/gateway/router.py` — antes del dispatch, verificar que `name` no contenga caracteres especiales (path traversal en nombres de tool).

### QW-4: Archivos de contrato en Sandbox
**Archivo:** `atlas_ai/executor/sandbox.py` — `check_contract_header()` solo verifica presencia de campos, no formato. Agregar validación de tipos en INPUTS/OUTPUTS (que sean JSON válidos).

### QW-5: Vault sin sobrescritura
**Archivo:** `atlas_ai/gateway/vault.py` — si ya existe una nota con el mismo filename, agregar sufijo timestamp en vez de sobrescribir silenciosamente.

### QW-6: Modo async en CLI handlers
**Archivo:** `atlas_ai/views/cli/handlers.py` — envolver las llamadas que usan `asyncio.run()` internamente en un único loop compartido al inicio de `main()` para evitar múltiples event loops.

### QW-7: Rich en todos los handlers
**Archivo:** `atlas_ai/views/cli/ux.py` — ya existe `banner()` y `enable_ansi()`. Agregar `ux.error()`, `ux.success()`, `ux.info()` con colores consistentes (rojo/verde/cian) para reemplazar prints directos en handlers.

---

## 6. Arquitectura de Seguridad

```
[Prompt del Usuario / Llamada LLM]
             │
             ▼
┌────────────────────────────────────────────┐
│ 1. Prompt Guardrail                        │
│    - Detección inyección / jailbreak       │
│    - Filtro comandos destructivos          │
└────────────────┬───────────────────────────┘
                 ▼
┌────────────────────────────────────────────┐
│ 2. AST Inspector (Pre-Ejecución)           │
│    - Bloqueo: os, subprocess, socket,      │
│      ctypes, eval, exec, __import__        │
└────────────────┬───────────────────────────┘
                 ▼
┌────────────────────────────────────────────┐
│ 3. SQL Guard                               │
│    - Parámetros parametrizados obligatorios│
│    - Bloqueo: DROP, DELETE, LOAD_FILE      │
└────────────────┬───────────────────────────┘
                 ▼
┌────────────────────────────────────────────┐
│ 4. PathGuard & Filesystem Boundaries       │
│    - Canonicidad absoluta (resolve strict) │
│    - Validación contra allowed_roots       │
└────────────────┬───────────────────────────┘
                 ▼
┌────────────────────────────────────────────┐
│ 5. Sandbox con Resource Limits             │
│    - CPU cap · Memory cap · File quota     │
│    - Timeout estricto (max 300s)           │
│    - Process tree kill en timeout          │
│    - Entorno aislado (sin secretos)        │
└────────────────────────────────────────────┘
```

---

## 7. Stack Tecnológico

| Capa | Tecnología | Uso |
|---|---|---|
| Gateway async | `asyncio` + `FastMCP` + `anyio` | Core del orquestador |
| WebUI | `FastAPI` + `Jinja2` + SSE + WebSocket | Dashboard + tiempo real |
| CLI | `argparse` → migrar a `Typer` + `Rich` | UX de terminal |
| Reportes PDF | `WeasyPrint` (primario) + `ReportLab` (fallback) | Exportación autónoma |
| Workflow Graph | `D3.js` / `vis-network` (frontend) | Visualización en WebUI |
| LiDAR | `PDAL` + `Laspy` + `WhiteboxTools` | Procesamiento nubes de puntos |
| Sensores Remotos | `Rasterio` + `STAC API` + `SentinelHub` | Imágenes satelitales |
| Fotogrametría | `OpenDroneMap API` | Ortomosaicos + mallas 3D |
| Seguridad | `ast` (stdlib) + `Bandit` + `Semgrep` | Análisis estático |
| Observabilidad | Métricas internas + opcionalmente Prometheus | Salud del sistema |

---

## 8. Próximos 3 Pasos Inmediatos

1. **[ ] QW-1 + QW-2**: Backoff en `BackendClient` y límite de buffer en stream de jobs — son los quick wins de mayor impacto en estabilidad.
2. **[ ] Fase 3 — Motor PDF**: Implementar `atlas_ai/reporting/pdf_report.py` con template `default` y la herramienta MCP `generate_report`. Dependencia: `weasyprint`.
3. **[ ] Fase 2.2 — WebSocket Workflow**: Agregar endpoint `/ws/workflow` + vista `workflow.py` en WebUI para visualización del grafo de tareas en tiempo real con D3.js.
