> **Español** · [English](/CONTRIBUTING.md)

# Contribuir a AtlasGeo AI

Gracias por querer ayudar. Esta guía explica cómo funciona AtlasGeo AI por dentro, cómo preparar el entorno y qué
esperamos de un cambio. Si algo no queda claro, abre un issue antes de empezar.

## AtlasGeo AI en dos minutos

AtlasGeo AI es un **gateway MCP**: una sola conexión entre tu cliente LLM (Claude, Codex, Antigravity, Gemini, opencode) y el
software GIS y de teledetección. La idea central es **gastar pocos tokens**: el LLM usa herramientas ya hechas y solo
programa cuando ninguna sirve.

```text
cliente LLM ── MCP (stdio) ──► relay ──► daemon compartido (atlasgeo-gateway) ──► backends MCP
                                          │                                    QGIS · ArcGIS Pro · ENVI · LiDAR
                                          ├─ router, reintentos, circuit        PostGIS · SpatiaLite · Metashape · …
                                          ├─ herramientas locales (memoria, workspaces)
                                          └─ cerebro (grafo de conocimiento)
```

| Pieza | Dónde vive | Qué hace |
|---|---|---|
| **Gateway y daemon** | `atlasgeo_ai/gateway/` | Un daemon atiende a todas las ventanas; cada ventana (relay) es una sesión con su workspace. |
| **Backends MCP** | `atlasgeo_ai/builtin_mcps/` | Un servidor por software. Cada herramienta tiene un JSON Schema estricto. |
| **Cerebro** | `atlasgeo_ai/brain/`, `atlasgeo_ai/brain_base/` | Grafo en JSONL con dos capas: **BASE** (solo skills y documentos, viaja con el paquete) y **APRENDIZAJE** (lo que aprende cada usuario, en `~/.atlasgeo`). |
| **Skills** | `atlasgeo_ai/builtin_skills/` | Procedimientos con fuentes citadas, validados con `atlasgeo skill validate`. |
| **Sandbox** | `atlasgeo_ai/executor/` | Valida con AST los scripts que escribe el LLM antes de ejecutarlos o guardarlos. |
| **CLI y panel** | `atlasgeo_ai/views/` | `atlasgeo` (determinista, sin LLM) y el panel web local (`atlasgeo ui`). |

### Los workspaces

Un **workspace** es la carpeta de un proyecto. Cada sesión del LLM debe elegir o crear uno antes de usar el resto de
las herramientas, para que nada se guarde fuera de él. Ejemplo:

```bash
# 1. Crea un workspace (la zona UTM sirve para los cálculos métricos)
atlasgeo workspace create demo --path D:/proyectos/demo --utm 18S

# 2. Copia datos dentro de él: AtlasGeo los cataloga (vectores, rasters, BDs, documentos…)
atlasgeo workspace put demo capas.gpkg ortofoto.tif

# 3. Compruébalo
atlasgeo workspace list
atlasgeo workspace files demo
```

En tu cliente LLM puedes indicar el workspace escribiendo `/demo` (o `//demo`) en cualquier parte del mensaje; el
LLM lo elige con la herramienta `workspace_select`. Si no lo haces, AtlasGeo se lo pedirá antes de seguir.

## Preparar el entorno

Requisitos: Python 3.12+ y [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/AtlasGeo-AI/AtlasGeo-AI && cd AtlasGeo-AI
uv sync --extra dev                    # añade --extra lidar --extra geo --extra remote_sensing según lo que toques
atlasgeo init --default                # crea ~/.atlasgeo (no toca nada del repo)
atlasgeo doctor                        # qué falta en tu equipo

uv run pytest -q -p no:cacheprovider   # suite completa (~3 min); un módulo: uv run pytest atlasgeo_ai/gateway -q
uv run ruff check atlasgeo_ai             # lint
```

Los tests no necesitan QGIS, ArcGIS ni ENVI: usan dobles. El CI ejecuta la suite en Windows.

## Cómo contribuir

1. Abre un issue (o comenta uno existente) para acordar el cambio, sobre todo si es grande.
2. Crea una rama desde `master`: `feat/<tema>`, `fix/<tema>`, `docs/<tema>`.
3. Haz commits pequeños, con mensajes tipo `feat(gateway): …`, `fix(rustgis): …`, `docs: …`, `test: …`, `chore: …`.
4. Antes de abrir el pull request: `uv run pytest -q` y `uv run ruff check atlasgeo_ai` en verde.
5. En el PR cuenta **qué** cambia y **por qué**, y cómo lo probaste (qué sistema, qué software).

## Reglas del proyecto

- **No rompas Windows.** Es la plataforma probada. Un cambio para otro sistema va en ramas específicas y no altera el
  comportamiento de Windows.
- **Herramientas MCP:** cada herramienta nueva lleva un JSON Schema estricto. Las coordenadas son `[longitud, latitud]`.
- **GIS:** valida las geometrías (`is_valid`) antes de operaciones pesadas y proyecta a UTM para medir distancias o áreas.
- **Scripts generados:** llevan la cabecera de contrato (`SCRIPT_ID`, `DESCRIPTION`, `INPUTS`, `OUTPUTS`,
  `DEPENDENCIES`, `EPSG_TARGET`) y limpian sus temporales.
- **Cerebro:** lo aprendido (lecciones, errores, jobs, scripts) va siempre a APRENDIZAJE. Al BASE solo entran skills y
  documentos, con `atlasgeo skill sync-brain` o `atlasgeo ingest --base`. No subas nodos con datos personales, rutas
  de tu equipo o nombres de proyectos.
- **Datos de usuario fuera del repo:** scripts generados, logs y notas viven en `~/.atlasgeo`. No los versiones.
- **Privacidad:** antes de subir capturas, logs o ejemplos, quita rutas con tu usuario, claves y datos de terceros.

## Añadir cosas

<details>
<summary><b>Una herramienta a un backend existente</b></summary>

1. Añádela en el `server.py` del backend (`atlasgeo_ai/builtin_mcps/<backend>/`) como función `async` con su esquema.
2. Si llama a algo bloqueante (disco, subprocesos, red), ejecútalo con `asyncio.to_thread`.
3. Añade pruebas en la carpeta `tests/` del backend.
4. Si cubre una tarea nueva, regístrala para que `atlasgeo capabilities` la vea.
</details>

<details>
<summary><b>Una skill</b></summary>

1. Crea el archivo en `atlasgeo_ai/builtin_skills/<área>/` con el encabezado YAML (`name`, `description`, `version`,
   `actualizado`, `revisar_antes`, `confianza`, `areas`) y las secciones obligatorias.
2. Describe el **método**, no un programa concreto; cita al menos tres fuentes (una fuerte) y marca como
   `(criterio práctico)` las cifras sin fuente.
3. `atlasgeo skill validate` debe pasar sin errores. Si eres mantenedor: `atlasgeo skill sync-brain`.
</details>

<details>
<summary><b>Soporte para Linux o macOS</b></summary>

Es la contribución más útil ahora mismo. Empieza por ejecutar la suite en tu sistema, elige un fallo y arréglalo sin
cambiar el comportamiento en Windows. Las diferencias de sistema se concentran en pocas funciones auxiliares, no
repartidas por el código. Indica en el PR qué sistema y qué versión usaste.
</details>

<details>
<summary><b>Un cliente LLM nuevo</b></summary>

Se declara en `atlasgeo_ai/tools/clients.py` (`CLIENTS`): nombre, binarios a buscar, rutas de configuración y formato
(JSON, TOML o YAML). Añade una prueba con un `HOME` simulado.
</details>

## Qué incluir al reportar un fallo

Sistema operativo y versión de Python, salida de `atlasgeo doctor`, el comando o la tarea que fallaba y el fragmento
relevante de `~/.atlasgeo/logs/gateway.log` (sin rutas privadas ni claves).

## Licencia

Al contribuir aceptas que tu aporte se publique bajo la licencia [Apache 2.0](LICENSE) del proyecto.
