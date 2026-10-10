# Plan de Desarrollo — AtlasAI
> Borrador v3 (2026-09-18), reescrito con el dueño. Reemplaza al plan del 2026-09-15.

## 1. Visión y principio rector

AtlasAI es un **gateway MCP** que conecta a un LLM con software GIS y de teledetección: QGIS, ArcGIS Pro, LiDAR, PostGIS, SpatiaLite y, próximamente, Metashape, Remote Sensing y ODM.

**Principio rector: minimizar los tokens del LLM.**
- Los MCP deben ser tan completos que el LLM solo tenga que *usar herramientas*.
- Todo lo que el sistema pueda hacer sin LLM (convertir documentos, generar reportes, mostrar el flujo, indexar) se hace en código.
- El LLM programa **solo cuando falta una herramienta**, y esa solución se aprende una vez (ver §2).

## 2. Ciclo de aprendizaje (programar es el último recurso)

```
falta una tool -> LLM escribe script -> sandbox valida (AST, contrato, CRS)
   -> se guarda en la carpeta destino + ficha en Obsidian + nodo en Graphify
   -> la próxima vez se REUTILIZA (check-first), sin reprogramar
```

- **Desarrollo:** lo aprendido va al cerebro BASE (`obsidian/AtlasAI/`); Graphify mapea el código fuente.
- **Producción:** BASE es solo lectura; lo aprendido va al cerebro de APRENDIZAJE (`~/.atlasai/brain_learning/`); Graphify rastrea los scripts que crea el LLM.
- Un script que se promueve a herramienta estable del MCP correspondiente deja de ser "script" y pasa a ser parte del catálogo (§F4).

## 2b. Actualización 2026-10-10

Cambios posteriores al borrador v3 (verificados con la suite de tests):

- **JobOrchestrator cableado** y **auto-reporte** de jobs (`report=True`): el reporte PDF se arma sin LLM.
- **ENVI** con sesión persistente (una ventana que se abre una vez; ENVI solo admite una sesión por licencia).
- **WebUI** reorganizada en 5 grupos con sub-pestañas (Mapa+Conocimiento → Grafo; Proyectos → Workspaces),
  workflow con nodos arrastrables, tabla de **uso de herramientas** (contadores persistentes en
  `~/.atlasai/logs/tool_usage.json`) y selector de **MCPs que ve el LLM** en el Dashboard.
- **Seguridad local de la WebUI**: validación de `Host`/`Origin` (anti DNS-rebinding y CSRF).
- **Calidad**: README, CI (ruff + pytest en Windows), tests para QGIS/PostGIS/front, `atlas-ai doctor`
  con ENVI/ArcGIS/QGIS/PDAL/GPU, `webui/server.py` dividido en `routes/`.
- **PostGIS**: `DROP DATABASE/SCHEMA/ROLE/EXTENSION`, `ALTER SYSTEM` y `TRUNCATE … CASCADE` exigen
  `confirm_destructive=true`.
- **Skills con respaldo** (`builtin_skills/`, español): 66 skills en formato de *instrucción para el LLM* (antes de empezar,
  flujo, reglas duras, qué reportar), **globales** (sin país fijo) y **neutrales respecto al software**; cada cifra con fuente
  citada, fecha de revisión y nivel de confianza. Cubren fundamentos (CRS, formatos, calidad, georreferenciación, GNSS, clima),
  análisis vectorial y de decisión, raster, cartografía, teledetección (corrección atmosférica/topográfica, análisis espectral,
  fusión, series y cambios, vegetación, agua, incendios, LST, SAR), ML (supervisada, no supervisada, OBIA, regresión, profunda),
  terreno e hidrología, riesgos, LiDAR, fotogrametría y aplicaciones. Validador `atlas-ai skill validate` (avisa si una skill
  nombra un programa de escritorio o le faltan secciones) y sincronización al cerebro BASE (`atlas-ai skill sync-brain`).
  El enrutador `gis-metodo-de-trabajo-geoespacial` dirige cualquier tarea a la skill correcta.
- **Agentes expertos** por software/área (`atlas-ai experts install`): LiDAR, teledetección, SIG, datos, fotogrametría,
  conocimiento y coordinador; tool `atlas_experts` con estado por licencia y uso por experto.
- Pendiente: `executor/sql_guard.py` no está cableado a ningún servidor (heurística con falsos positivos
  en comentarios SQL): cablearlo con cuidado o retirarlo; partir `console.py` y `lidar/server.py`.

## 3. Estado real (verificado en código el 2026-09-18)

| Área | Estado |
|---|---|
| Gateway async, backoff, circuit breaker, EventBus | Hecho |
| Sandbox + AST inspector + SQL guard | Hecho |
| Dos cerebros, modo dev/prod, búsqueda de memoria, archivado de logs | Hecho |
| Workspaces (`gateway/workspace.py`) y subida de archivos en WebUI (`/api/upload`) | Hecho |
| `ReportBuilder` PDF/HTML y tool `generate_report` | Hecho, pero **lo arma el LLM** (gasta tokens) |
| MCP: QGIS, PostGIS, SpatiaLite, LiDAR, ArcGIS Pro (reescrito) | Hecho, completitud sin medir |
| MCP: ODM, Remote Sensing | Primer servidor, falta madurar |
| `JobOrchestrator` | **Existe pero no está cableado**: ninguna tool crea jobs ni pasos |
| Vista de workflow en WebUI | Solo lee logs; no muestra jobs reales |
| MarkItDown | Solo lo dispara el LLM (`ingest_document`); no hay ingesta automática en WebUI/CLI |
| Instalar skills desde GitHub / registrar MCP dinámicos | Existe (`add_skill_git`, `_dynamic_servers`); flujo completo y seguridad **sin verificar** |
| Graphify en producción (scripts del LLM) | **Sin verificar** |
| Metashape | No existe |

## 4. Fases (ordenadas por impacto en tokens)

### F0 — Auditoría rápida (antes de construir)
Cerrar las incógnitas para no planificar a ciegas:
1. ¿El flujo sandbox -> carpeta destino -> ficha Obsidian -> grafo funciona de punta a punta, en modo dev y en prod?
2. ¿El LLM encuentra un script guardado antes de reescribirlo (check-first efectivo)?
3. ¿Instalar un MCP externo (arranque, validación, exposición de tools, circuit breaker) funciona completo?
4. Por cada MCP: lista de tareas comunes que hoy obligan al LLM a programar.

### F1 — Workflow en tiempo real (real)
- Cablear el Router: cada llamada a tool = job/paso en `JobOrchestrator` (MCP destino, tool, estado, duración).
- Puente entre procesos (Gateway y WebUI son procesos separados): archivo de estado / socket local, no memoria compartida.
- WebUI dinámica: grafo Gateway -> MCP con nodos que cambian de color (idle / ejecutando / error), timeline de pasos, MCP conectados.

### F2 — Ingesta automática de documentos
- Subir Word/PDF/XLSX desde WebUI o CLI -> MarkItDown convierte a `.md` localmente, sin LLM.
- Destino según contenido: normas/teoría -> `AtlasAI/Docs/`; procedimiento ejecutable -> skill en `~/.atlasai/skills/`.

### F3 — Reporte profesional automático
- Al cerrar un job se genera el reporte desde su linaje (fuentes, parámetros, script, tiempos, mapas), sin que el LLM lo redacte.
- Plantillas profesionales (ejecutiva, cartográfica, LiDAR, teledetección). El LLM solo pide "reporte del job X".
- Descarga y listado en WebUI y CLI.

### F4 — Completitud de los MCP ("que el LLM no programe")
- Catálogo por MCP con tareas comunes de SIG/teledetección cubiertas por herramientas (QGIS, ArcGIS Pro, LiDAR, PostGIS, SpatiaLite).
- Cada script de F0.4 y cada script reutilizado con frecuencia se promueve a tool del MCP.
- Skills por software/caso específico enlazadas a las tools.

### F5 — Ciclo de aprendizaje y Graphify en producción
- Reforzar check-first: `search_memory` + `list_generated_scripts` antes de programar.
- Graphify rastrea y grafica los scripts creados en producción; registro automático al guardarlos.
- Métrica: % de tareas resueltas con script reutilizado vs. reprogramado.

### F6 — Ecosistema: MCP y skills externos
- Instalar MCP externos y skills (GitHub, ZIP, ruta local) desde CLI y WebUI.
- Validación previa: licencia visible, revisión del código en el sandbox, PathGuard, límites de rutas.
- Registro dinámico con circuit breaker y aparición inmediata en el workflow.

### F7 — Espacio LiDAR y workspaces en WebUI
- Panel LiDAR: filtra los `.las/.laz` del workspace, metadatos, densidad, preview y acciones (clasificar, DEM, filtrar). Sin duplicar el upload general.
- Todo trabajo ocurre dentro de un workspace que rastrea sus archivos (LiDAR, shp, raster, QGIS, etc.); la CLI puede crear y gestionar workspaces y subir archivos.

### F8 — Nuevos MCP
Metashape, Remote Sensing (STAC/Sentinel-2, índices, cambio temporal) y ODM, cada uno con su skill y las mismas garantías de F4.

## 5. Reglas de oro (se mantienen)
1. **Check-first:** memoria y scripts guardados antes de crear nada.
2. **CRS homogéneo** en toda operación multi-capa.
3. **Contrato de script** obligatorio (`SCRIPT_ID`, `INPUTS`, `OUTPUTS`, `DEPENDENCIES`, `EPSG_TARGET`).
4. **Memory-First:** todo aprendizaje se persiste; nunca se descarta.
5. **Sandbox antes de persistir:** ningún script se guarda sin validar.
6. **Linaje** de todo producto en `obsidian/AtlasAI/Logs/`.
7. **PathGuard** y sin operaciones destructivas sin confirmación.
8. **Licencias:** verificar antes de vendorizar código de terceros (lección del 2026-09-16).

## 6. Preguntas abiertas para el dueño
- ¿Metashape se conecta por su API de Python o por otra vía?
- ¿Qué tipo de reporte es prioritario primero (ejecutivo, cartográfico, LiDAR)?
- ¿Los MCP y skills externos deben pasar por aprobación manual del usuario antes de activarse?
- ¿Cuál es el software con más tareas repetitivas hoy (para priorizar F4)?

## 7. Estado de implementación (2026-09-18)

| Fase | Estado | Qué quedó |
|---|---|---|
| F0 | Hecha | Auditoría; corregido: PyQGIS no persistía, contrato de script no se guardaba, graphify no se actualizaba |
| F1 | Hecha | Workflow real (JSONL entre procesos, llamadas en ejecución, jobs con pasos); verificado en el navegador |
| F2 | Hecha | MarkItDown automático desde WebUI/CLI/tool, clasificación docs vs skill, modo dev/prod |
| F3 | Hecha | Reporte profesional automático por job (`generate_job_report`, vista Reportes, `atlas-ai report`) |
| F4 | Hecha | LiDAR (CHM, recorte), teledetección (índices, descarga AOI, recorte, cambios), catálogo de capacidades (`find_tool_for_task`) |
| F5 | Hecha | `run_generated_script` (reutilizar sin reenviar código), versionado, duplicados, métrica `learning_stats` |
| F6 | Hecha | Revisión de MCP/skills externos (licencia, AST, prompt-injection), health check, inactivo si no arranca |
| F7 | Hecha | Panel LiDAR con nubes del workspace y subida, CLI `workspace put/files`, re-catalogado automático |
| F8 | Hecha | MCP Metashape, ODM completo, máscara de nubes, 3 skills |

### Pendiente real (necesita tu entorno, no se pudo verificar aquí)
- **Metashape**: probado con un módulo simulado; falta una corrida con Metashape Pro real (`metashape_check`).
- **ODM**: probado contra un NodeODM simulado; falta un NodeODM/WebODM real.
- **Gaps del catálogo** (`atlas-ai capabilities --gaps`): exportar layout de QGIS a PDF/PNG, importar shp/GeoJSON a PostGIS/SpatiaLite, corrección atmosférica de L1C.
- **PDF con weasyprint**: en Windows cae a reportlab (sin GTK); el PDF es más sobrio que el HTML.
- Dependencias opcionales por instalar según uso: `uv sync --extra lidar --extra remote_sensing --extra reporting`.

## 8. F9 — Cerebro propio en 3D (2026-09-18) — HECHA

Atlas ya no depende de Obsidian como almacén de memoria.

- **Cerebro = grafo** (`atlas_ai/brain/`): nodos (script, skill, lección, error, doc, job, workspace, MCP, reporte...) y aristas, en JSONL append-only.
- **Dos capas:** BASE (`atlas_ai/brain_base/`, viaja con el paquete, solo lectura en producción, **no se dibuja**) y APRENDIZAJE (`~/.atlasai/brain_learning/graph/`, la que se ve crecer).
- **Crece solo:** validate_script, run_generated_script (el nodo late), log_execution (job + error + lección), reportes, ingesta de documentos e instalación de MCP/skills.
- **WebUI → pestaña Cerebro:** 3D interactivo (3d-force-graph vendorizado), nodos nuevos con destello en tiempo real, detalle y conexiones, filtros y búsqueda.
- **Obsidian = fuente externa opcional** (solo lectura): `atlas-ai brains connect-obsidian <ruta>` o Sistema → Notas externas. Migración: `atlas-ai brains import-obsidian <ruta> [--capa base|learning]`.
- **Pendiente:** AGENTS.md / CLAUDE.md siguen pidiendo a Claude Code documentar en `obsidian/AtlasAI/Memoria/` (flujo del desarrollador); decidir si pasa al cerebro BASE.
