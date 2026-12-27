> **Español** | [English](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/README.md)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/logo-dark.svg">
    <img alt="AtlasGeo AI" src="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/logo-light.svg" width="420">
  </picture>
</p>


<p align="center">
  <b>Un gateway MCP que conecta a tu LLM con el software GIS y de teledetección.</b><br>
  Herramientas listas para usar, memoria que se reutiliza y el mínimo de tokens.
</p>

<p align="center">
  <a href="https://github.com/AtlasGeo-AI/AtlasGeo-AI/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/AtlasGeo-AI/AtlasGeo-AI/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="QGIS" src="https://img.shields.io/badge/QGIS-589632?logo=qgis&logoColor=white">
  <img alt="ArcGIS Pro" src="https://img.shields.io/badge/ArcGIS%20Pro-2C7AC3?logo=arcgis&logoColor=white">
  <img alt="PostGIS" src="https://img.shields.io/badge/PostGIS-336791?logo=postgresql&logoColor=white">
  <img alt="Supabase" src="https://img.shields.io/badge/Supabase-3FCF8E?logo=supabase&logoColor=white">
  <img alt="Google Earth Engine" src="https://img.shields.io/badge/Earth%20Engine-4285F4?logo=googleearth&logoColor=white">
  <img alt="PDAL" src="https://img.shields.io/badge/PDAL-LiDAR-2D7DD2">
  <img alt="MCP" src="https://img.shields.io/badge/protocol-MCP-6E56CF">
  <img alt="Plataforma: Windows" src="https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white">
  <img alt="Licencia Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-D22128">
  <img alt="PyPI version" src="https://img.shields.io/pypi/v/atlasgeo-ai">
  <img alt="uv" src="https://img.shields.io/badge/built%20with-uv-DE5FE9">
</p>

<p align="center">
  <a href="#inicio-rápido">Inicio rápido</a> ·
  <a href="#instalación">Instalación</a> ·
  <a href="#cómo-trabaja">Cómo trabaja</a> ·
  <a href="#seguridad-sandbox-y-límites">Seguridad</a> ·
  <a href="#software-compatible">Software</a> ·
  <a href="#bases-de-datos">Bases de datos</a> ·
  <a href="#tools-atlasgeo-ai">Tools</a> ·
  <a href="#workflows">Workflows</a> ·
  <a href="#comandos">Comandos</a>
</p>

> **Proyecto en desarrollo (v0.1.1).** AtlasGeo AI puede cometer errores o cambiar entre versiones.
> Revisa los resultados antes de usarlos y trabaja sobre copias de tus datos.

<p align="center"><img src="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/demo.gif" alt="AtlasGeo AI en acción" width="800px"></p>

El LLM **no programa** lo que ya existe: el gateway le ofrece más de 100 herramientas curadas y solo le deja escribir
código cuando ninguna sirve. Lo que aprende queda en un cerebro propio (un grafo de conocimiento) y se reutiliza.

## Inicio rápido

```bash
uv tool install atlasgeo-ai   # instala atlasgeo y atlasgeo-gateway
atlasgeo init                 # revisa tu equipo y conecta tus clientes LLM
atlasgeo ui                   # panel en http://127.0.0.1:8787
```

Abre tu cliente LLM y pídele una tarea: verá las herramientas de AtlasGeo. `atlasgeo doctor` te dice qué falta.
**QGIS:** instala el plugin **AtlasGeo AI** desde *Complementos → Administrar e instalar complementos*.

## Por qué AtlasGeo AI

| Sin AtlasGeo | Con AtlasGeo |
|---|---|
| El LLM reescribe el mismo script GIS en cada conversación. | Más de 100 herramientas curadas; programa solo cuando ninguna sirve. |
| Cada cliente LLM necesita su propia configuración de cada software. | Un gateway compartido: Claude, Codex, Cursor y otros usan los mismos backends. |
| Lo aprendido se pierde al cerrar el chat. | Un cerebro propio guarda lecciones, errores, tools y workflows, y los reutiliza. |
| Scripts generados sin control sobre qué tocan. | Sandbox con validación AST y workspaces obligatorios: nada se guarda fuera. |
| Gasto alto de tokens en contexto y código repetido. | Herramientas y memoria en vez de código: el mínimo de tokens. |

## Requisitos

| | Necesario | Opcional |
|---|---|---|
| **Sistema** | Windows 10/11 (completo) | Linux en progreso · macOS planeado |
| **Base** | Python 3.12+ y [uv](https://docs.astral.sh/uv/) | [Git](https://git-scm.com/install/wind), [Node.js](https://nodejs.org) (para Earth Engine) |
| **Software** | — | QGIS 4.0+, ArcGIS Pro 3.3+ (solo Windows), ENVI 5.6+, Metashape Pro 2.2+, PDAL, PostgreSQL/PostGIS, RustGIS 0.3+

| Cliente LLM | Estado |
|---|---|
| Claude (escritorio y Claude Code), Codex, opencode, Antigravity (IDE y CLI) | Probado |
| Cursor, Qwen, Cline, Copilot, Aider, Hermes | Detectado y configurable, **no probado** |

## Instalación

```bash
uv tool install atlasgeo-ai
atlasgeo init            # asistente por pasos (o `atlasgeo init --default` sin preguntas)
atlasgeo doctor          # diagnóstico de servidores, dependencias y binarios
```

`init` instala lo que detecta en tu equipo: SpatiaLite, el add-in de ArcGIS Pro, la extensión de ENVI y el puente de
Metashape. Lo que pide datos tuyos (PostGIS, Supabase, Earth Engine, colab) queda como pendiente con su comando.

| Pieza | Cómo se instala |
|---|---|
| **Plugin de QGIS** | Desde QGIS: *Complementos → Administrar e instalar → «AtlasGeo AI»*. Encuentra AtlasGeo solo. |
| **Add-in de ArcGIS Pro** | `atlasgeo arcgis install-addin` (también en `init`) |
| **Extensión de ENVI** | `atlasgeo envi install-extension` (también en `init`) |
| **Puente de Metashape** | `atlasgeo metashape install-bridge` (también en `init`) |
| **Plugin de RustGIS** | `atlasgeo rustgis install-plugin` |

**Extras** (no todos los necesitan):
> **Instalación del extra LiDAR con uv**
>
> Si instalaste AtlasGeo AI mediante `uv tool`, ejecuta en PowerShell
>
> ```powershell
> uv tool install --force "atlasgeo-ai[lidar]"
> ```
>
> Si ya tienes otros extras instalados, inclúyelos para conservarlos.
> Por ejemplo
>
> ```powershell
> uv tool install --force "atlasgeo-ai[lidar,lidar-pdal]"
> ```
>
> Reinicia AtlasGeo AI después de la instalación.

| Extra | Para qué | Comando |
|---|---|---|
| `lidar` | Nubes `.las`/`.laz` y ML en GPU NVIDIA (laspy, lazrs, xgboost) | `uv tool install --force "atlasgeo-ai[lidar]"` |
| `lidar-pdal` | API de Python de PDAL (necesita `libpdal` nativo) | `uv tool install --force "atlasgeo-ai[lidar-pdal]"` |

Rasters, geopandas, scikit-learn y STAC vienen incluidos. Con el extra `lidar`, la GPU NVIDIA se detecta sola. El
ejecutable `pdal` se busca en `ATLASGEO_PDAL_EXE`, el PATH, tu QGIS/OSGeo4W y conda.

**Desinstalar:** `atlasgeo uninstall` (quita AtlasGeo de los clientes LLM, cierra el gateway y desinstala). Tus datos en
`~/.atlasgeo` no se borran.

## Cómo trabaja

1. **Consulta primero.** Busca en el cerebro y en las herramientas si la tarea ya existe.
2. **Reutiliza.** Si hay una tool, un script o un workflow, lo ejecuta con tus parámetros.
3. **Busca el algoritmo**. Busca el algoritmo nativo del servidor MCP
3. **Crea solo si hace falta.** Escribe el código y lo valida en el sandbox.
4. **Se corrige.** Ante un fallo analiza el error y reintenta hasta 3 veces antes de reportarlo.
5. **Aprende.** El linaje queda en un registro; al cerebro van las lecciones y los errores, conectados a lo que tratan.

| Pieza | Qué es |
|---|---|
| **Workspace** | Carpeta de un proyecto. Cada sesión elige o crea uno antes de trabajar; los productos se guardan ahí (`outputs/`). |
| **Biblioteca global** | Carpetas de datos que sirven a cualquier workspace (DEM, imágenes, nubes, shp, csv, xlsx, scripts, etc). Solo lectura; no se copian. |
| **Cerebro** | Grafo con dos capas: **BASE** (skills y documentos del proyecto) y **APRENDIZAJE** (lo tuyo: lecciones, errores, referencias a tus tools y workflows). |
| **Sandbox** | El código del LLM se revisa antes de ejecutarse y corre con límites ([Seguridad](#seguridad-sandbox-y-límites)). |
| **Gateway** | Un daemon compartido: varias ventanas y clientes, un solo árbol de backends. |
| **Panel web** | Estado, flujo en vivo, cerebro, workspaces, bases, LiDAR, Earth Engine, Colab y workflows. Solo `127.0.0.1`. |

**Qué se guarda y dónde:**

| Lo que se repite | Dónde queda |
|---|---|
| Un proceso de QGIS, ArcGIS Pro, Metashape o RustGIS | **Tool** en la caja AtlasGeo-AI de su programa ([Tools](#tools-atlasgeo-ai)) |
| Un flujo de varios pasos | **Workflow** ([Workflows](#workflows)) |
| Un script de otro servidor | Solo si lo pides: en la **carpeta de scripts** de tu Biblioteca (*Biblioteca → Usar para scripts*), subcarpeta `<servidor>/` |
| Código de un solo uso | No se guarda; si dejó una lección, va al cerebro |

<details>
<summary><b>Tu perfil: <code>~/.atlasgeo</code></b></summary>

| Carpeta | Contenido |
|---|---|
| `.env`, `atlasgeo_config.json` | Rutas de programas, bases y conexiones registradas, ajustes de Earth Engine y Colab |
| `biblioteca/` | Registro de la biblioteca global (tus carpetas), modelos LiDAR, respaldos de bases |
| `binarios/` | `mod_spatialite` y el cliente JS de Earth Engine |
| `brain_learning/` | Tu cerebro de aprendizaje |
| `cache/` | Catálogos descargados (se pueden borrar) |
| `gateway/` | Estado en ejecución: daemon, puentes, sesiones |
| `logs/` | Un log por servidor y el linaje (`lineage.jsonl`) |
| `skills/`, `tools/`, `workflows/`, `workspace/` | Skills, tools por programa, registro de workflows y de workspaces |

</details>

## Seguridad: sandbox y límites

El LLM programa solo como último recurso, y lo que escribe pasa por controles antes de ejecutarse.

| Control | Qué hace |
|---|---|
| **Primero reutilizar** | El gateway rechaza `run_qgis_code`, `run_arcpy_code`, `run_idl_code`, `run_metashape_code`, `gee_run_code`, `colab_run_code` y `validate_script` si el LLM no buscó antes una tool, un script o un algoritmo nativo |
| **Revisión del código (AST)** | Antes de ejecutar, bloquea `eval`/`exec`, `os.system`, `subprocess`, importaciones dinámicas, `ctypes`, sockets (salvo que el script declare `# NETWORK: yes`) y borrados con rutas absolutas o `..`. Aplica a `validate_script`, scripts guardados, `run_qgis_code` y `run_arcpy_code` |
| **Sandbox** (`validate_script`) | Carpeta temporal propia, entorno sin credenciales ni rutas del repo, y se borra al terminar |
| **Límites** | Tiempo 60 s (máx. 300), CPU 60 s, RAM 512 MB y salida 500 KB; al pasarse, se cierra el proceso y sus hijos |
| **Tools probadas** | Una tool se guarda solo si funciona con datos de prueba (`test_parameters`); en Metashape la prueba abre tu `.psx` en solo lectura |
| **Workspaces** | Solo se escribe dentro de tus workspaces; nunca sobre los datos originales |
| **Bases globales** | Escribirlas exige tu autorización explícita y deja un respaldo antes |
| **Acciones destructivas** | Borrar, sobrescribir o cerrar programas pide confirmación |

> **Límite honesto:** el sandbox no aísla del sistema operativo. El código corre con tu usuario y podría leer archivos
> o usar la red; la revisión AST es una barrera de mejor esfuerzo, no un contenedor. Revisa el código antes de
> guardarlo como tool, y en especial el que importes de terceros (`atlasgeo tools import`).

Los límites se ajustan en el `.env`: `ATLASGEO_SANDBOX_TIMEOUT`, `ATLASGEO_SANDBOX_MAX_TIMEOUT`,
`ATLASGEO_SANDBOX_CPU_SECONDS`, `ATLASGEO_SANDBOX_MEM_MB`, `ATLASGEO_SANDBOX_MAX_OUTPUT_BYTES`.

## Software compatible

| Software | Qué hace | Modo |
|---|---|---|
| [**QGIS**](#qgis) | Processing, capas, simbología, etiquetas y layouts | En vivo (plugin) o sin ventana |
| [**ArcGIS Pro**](#arcgis-pro) | Cualquier herramienta de `arcpy`, simbología y layouts | En vivo (add-in) o sin ventana |
| [**ENVI / IDL**](#envi) | ~240 tareas nativas de teledetección | En vivo (extensión) o sin ventana |
| [**Metashape**](#agisoft-metashape) | Fotogrametría completa y toda la API | En vivo (puente) o sin ventana |
| [**Earth Engine**](#google-earth-engine) | Todo el catálogo de GEE, cálculo en la nube de Google | Nube |
| [**Colab**](#google-colab) | Python pesado en tu máquina gratuita de Colab | Nube |
| [**Catálogos STAC**](#catálogos-stac) | Buscar y descargar Sentinel, Landsat, HLS, MODIS, DEM | Sin cuenta |
| [**LiDAR**](#lidar) | Clasificación de nubes LAS/LAZ y MDT/DSM/CHM | Local (extra) |
| [**Bases de datos**](#bases-de-datos) | SpatiaLite, GeoPackage, Geodatabase, PostGIS, Supabase | Local o servidor |
| [**RustGIS**](#rustgis) | Trabaja en la ventana abierta de RustGIS | En vivo |

Cada servidor sigue el mismo patrón: **buscar → ver parámetros → ejecutar**, y el código propio solo como último
recurso. Los parámetros y lo que devuelve cada tool de procesamiento: [TOOLS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/TOOLS.md).

### QGIS

El plugin **AtlasGeo AI** abre un servidor local (`127.0.0.1`, con token) dentro de QGIS 3.22+ y QGIS 4+. Sin QGIS
abierto, AtlasGeo usa QGIS sin ventana.

| Tarea | Herramientas |
|---|---|
| Buscar y ejecutar algoritmos de Processing | `search_geoprocessing_tools` · `get_algorithm_details` · `run_processing` (en segundo plano: QGIS no se congela) |
| Cargar y leer datos | `load_layer_from_path` · `load_layers` · `load_postgis_layer` · `get_project_context` · `get_layer_features` · `get_raster_info` |
| Dar formato | `set_vector_symbology` · `set_raster_style` · `set_vector_labels` · `zoom_to_layer` |
| Mapa impreso | `create_qgis_layout` · `add_qgis_layout_item` · `add_qgis_map_grid` · `export_qgis_layout` · `export_map_image` |
| Guardar | `export_layers_to_gpkg` (varios vectores en un GeoPackage) · `save_project` · `remove_temporary_layers` |
| Modelos y tools | `qgis_run_model` (`.model3`) · `save_atlasgeo_tool` |
| Último recurso | `run_qgis_code` |

- **Pasos intermedios sin archivos:** las salidas `TEMPORARY_OUTPUT` quedan como capas temporales del proyecto y su id
  sirve de entrada al paso siguiente. Solo el producto final va a disco.
- **PostGIS sin exportar:** `load_postgis_layer` usa la conexión guardada en QGIS; la contraseña nunca sale de QGIS.
- En el plugin: atajo **Ctrl+Alt+K** (paleta de comandos), puerto y auto-inicio en el menú del botón.

### ArcGIS Pro

Solo Windows. Pro 3.3 o superior.

| | **Geoproceso con `arcpy`** | **Puente en vivo (add-in)** |
|---|---|---|
| Necesita | Pro instalado y con licencia (no abierto) | Pro **abierto** con el add-in *AtlasGeo AI Bridge* |
| Corre | En segundo plano, con el Python de tu Pro | Dentro de tu sesión: ves los cambios al instante |
| Para qué | Cualquier herramienta de geoprocesamiento | Capas, simbología, etiquetas, layouts, guardar |

| Tarea | Herramientas |
|---|---|
| Cualquier herramienta de `arcpy` | `list_arcpy_toolboxes` · `search_arcpy_tools` · `get_arcpy_tool_details` · `run_arcpy_tool` (reserva Spatial, 3D, Image Analyst) |
| Operaciones frecuentes | `buffer_features` · `clip_features` · `project_features` · `create_feature_class` · `copy_dataset` · `define_raster_projection` · `georeference_raster` |
| Proyectos `.aprx` | `list_map_layers` · `repair_data_sources` · `export_layout` (PDF, PNG, JPEG, TIFF) |
| Tu mapa abierto | `load_layers_in_arcgis` (encima del mapa base) · `set_layer_symbology` · `set_raster_symbology` · `set_layer_labels` · `zoom_to_layer_arcgis` |
| Mapa impreso | `create_arcgis_layout` · `add_map_surround` (leyenda, norte, escala) · `add_layout_text` · `add_map_grid` |
| Guardar y cerrar | `save_arcgis_project` · `close_arcgis_pro` (pide confirmación) · `export_layers_to_gpkg` |
| Modelos y tools | `arcgis_run_model` (`.atbx`/`.tbx`) · `save_atlasgeo_tool_arcgis` · `run_arcpy_code` (último recurso) |
| Diagnóstico | `health_check` · `ping_arcpy` · `arcgis_bridge_status` |

- Las etiquetas y textos llevan **halo blanco** por defecto (`halo_color`, `halo_size` o `halo=false`).
- Un `.gpkg` de destino que no existe se crea solo. Los shapefile no admiten enteros de 64 bits: usa `.gdb` o `.gpkg`.
- Sin el puente, `load_layers_in_arcgis` escribe un `.aprx` y lo abre en Pro.
- Borrar o sobrescribir pide confirmación, y solo se escribe en tus workspaces.

| Tu Pro | Add-in | Incluido |
|---|---|---|
| 3.3 o superior | `AtlasBridge_net8.esriAddinX` (.NET 8) | Sí |
| 3.1 – 3.2 | `AtlasBridge_net6.esriAddinX` (.NET 6) | No: se compila en un equipo con ese Pro |

`atlasgeo arcgis install-addin` elige el correcto. Tras instalarlo, **reinicia Pro**. Si `arcgis_bridge_status` dice
*desactualizado*, reinstálalo.

### ENVI

Usa el catálogo nativo de tareas de ENVI (`ENVITask`), leído de tu instalación sin abrir ENVI (240 tareas en 5.6).

| | **Tu ENVI** | **Abierto por AtlasGeo** | **Sin ventana** |
|---|---|---|---|
| Cuándo | ENVI abierto con la extensión *AtlasGeo Bridge* | No hay ENVI abierto | `ENVI_PERSISTENT=0` en el `.env` |
| Cómo se ve | En tu ventana | ENVI sin IDL Workbench | Un ENVI por llamada |
| Cerrar | AtlasGeo nunca lo cierra | `envi_close_session` | Solo |

| Herramienta | Qué hace |
|---|---|
| `envi_check` | Versión, tareas clave (FLAASH, QUAC, DOS), sesión y extensión. Llámala primero. |
| `search_envi_tasks` · `get_envi_task_details` · `run_envi_task` | Buscar (mejor en inglés), ver parámetros y ejecutar |
| `envi_display` | Abre rasters en la vista de ENVI |
| `envi_run_model` | Ejecuta un modelo de ENVI Modeler (`.model`) |
| `prepare_landsat_for_envi` | Copia del MTL de Landsat 9 como Landsat 8, para ENVI que no lo reconoce |
| `run_idl_code` | IDL libre (último recurso) |
| `envi_open_session` · `envi_close_session` | Abre o cierra la sesión de AtlasGeo |

- **Salidas seguras:** sin ruta van a `envi_outputs/` junto a la entrada; nunca sobrescribe sin `overwrite=true` ni
  escribe sobre una entrada.
- **FLAASH no existe como tarea en ENVI 5.6:** usa QUAC o DOS.
- **Un pedido a la vez:** mientras corre una tarea, ENVI no responde. Si supera el `timeout`, AtlasGeo no lo mata.
- **`run_idl_code`, una sentencia por línea** (ENVI corre en modo runtime). Bloques en una línea:
  `if n gt 0 then begin & a = 1 & endif`.
- **Landsat Collection 2 en ENVI 5.6.0:** no abre su MTL. Usa `BuildBandStack` + `ApplyGainOffset` con los coeficientes
  del MTL, o edita una copia del MTL (`GROUP = LANDSAT_METADATA_FILE` → `END_GROUP =L1_METADATA_FILE`).
- **Paletas:** para índices con colores y leyenda usa la tarea `ColorSliceClassification`.
- **La extensión** añade *AtlasGeo Bridge (conectar/desconectar)* al menú de extensiones. Si AtlasGeo abre ENVI y falta,
  la instala antes. `bridge_alive: False` con ENVI cerrado es normal.

| ENVI | Estado |
|---|---|
| 5.6 (IDL 8.8) | **Probado** |
| 5.7, 6.x | Debería funcionar (el `.sav` es compatible hacia adelante); no probado |
| 5.5 o anterior | Recompila la extensión: `python atlasgeo_ai/builtin_mcps/envi/bridge/build.py` |
| ENVI Classic | No compatible |

Variables opcionales del `.env`: `ENVI_HOME`, `ENVI_IDL_EXE`, `ENVI_TASK_DIRS`, `ENVI_USER_EXTENSIONS_DIR`,
`ENVI_PERSISTENT=0`.

### Agisoft Metashape

Metashape Pro completo y toda su API. Se detecta en `Program Files\Agisoft\Metashape*` (o `METASHAPE_EXE`). Probado
con 2.2.1.

| | **Tu ventana** | **Sin ventana** |
|---|---|---|
| Cuándo | Metashape abierto con el puente *AtlasGeo Bridge* | Sin ventana conectada, o si lo pides (`target`) |
| Seguridad | Nunca descarta cambios ni cierra tu ventana | No toca tu ventana |

| Tarea | Herramientas |
|---|---|
| Diagnóstico y sesión | `metashape_check` · `metashape_open_session` · `list_photos` |
| Proyectos | `metashape_project_info` · `metashape_open_project` · `metashape_create_project` · `metashape_import_raster` |
| Procesar | `metashape_run_stage` (add_photos, align, optimize, depth_maps, point_cloud, mesh, texture, tiled_model, dem, orthomosaic, classify_ground, export) · `process_photos` (todo de una vez) |
| Jobs largos | `get_job_status` · `list_jobs` · `cancel_job` |
| Tus workflows | `metashape_run_workflow` (el `.xml` de tu *Batch Process*, tal cual, retomable) |
| Puntos de control | `metashape_import_markers` · `metashape_detect_markers` · `metashape_quality` (RMSE de control y chequeo) |
| Multiespectral | `metashape_calibrate_reflectance` · `metashape_export_index` · `metashape_export_bands` |
| Toda la API | `search_metashape_api` · `get_metashape_api_details` · `call_metashape_method` · `run_metashape_code` |
| Tools | `save_atlasgeo_tool_metashape` · `run_metashape_tool` |

**Coordenadas y alturas** (*Workspaces → Configuración → Fotogrametría*):

| Opción | Cuándo |
|---|---|
| **Solo UTM** (por defecto) | Las alturas quedan como vienen en las fotos |
| **UTM + EGM2008** | Tus fotos traen altura **elipsoidal** y necesitas cotas sobre el nivel del mar |
| **Calibración fija** | Vuelos solo nadir sin puntos de control: evita que la focal aplaste el DEM |

- Las cámaras se convierten a UTM al cargarlas: el `crs_epsg` que pidas → el CRS del chunk → la zona UTM del workspace.
- Si tu dron ya da altura sobre el nivel del mar, usa *Solo UTM*: con EGM2008 se corregiría dos veces.
- EGM2008 va en `C:\Program Files\Agisoft\Metashape Pro\geoids\` (descarga en agisoft.com → *Geoids*).
- **GCP:** AtlasGeo importa el CSV y detecta las dianas codificadas de Agisoft; las dianas comunes las ubicas **tú** en
  4–6 fotos por punto. Con RTK fijo no hacen falta GCP, pero conviene dejar 2–3 de chequeo.
- **Deriva de la focal:** si supera 25 % respecto del EXIF en un workflow, el paso falla sin guardar y pide calibración fija.
- Para importar rasters el proyecto debe estar guardado (`.psx`).
- Al terminar un workflow quedan junto al `.psx` el reporte PDF de Metashape y el resumen de AtlasGeo.

### Google Earth Engine

Todo el cálculo corre en Google; a tu equipo solo llega el **resultado final**.

| Tarea | Herramientas |
|---|---|
| Estado y catálogo | `gee_status` · `gee_catalog` (ficha de cada colección: bandas, escala, calidad) · `gee_search` |
| Analizar | `gee_run_code` (código del LLM o un script de tu Code Editor) |
| Ver antes de bajar | `gee_preview` (capa temporal en el visor del panel) |
| Exportar | `gee_export` (tif, COG, shp, GeoJSON, CSV, KML, GeoPackage… al workspace, Drive, Cloud Storage o asset) · `gee_task_status` · `gee_download_export` · `gee_validate_output` |
| Assets | `gee_list_assets` · `gee_upload_asset` · `gee_delete_asset` (irreversible, se aprueba uno a uno) |
| Scripts del Code Editor | `gee_list_code_editor_scripts` · `gee_push_script` · `gee_move_script` · `gee_delete_script` · `gee_follow_repo` |

- **Recorta al AOI dentro de GEE** y reproyecta a WGS84, al UTM del workspace o al EPSG que pidas.
- **Máscara de nubes** de cualquier sensor con su banda de calidad (o Cloud Score+ en Sentinel-2).
- **Nodata explícito:** `-9999` fuera del AOI y bajo nubes, nunca ceros falsos.
- **Sin análisis de fábrica:** índices, compuestos y clasificaciones se escriben en el script y se reutilizan desde ahí.
- **Estándar de un script:** `var aoi = AOI;`, lo variable en `PARAMS` (fechas, nubes, `scale`) y el resultado en
  `EXPORT` (`var EXPORT = {ndvi: ndvi};`).
- **Descarga directa** hasta 48 MiB por archivo; si no cabe, sigue por Drive en `Mi unidad/AtlasGeo-AI/GEE/<nombre>/`.
- **Vista previa:** teselas temporales de Google (caducan en horas), con la simbología del `Map.addLayer`. El inspector
  (ⓘ) da el valor de cada capa en un punto. No se descarga nada.
- **Subir un GeoTIFF como asset** necesita un *bucket* de Cloud Storage tuyo; los vectores no.

| En el editor del panel | Qué hace |
|---|---|
| **Run** | Corre el script sobre el área del workspace y muestra cada `EXPORT` en el mapa (no descarga) |
| **Descargar** | Corre y baja cada `EXPORT` a `<workspace>/outputs/gee/` |
| **Exportar** | Corre y exporta cada `EXPORT` a tu Google Drive |
| **Guardar** | Guarda en tu repositorio del Code Editor (`repo/carpeta/nombre`) |

**Conectar:** *Datos → Earth Engine → Conexión → Conectar con Google* (o `atlasgeo gee login`), luego tu proyecto de
Google Cloud (`atlasgeo gee project <id>` y `atlasgeo gee verify`). El código de Earth Engine se escribe en **JavaScript**
(como en el Code Editor): necesita [Node.js](https://nodejs.org) y `atlasgeo gee install-js` (o el botón *Instalar cliente JS*).
Repositorios del Code Editor y tools de JS: [COMMANDS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/COMMANDS.md#google-earth-engine-gee).

### Google Colab

Python en **tu** máquina de Colab (basta la cuenta gratuita): análisis espacial, estadística, modelos y Earth Engine
en Python.

| Qué | Cómo |
|---|---|
| **Una máquina compartida** | Tú (panel), el LLM y los workflows usan el mismo kernel; las variables siguen vivas |
| **Salidas como en Colab** | Texto, errores, gráficos, tablas y mapas en *Teledetección → Colab* |
| **Celdas de texto** | Markdown entre el código, para que el cuaderno se lea como informe |
| **Archivos de la máquina** | Navega, sube entradas y baja productos a `outputs/colab` sin sobrescribir |
| **CPU, GPU o TPU** | Según tu cuenta; el LLM usa CPU salvo que le permitas más |
| **Apagado automático** | Tras 30 min sin uso (configurable) y al cerrar el panel |
| **Tus datos al kernel** | «＋ Capa»: de tus bases (solo el subconjunto que filtras), un workspace o la biblioteca, ya en el UTM del workspace |
| **De vuelta a tu SIG** | «Capas» baja una capa a `outputs/colab` y la abre en QGIS o ArcGIS Pro |
| **Avisos geoespaciales** | CRS distintos, capa sin CRS, medidas en grados o geometrías inválidas |
| **Informe técnico** | HTML con texto, código, resultados y linaje, listo para PDF |
| **De cuaderno a tool** | Las celdas que funcionaron, como tool con `PARAMS` en `~/.atlasgeo/tools/colab` |
| **Earth Engine listo** | Cada kernel trae `ee` inicializado con tu proyecto |

**Drive** (`Mi unidad/AtlasGeo-AI/colab`): lo que guardas ahí sobrevive al apagado.

| Acción | Qué hace |
|---|---|
| ↥ | Copia un archivo o carpeta de Drive a la máquina |
| ⬇ | Lo baja al workspace |
| 👁 | Oculta una carpeta en AtlasGeo (en Drive no cambia nada) |
| Cuadernos `.ipynb` | Se guardan con sus salidas; **Nuevo**, **Abrir de Drive** o abrir en Colab web |

AtlasGeo solo ve lo que él guardó en esa carpeta y nunca sobrescribe tus originales.

**Conectar:** *Sistema → Configuración → Google Colab → Conectar con Google* (sesión distinta a la de Earth Engine),
habilita las APIs de Colab y Drive, y en *Teledetección → Colab* pulsa **Conectar**. Los widgets se ven y se manejan,
pero no ejecutan callbacks de Python.

**Herramientas:** `colab_status` · `colab_connect` · `colab_run_code` · `colab_files` · `colab_upload` ·
`colab_download` · `colab_drive_list` · `colab_drive_save` · `colab_drive_load` · `colab_drive_download` ·
`colab_send_layer` · `colab_layers` · `colab_get_layer` · `colab_report` · `colab_save_script` · `colab_scripts` ·
`colab_remove_script` · `colab_run_script` · `colab_interrupt` · `colab_restart` · `colab_stop`.

### Catálogos STAC

Busca, descarga y prepara imágenes de catálogos públicos **sin cuenta**. Lee solo la ventana de tu área (COG). Los
índices los calcula tu GIS con la skill `teledeteccion-optica-preproceso-indices`.

| Sensor | earth-search (AWS) | Planetary Computer |
|---|---|---|
| Sentinel-2 L2A · L1C | ✔ · ✔ (L1C: bucket de pago) | ✔ L2A |
| Landsat 8/9 C2 L2 · L1 | ✔ L2 (bucket de pago) | ✔ L2 · L1 |
| Sentinel-1 GRD · RTC | ✔ GRD (bucket de pago) | ✔ GRD · RTC |
| HLS L30 · S30 | — | ✔ |
| MODIS | — | ✔ |
| DEM (Copernicus, NASADEM, ALOS) | ✔ | ✔ |

| Herramienta | Qué hace |
|---|---|
| `list_stac_collections` · `search_stac` | Colecciones y escenas por zona, fechas y nubes (indica si cubre tu área) |
| `download_assets` | Bandas recortadas al bbox, en paralelo y con la misma grilla |
| `download_scene` | Escena completa con metadatos (MTL, SAFE) para calibrar en ENVI |
| `apply_cloud_mask` | SCL (Sentinel-2), QA_PIXEL (Landsat), Fmask (HLS) |
| `merge_rasters` · `clip_raster` | Mosaico (reproyecta si cambia la zona UTM) y recorte |

Acepta la URL de **cualquier catálogo STAC**. Para análisis usa productos de nivel 2 (L2A, C2 L2, RTC, HLS).

### LiDAR

Clasifica nubes de dron o avión y genera **MDT, DSM y CHM**. Extra: `uv tool install --force "atlasgeo-ai[lidar]"`.

| Herramienta | Qué hace |
|---|---|
| `las_info` · `point_density` · `las_preview` | Puntos, CRS, clases, densidad y vista 3D |
| `classify_ground` (smrf, pmf, csf) · `classify_noise` · `classify_vegetation` | Clasificación clásica |
| `classify_ml` · `train_lidar_model` · `list_lidar_models` | Machine learning (GPU NVIDIA si la hay) |
| `generate_dem` · `canopy_height_model` | MDT/DSM por TIN y CHM |
| `filter_points` · `clip_points` | Filtrar y recortar |

| Método | Cómo | Úsalo para |
|---|---|---|
| **Calibrado** | Perfila el terreno, prueba varias configuraciones de SMRF y CSF y elige la mejor por validación cruzada | El **MDT** (suelo sin puntos de control) |
| **Machine learning** | Gradient boosting con ~30 rasgos por punto; modo auto o con un modelo entrenado | Clasificar rápido nubes parecidas a las de entrenamiento |

| Opción de nube | A favor | En contra |
|---|---|---|
| **Adelgazada** (por defecto) | Rápida, poca RAM | Facetas a resoluciones finas |
| **Completa** | Mejor MDT | Lenta y más RAM |
| **Por teselas** (~500 m) | RAM acotada con cualquier nube | Diferencias mínimas en los bordes |

- En el panel (pestaña LiDAR) dibujas **zonas** y se procesan una a una; todo se guarda directo en el workspace, sin
  sobrescribir. Antes comprueba disco y RAM.
- La **resolución del MDT** debe ser igual o mayor que la separación media de los puntos de suelo (se informa al terminar).
- **Límites:** no clasifica agua; edificios es una aproximación geométrica; bajo vegetación muy densa el suelo es
  interpolado; la nube debe estar en un CRS proyectado en metros.
- Un modelo ML rinde bien solo con nubes del **mismo tipo de sensor y densidad**; para el MDT usa el suelo *Calibrado*.
- Completa las **clases ASPRS**: ruido (7), edificios (6), vegetación baja/media/alta (3/4/5) y sin clasificar (1).
- Un MDT con la nube entera se detiene si estima más del 80 % de la RAM libre: usa teselas.

### RustGIS

Trabaja en la ventana abierta de RustGIS (MCP Relay activo, Ctrl+K). `atlasgeo install rustgis` registra
`rustgis-cli` y `atlasgeo rustgis install-plugin` añade el plugin AtlasGeo-AI a su caja de herramientas.
Herramientas: las de RustGIS con prefijo `rustgis_` (las que ofrece su MCP Relay) · `run_rustgis_tool` ·
`save_atlasgeo_tool_rustgis`.

## Bases de datos

> Guarda, consulta y mueve capas entre archivos, tu PostgreSQL y la nube **sin que las filas pasen por el LLM**.

| Motor | Para qué | Cómo se conecta |
|---|---|---|
| **SpatiaLite / GeoPackage** (`.sqlite`, `.gpkg`) | Un archivo es tu base | *Datos → Local* o `atlasgeo spatialite add` |
| **Geodatabase** (`.gdb`) | Tus datos de ESRI, **solo lectura**, leídos directo con GDAL (sin copias) | *Datos → Local* o `atlasgeo spatialite add` |
| **PostGIS** | Mucho volumen o varios usuarios | *Datos → Remoto* o `atlasgeo postgis add` |
| **Supabase** | PostGIS en la nube | *Datos → Remoto → Supabase* |

| Tarea | Herramientas |
|---|---|
| Archivos (SpatiaLite, GeoPackage, `.gdb`) | `spatial_db_list` · `spatial_db_schema` · `spatial_db_query` (con `attach` para cruzar bases) · `spatial_db_extent` · `spatial_db_create_index` · `spatial_db_write` |
| PostGIS y Supabase | `postgis_conn_list` · `postgis_conn_schema` · `postgis_conn_query` · `enable_extension` |
| Servidor PostGIS por `.env` | `execute_read_query` · `execute_write_query` · `spatial_join` · `spatial_buffer_search` · `find_nearest_neighbors` · `cluster_points_dbscan` · `validate_and_fix_geometries` · `reproject_geometry_column` · `create_spatial_index` … |
| Entre bases y workspaces | `db_migrate` · `db_extract_layer` · `db_create` · `db_save_layers` |
| Antes de operar | `geometry_preflight` (geometrías inválidas e índices del subconjunto) |

- **Migra en cualquier dirección** (archivo ⇄ servidor ⇄ GeoPackage). Primero ves el plan; no se escribe nada sin tu
  confirmación: `atlasgeo migrate campo supabase --ejecutar`.
- **Bases globales:** viven donde quieras (no dentro de un workspace) y son de solo lectura para el LLM; escribirlas
  exige tu autorización y deja un respaldo.
- **Las contraseñas no llegan al LLM:** solo conoce el nombre de la conexión.
- **Extensiones de PostGIS** (raster, topología, 3D, pgRouting, H3): *Datos → Remoto → Extensiones* o
  `atlasgeo postgis extensions`.
- Una `.gdb` no se puede escribir ni cruzar con otra base en la misma consulta: migra la capa a un GeoPackage.
- **Supabase para el LLM** (opcional): `atlasgeo supabase connect --project-ref <ID>` (solo lectura salvo
  `--allow-write`) o el MCP oficial con `atlasgeo mcp connect`. Usa una sola vía.

## Tools AtlasGeo-AI

> Un proceso que se repite, guardado con sus parámetros en la caja **AtlasGeo-AI** de su programa. La próxima vez se
> ejecuta sin volver a programar.

| Programa | Dónde la ves | Cómo se ejecuta |
|---|---|---|
| QGIS | *Caja de herramientas → AtlasGeo-AI* | `run_processing('atlasgeoai:<nombre>')` |
| ArcGIS Pro | *Catálogo → AtlasGeo-AI.pyt* | `run_arcpy_tool(toolbox='atlasgeoai', tool_name='<nombre>')` |
| Metashape | Menú *AtlasGeo-AI → Tools* | `run_metashape_tool(tool='<nombre>')` |
| RustGIS | *Plugins → AtlasGeo-AI* | `run_rustgis_tool(tool='<nombre>')` |
| Colab | Pestaña Colab | `colab_run_script(script_id='<nombre>')` |

- **Antes de guardarse se prueba** con datos de prueba; si falla, no se instala.

**Ficha obligatoria.** Cada tool declara en su código quién es y qué hace. AtlasGeo la lee **sin ejecutar** el código
y el cerebro la compara con tu pedido para decidir si la reutiliza:

| Campo | QGIS | ArcGIS Pro | Metashape | RustGIS | Earth Engine | Colab |
|---|---|---|---|---|---|---|
| **Nombre** (= `script_id`) | `name()` | nombre de la clase | nombre de la clase | nombre de la clase | ruta `repo/carpeta/nombre` | al guardarla |
| **Nombre visible** | `displayName()` | `self.label` | `label` | `label` | — | — |
| **Descripción breve** | `shortHelpString()` | `self.description` | `description` | `description` | 1.ª línea `// ...` | `--description` al guardarla |
| **Tags** | `tags()` | `self.tags` | `tags` | `tags` | línea `// tags: ...` | — |
| **Parámetros** | `addParameter(...)` en `initAlgorithm` | `arcpy.Parameter(name=...)` en `getParameterInfo` | lista `parameters` (`type`) | lista `parameters` (`kind`) | `PARAMS` | `PARAMS` |
| **Versión** (opcional) | `VERSION` | `self.version` | `version` | `version` | — | — |
| **Grupo** (opcional) | `group()` + `groupId()` | `self.group` | `group` | no admite | carpeta del repo | — |

- **Descripción:** qué hace, en una o dos frases. **Tags:** la operación y sus sinónimos (`polígono`, `entidad`; `bbox`,
  `rectángulo envolvente`), sin capas, lugares ni valores. **Cada parámetro** lleva su descripción («Capa de polígonos»).
- El cerebro reutiliza una tool si cubre el **75 %** de la tarea y la muestra como parecida desde el **60 %**.
- **Lo que escribes manda:** la descripción y los tags que edites a mano no se reescriben al corregir la tool. Sin
  tags, AtlasGeo deduce los algoritmos que llama.
- Plantillas: `atlasgeo_tool_template`, `atlasgeo_tool_template_arcgis`, `atlasgeo_tool_template_metashape`,
  `atlasgeo_tool_template_rustgis`.
- Se importan, consultan y quitan en *Sistema → Tools AtlasGeo-AI* o con `atlasgeo tools`.

**Scripts de otros servidores** (ENVI, LiDAR, STAC…), cuando pides guardarlos: llevan esta cabecera de contrato.

```python
# ==============================================================================
# SCRIPT_ID: ndvi_desde_bandas
# DESCRIPTION: Calcula el NDVI a partir de las bandas roja e infrarroja de un raster.
# INPUTS: {"raster": "str ruta del raster multibanda", "banda_roja": "int", "banda_nir": "int"}
# OUTPUTS: {"ndvi": "str ruta del GeoTIFF resultante"}
# DEPENDENCIES: [rasterio, numpy]
# EPSG_TARGET: el del raster de entrada
# ==============================================================================
```

### Estructura de una tool

Todo lo que cambia entre usos es un **parámetro**: nada de rutas, fechas ni nombres de capas escritos en el código.
Cada programa tiene su forma:

<details>
<summary><b>QGIS</b>: una clase <code>QgsProcessingAlgorithm</code></summary>

```python
from qgis.core import (QgsFeatureSink, QgsProcessing, QgsProcessingAlgorithm,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource)


class CopiarEntidades(QgsProcessingAlgorithm):
    VERSION = "1.0"                      # opcional
    INPUT, OUTPUT = "INPUT", "OUTPUT"

    def name(self):            return "copiar_entidades"          # = script_id; id: atlasgeoai:copiar_entidades
    def displayName(self):     return "Copiar entidades"
    def group(self):           return "Vectores"                  # opcional (con groupId)
    def groupId(self):         return "vectores"
    def shortHelpString(self): return "Copia las entidades de una capa vectorial a una capa nueva."
    def tags(self):            return ["copiar", "duplicar", "entidades", "vector"]
    def createInstance(self):  return CopiarEntidades()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Capa de entrada", [QgsProcessing.SourceType.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterFeatureSink(self.OUTPUT, "Resultado"))

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        sink, dest_id = self.parameterAsSink(parameters, self.OUTPUT, context, source.fields(),
                                             source.wkbType(), source.sourceCrs())
        for feature in source.getFeatures():
            if feedback.isCanceled():
                break
            sink.addFeature(feature, QgsFeatureSink.Flag.FastInsert)
        return {self.OUTPUT: dest_id}
```

Se ejecuta con `run_processing(algorithm='atlasgeoai:copiar_entidades', parameter={...})`.
</details>

<details>
<summary><b>ArcGIS Pro</b>: una clase de caja de Python (<code>getParameterInfo</code> + <code>execute</code>)</summary>

```python
import arcpy


class copiar_entidades(object):                # la clase se llama como la tool
    def __init__(self):
        self.label = "Copiar entidades"
        self.group = "Vectores"                  # opcional
        self.description = "Copia las entidades de una capa a una clase de entidad nueva."
        self.tags = ["copiar", "duplicar", "entidades"]
        self.version = "1.0"                     # opcional
        self.canRunInBackground = False

    def getParameterInfo(self):
        entrada = arcpy.Parameter(name="in_features", displayName="Capa de entrada", datatype="GPFeatureLayer",
                                  parameterType="Required", direction="Input")
        salida = arcpy.Parameter(name="out_features", displayName="Resultado", datatype="DEFeatureClass",
                                 parameterType="Required", direction="Output")
        return [entrada, salida]

    def execute(self, parameters, messages):
        in_features, out_features = (p.valueAsText for p in parameters)
        arcpy.management.CopyFeatures(in_features, out_features)
        arcpy.AddMessage("Listo")
```

Se ejecuta con `run_arcpy_tool(toolbox='atlasgeoai', tool_name='copiar_entidades', params={...})`.
</details>

<details>
<summary><b>Metashape</b>: <code>parameters</code> + <code>execute(self, ctx, params)</code></summary>

```python
class revisar_alineacion(object):
    label = "Revisar alineación"
    group = "Calidad"                          # opcional: submenú AtlasGeo-AI > Tools > Calidad
    description = "Indica si el chunk tiene suficientes cámaras alineadas."
    tags = ["alineacion", "camaras", "calidad"]
    version = "1.0"                            # opcional
    writes = False                             # True si modifica el proyecto (solo entonces se guarda)
    parameters = [
        {"name": "min_pct", "type": "float", "default": 80.0,
         "description": "Porcentaje mínimo de cámaras alineadas."},
    ]

    def execute(self, ctx, params):            # ctx.Metashape, ctx.doc, ctx.chunk, ctx.progress(pct)
        cams = list(ctx.chunk.cameras)
        ok = [c for c in cams if c.transform is not None]
        pct = 100.0 * len(ok) / len(cams) if cams else 0.0
        return {"aligned_pct": round(pct, 1), "ok": pct >= params["min_pct"]}
```

Tipos de parámetro: `str`, `path`, `int`, `float`, `bool`. Se ejecuta con `run_metashape_tool(tool='revisar_alineacion', params={...})`.
</details>

<details>
<summary><b>RustGIS</b>: <code>parameters</code> con <code>kind</code> + <code>execute(self, ctx, params)</code></summary>

```python
class contar_por_campo:
    label = "Contar por campo"
    description = "Cuenta las entidades de una capa por los valores de un campo."
    tags = ["contar", "agrupar", "campo"]
    parameters = [
        {"name": "capa", "kind": "vectorLayer", "label": "Capa", "description": "Capa a resumir"},
        {"name": "campo", "kind": "field", "label": "Campo", "description": "Campo para agrupar"},
    ]

    def execute(self, ctx, params):            # ctx.features(nombre) da GeoJSON en EPSG:4326
        conteo = {}
        for f in ctx.features(params["capa"]):
            clave = (f.get("properties") or {}).get(params["campo"])
            conteo[clave] = conteo.get(clave, 0) + 1
        return {"messages": [f"{k}: {n}" for k, n in sorted(conteo.items(), key=str)]}
```

`kind`: `layer`, `vectorLayer`, `polygonLayer`, `pointLayer`, `field`, `numericField`, `number`, `text`, `choice`,
`bool`, `file`. Solo biblioteca estándar de Python.
</details>

<details>
<summary><b>Earth Engine</b>: un análisis (<code>AOI</code> · <code>PARAMS</code> · <code>EXPORT</code>) y una tool (<code>exports.</code>)</summary>

Un **análisis** vive en tu repositorio del Code Editor. AtlasGeo le pone el área (`AOI`) y los `PARAMS`:

```javascript
// NDVI medio del periodo sobre el área
// tags: ndvi, vegetacion, indice
var PARAMS = (typeof PARAMS !== 'undefined') ? PARAMS : {"date_start": "2024-01-01", "date_end": "2024-03-31", "cloud_max": 20, "scale": 10};
var aoi = AOI;                                 // en el Code Editor cámbiala por tu geometría

var nubes = require('users/<usuario>/AtlasGeo-AI:preproceso/nubes');
var img = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(aoi).filterDate(PARAMS.date_start, PARAMS.date_end)
  .map(nubes.sentinel2.preparar).median().clip(aoi);
var ndvi = img.normalizedDifference(['nir', 'red']).rename('ndvi');

Map.addLayer(ndvi, {min: 0, max: 1, palette: ['brown', 'yellow', 'green']}, 'NDVI');   // solo simbología
var EXPORT = {ndvi: ndvi};                     // lo que AtlasGeo muestra, descarga o exporta
```

Una **tool** es un módulo con `exports.` (y sin `EXPORT`) en el repositorio `AtlasGeo-AI`, que los análisis importan
con `require`:

```javascript
// Quita nubes y sombras de Sentinel-2 con la banda SCL
// tags: nubes, mascara, sentinel-2
exports.preparar = function (img) {
  var scl = img.select('SCL');
  var limpio = scl.neq(3).and(scl.neq(8)).and(scl.neq(9)).and(scl.neq(10));
  return img.updateMask(limpio).divide(10000);
};
```
</details>

<details>
<summary><b>Colab</b>: un diccionario literal <code>PARAMS</code></summary>

```python
PARAMS = {"capa": "parcelas", "distancia_m": 50}      # lo que cambia entre corridas

gdf = globals()[PARAMS["capa"]]                         # una capa enviada con «＋ Capa»
zona = gdf.to_crs(gdf.estimate_utm_crs()).buffer(PARAMS["distancia_m"])
print(f"Área total: {zona.area.sum() / 10_000:.1f} ha")
```

Se guarda desde las celdas que funcionaron y se ejecuta con `colab_run_script(script_id='...', params={...})`,
cambiando solo los valores indicados de `PARAMS`.
</details>

## Workflows - Fase experimental

> Lo que ya te salió bien, repetido siempre igual y **sin gastar tokens**: AtlasGeo ejecuta la receta paso a paso.

| Clase | Qué es | Dónde se crea |
|---|---|---|
| **Del programa** | *Batch Process* de Metashape (`.xml`), modelo de QGIS (`.model3`), caja de ArcGIS Pro (`.atbx`/`.tbx`), modelo de ENVI (`.model`) | En ese programa |
| **Receta de AtlasGeo** (`.atlas.json`) | Encadena herramientas de **uno o varios programas** | La arma el LLM, la dibujas en la pestaña **Workflows** o la escribes |

- **Créala** pidiéndosela al LLM o en el editor visual: cajas por programa y control de flujo (Switch, AND/OR, For,
  Notify, Stop, Timer, Script).
- **Ejecútala** con **▶ Ejecutar** o desde el chat. Corre en el gateway; las ramas de programas distintos van en paralelo.
- **Si falla un paso**, se retoma desde ahí reutilizando lo que ya salió bien.
- **Procesos largos:** el modo vigilante (cero tokens) despierta al LLM solo ante un error, un atasco o al terminar.

Guía completa (editor, referencias `${...}`, cajas, formato y ejemplos): [WORKFLOWS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/docs/i18n/es/WORKFLOWS.es.md).

## Arquitectura

```text
  Claude · Codex · Cursor · Gemini · opencode · Antigravity · …        (tu cliente LLM)
                          │   MCP (stdio)
                   atlasgeo-gateway   ← un daemon compartido: varias ventanas, un solo árbol de backends
                          │
   ┌──────────┬───────────┼──────────┬───────────┬────────────┐
  QGIS   ArcGIS Pro    ENVI      LiDAR      PostGIS     Metashape · Earth Engine · Colab · STAC · RustGIS
```

```text
atlasgeo_ai/
  gateway/        servidor MCP, daemon compartido, router y herramientas locales
  builtin_mcps/   qgis · arcgispro · envi · metashape · gee · colab · remote_sensing · lidar · postgis · rustgis
  brain/          cerebro (grafo JSONL), búsqueda e ingesta
  executor/       sandbox, inspector AST y guard SQL
  tools/          instalador, clientes LLM, configuración, workspaces, workflows
  views/          cli/ (atlasgeo) y webui/ (FastAPI + JS sin framework)
  paths.py        única fuente de las rutas del perfil
```

## Comandos

`atlasgeo <comando> --help` muestra las opciones. Referencia completa: [COMMANDS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/COMMANDS.md).

| Grupo | Comandos principales |
|---|---|
| Instalación | `init` · `doctor` · `detect` · `setup` · `install` · `uninstall` |
| Gateway y panel | `ui` · `gateway status\|start\|stop\|restart\|reload` |
| Workspaces | `workspace create\|add\|list\|rescan\|config\|remove` · `biblioteca` (también `biblioteca scripts`) · `vigilante` · `confirmacion` |
| Datos | `spatialite` · `postgis` · `migrate` · `preflight` · `supabase` · `mcp` |
| Nube | `gee` · `colab` |
| Escritorio | `arcgis` · `envi` · `metashape` · `rustgis` · `lidar` |
| Conocimiento | `memory` · `brains` · `skill` · `ingest` · `experts` · `capabilities` |
| Reutilización | `tools` · `workflow` |

## Contribuir

Lee [CONTRIBUTING.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/docs/i18n/es/CONTRIBUTING.es.md): cómo funciona por dentro, cómo preparar el entorno y cómo añadir
herramientas, skills y soporte para otros sistemas.

```bash
git clone https://github.com/AtlasGeo-AI/AtlasGeo-AI && cd AtlasGeo-AI
uv sync --extra dev                  # añade --extra lidar … según lo que toques
uv run pytest -q -p no:cacheprovider # suite completa (~5 min)
uv run ruff check atlasgeo_ai        # lint
```

Los cambios para Linux y macOS son bienvenidos (el CI corre en Windows). Lo aprendido va al cerebro de aprendizaje;
el BASE solo recibe skills y documentos.

## Licencia

AtlasGeo AI: [Apache 2.0](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/LICENSE). El plugin de QGIS (`atlasgeo_ai/builtin_mcps/qgis/plugin_mcp_qgis`):
GPL-2.0-or-later, requisito del repositorio de plugins de QGIS. Componentes de terceros: [NOTICE](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/NOTICE).
