# AtlasAI

Gateway **MCP** que conecta a un LLM con software GIS y de teledetección (QGIS, ArcGIS Pro, ENVI,
LiDAR, PostGIS, SpatiaLite, ODM, Metashape, Sentinel/STAC) y lo hace gastando el mínimo de tokens:
los MCP traen las herramientas completas y el LLM solo programa cuando falta una; lo que aprende
se guarda y se reutiliza.

```
LLM (Claude, Cursor, opencode, Antigravity…)
        │  MCP (stdio)
   atlas-gateway  ── un daemon compartido (N ventanas, 1 árbol de backends)
        │
   ┌────┴─────────────────────────────────────────────────────┐
 QGIS  ArcGIS Pro  ENVI  LiDAR  PostGIS  SpatiaLite  ODM  Metashape  Remote sensing  …
```

## Qué incluye

| Pieza | Para qué |
|---|---|
| **Gateway** (`atlas-gateway`) | Expone las herramientas de todos los MCP + herramientas locales (memoria, workspaces, reportes). Reintentos, circuit breaker, bus de eventos. |
| **CLI** (`atlas-ai`) | Instala, configura clientes LLM, gestiona MCPs/skills/BDs/workspaces. Determinista: no usa LLM. |
| **WebUI** (`atlas-ai ui`) | Panel en `http://127.0.0.1:8787`: estado del gateway, workflow en vivo, cerebro 3D, LiDAR, workspaces, reportes. |
| **Cerebro** | Grafo de conocimiento con dos capas: BASE (versionada) y APRENDIZAJE (`~/.atlasai/brain_learning`). |
| **Skills y expertos** | Skills en español con fuentes citadas (`atlas-ai skill validate`) y agentes expertos por software (`atlas-ai experts install`). |
| **Sandbox** | Valida con AST los scripts que escribe el LLM antes de guardarlos o ejecutarlos. |

## Requisitos

- Python **3.12** (`.python-version`) y [uv](https://docs.astral.sh/uv/).
- Opcionales según lo que uses: QGIS, ArcGIS Pro (solo Windows), ENVI 5.x con licencia, PDAL,
  PostgreSQL/PostGIS, `mod_spatialite`. `atlas-ai doctor` te dice qué falta.

## Instalación

```bash
git clone <repo> && cd AtlasAI
uv sync                          # núcleo
uv sync --extra lidar --extra lidar-ml --extra reporting   # extras que necesites
atlas-ai init --default          # crea ~/.atlasai e inyecta el gateway en tus clientes LLM
atlas-ai doctor                  # verifica el entorno
```

Sin instalar: `python atlas-ai.py <comando>`. Lista completa de comandos en [COMANDOS.md](COMANDOS.md).

## Uso rápido

```bash
atlas-ai ui                      # panel web
atlas-ai workspace create mi_proyecto D:/proyectos/mi_proyecto
atlas-ai memory search "ndvi"    # consulta el cerebro antes de programar
```

Después abre tu cliente LLM: verá las herramientas del gateway.

## Estructura

```
atlas_ai/
  gateway/         servidor MCP, daemon, router, herramientas locales
  builtin_mcps/    qgis · arcgispro · envi · lidar · postgis · spatialite · odm · metashape · remote_sensing
  brain/           cerebro (grafo JSONL), búsqueda e ingesta
  executor/        sandbox + inspector AST + guard SQL
  tools/           instalador, config, workspaces, proyectos, consola
  views/cli        CLI                views/webui   panel web (FastAPI + JS sin framework)
  reporting/       reportes PDF/HTML de los jobs
```

## Desarrollo

```bash
uv run pytest -q                 # suite completa (~4 min); un módulo: uv run pytest atlas_ai/gateway -q
uv run ruff check atlas_ai       # lint
graphify update .                # refresca el grafo de código tras cambios
```

Reglas del proyecto (rutas, cerebros, protocolo check-first, logs centralizados): [AGENTS.md](AGENTS.md).
Plan y estado: [PLAN_DE_DESARROLLO.md](PLAN_DE_DESARROLLO.md).

## Notas por producto

- **ENVI** admite **una sola sesión** por licencia/máquina: cierra otras instancias antes de usar
  el MCP; se abre una vez y se reutiliza (`envi_open_session` / `envi_close_session`).
- **WebUI** solo escucha en `127.0.0.1` y valida `Host`/`Origin` de cada petición.

## Licencia

MIT.
