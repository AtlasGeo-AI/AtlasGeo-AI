<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img alt="AtlasGeo AI" src="docs/assets/logo-light.svg" width="420">
  </picture>
</p>

<p align="center">
  <b>Un gateway MCP que conecta a tu LLM con el software GIS y de teledetección.</b><br>
  Herramientas listas para usar, memoria que se reutiliza y el mínimo de tokens.
</p>

<p align="center">
  <a href="https://github.com/LeoDev2p/AtlasGeo-AI/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/LeoDev2p/AtlasGeo-AI/actions/workflows/ci.yml/badge.svg"></a>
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
  <img alt="Versión 0.1.0" src="https://img.shields.io/badge/version-0.1.0-blue">
  <img alt="uv" src="https://img.shields.io/badge/built%20with-uv-DE5FE9">
</p>

<p align="center">
  <a href="#inicio-rápido">Inicio rápido</a> ·
  <a href="#por-qué-atlasgeo-ai">Por qué</a> ·
  <a href="#instalación">Instalación</a> ·
  <a href="#herramientas">Herramientas</a> ·
  <a href="#workflows">Workflows</a> ·
  <a href="#arquitectura">Arquitectura</a> ·
  <a href="#comandos">Comandos</a> ·
  <a href="#licencia-y-créditos">Licencia</a>
</p>

> **Proyecto en desarrollo (v0.1.0).** AtlasGeo AI puede cometer errores o cambiar entre versiones.
> Revisa los resultados antes de usarlos y trabaja sobre copias de tus datos.



  <p align="center"><img src="docs/assets/demo.gif" alt="AtlasGeo AI en acción" width="800px"></p>



El LLM **no programa** lo que ya existe: el gateway le ofrece más de 100 herramientas curadas y solo le deja escribir
código cuando ninguna sirve. Todo lo que se aprende queda en un cerebro propio (un grafo de conocimiento) y se reutiliza.


## Inicio rápido

```bash
uv tool install atlasgeo-ai   # instala atlasgeo y atlasgeo-gateway
atlasgeo init                                                   # revisa tu equipo y conecta tus clientes LLM
atlasgeo ui                                                     # panel en http://127.0.0.1:8787
```

Abre tu cliente LLM y pídele una tarea: verá las herramientas de AtlasGeo. `atlasgeo doctor` te dice qué falta.

## Por qué AtlasGeo AI

| Sin AtlasGeo | Con AtlasGeo |
|---|---|
| El LLM reescribe el mismo script GIS en cada conversación. | Más de 100 herramientas curadas; programa solo cuando ninguna sirve. |
| Cada cliente LLM necesita su propia configuración de cada software. | Un gateway compartido: Claude, Codex, Cursor y otros usan los mismos backends. |
| Lo aprendido se pierde al cerrar el chat. | Un cerebro propio (grafo) guarda lecciones, errores y scripts, y los reutiliza. |
| Scripts generados sin control sobre qué tocan. | Sandbox con validación AST y workspaces obligatorios: nada se guarda fuera. |
| Gasto alto de tokens en contexto y código repetido. | Herramientas y memoria en vez de código: el mínimo de tokens. |

## Requisitos y compatibilidad

| Component | Version | Notes |
|-----------|---------|-------|
| **uv** | Latest | Package manager |
| **Git** | Latest | Version control (opcional) |
| **OS** | Windows 10/11 | Linux en progreso, macOS planeado |


- **Python 3.12+** y [uv](https://docs.astral.sh/uv/).
- Opcionales según lo que uses: QGIS, ArcGIS Pro, ENVI, PDAL, PostgreSQL/PostGIS, `mod_spatialite`.

| Sistema | Estado |
|---|---|
| **Windows 10/11** | Completo (es donde se desarrolla y se prueba). |
| **Linux** | En progreso: el núcleo es portable, falta verificarlo en CI. |
| **macOS** | Planeado. |

ArcGIS Pro solo existe en Windows; en otros sistemas ese backend aparece como no disponible. ENVI solo se ha probado en Windows con la versión 5.6 (ver [ENVI](#envi)).

| Cliente LLM | Estado |
|---|---|
| Claude (escritorio y Claude Code), Codex, opencode, Antigravity (IDE y CLI) | Probado |
| Cursor, Gemini, Qwen, Cline, Copilot, Aider, Hermes | Detectado y configurable, **no probado** |

## Instalación

```bash
uv tool install atlasgeo-ai
atlasgeo init            # asistente por pasos (o `atlasgeo init --default` sin preguntas)
atlasgeo doctor          # diagnóstico de servidores, dependencias y binarios
```

Viene incluido lo que usan varios servidores: rasters (rasterio), `geo` (geopandas, fiona, psycopg), machine learning (scikit-learn, scipy) y teledetección (STAC).

**LiDAR es un extra** (no todos procesan nubes de puntos). Instálalo si lo vas a usar:

```bash
atlasgeo install extras lidar      # laspy + lazrs (.las/.laz) y xgboost (ML en GPU NVIDIA)
```

- **GPU:** con el extra `lidar`, AtlasGeo detecta sola una GPU NVIDIA (RTX 3060, 5060, etc.) y entrena el ML de LiDAR en ella; sin GPU usa la CPU. No hay que configurar nada.
- **PDAL** (MDT calibrado y filtros SMRF/PMF/CSF): AtlasGeo busca el ejecutable `pdal` sola, en este orden: variable `ATLASGEO_PDAL_EXE`, el PATH, tu instalación de **QGIS/OSGeo4W** y conda. Si tienes QGIS, ya funciona. Si no tienes ninguno, instala QGIS o `conda install -c conda-forge pdal`.

`lidar-pdal` es opcional, solo para quien quiera la API de Python de PDAL (necesita `libpdal` nativo):

```bash
atlasgeo install extras lidar-pdal
```

Para desinstalar: `atlasgeo uninstall` (quita AtlasGeo de los clientes LLM, cierra el gateway y todos sus procesos, y desinstala).
Tus datos viven en `~/.atlasgeo` y no se borran solos.

## Qué obtienes

- **Herramientas, no código.** Geoproceso, teledetección, LiDAR, bases de datos espaciales y fotogrametría ya empaquetados como
  herramientas MCP. El LLM las reutiliza en vez de reescribirlas, y gasta menos tokens.
- **Varios clientes a la vez.** Claude, Codex, Cursor y otros comparten un solo daemon; cada ventana tiene su propio
  contexto y su workspace.
- **Workspaces obligatorios.** Cada sesión elige o crea un workspace antes de trabajar: nada se guarda fuera de él.
- **Cerebro propio.** Un grafo de conocimiento con dos capas: **BASE** (skills y documentos que distribuye el proyecto)
  y **APRENDIZAJE** (lo que aprende cada usuario: lecciones, errores, scripts; vive en `~/.atlasgeo`).
- **Sandbox.** Los scripts que escribe el LLM se validan con AST antes de guardarse o ejecutarse.
- **Panel web local.** Estado del gateway, flujo en vivo con el nombre de cada cliente, cerebro, LiDAR y workspaces.
  Solo escucha en `127.0.0.1`.

## Herramientas

| Backend | Qué hace |
|---|---|
| **QGIS** | Algoritmos de procesamiento, capas, estilos, etiquetas y layouts sobre QGIS abierto. |
| **ArcGIS Pro** | `arcpy`, simbología, layouts y puente en vivo con el add-in (solo Windows). |
| **ENVI / IDL** | ~240 tareas nativas de teledetección (calibración, corrección atmosférica, índices, clasificación) en tu ventana de ENVI con la extensión AtlasGeo Bridge. |
| **LiDAR** | Nubes LAS/LAZ: ruido, suelo, vegetación, ML, MDT/MDS/CHM. |
| **Remote sensing** | Búsqueda y descarga STAC (Sentinel, Landsat, HLS, MODIS, DEM), máscaras de nubes y mosaicos. |
| **Earth Engine** | Composites, series temporales y recetas en la nube de Google; lista, sube y borra tus assets; lista y sube scripts a tu Code Editor. |
| **Google Colab** | Python pesado en tu máquina gratuita de Colab (análisis, estadística espacial, modelos) con salidas como en Colab dentro del panel. |
| **PostGIS · SpatiaLite · GeoPackage** | Esquema, SQL espacial, índices, extents y migraciones. |
| **Supabase** | Proyecto en la nube (esquema, SQL, migraciones) vía AtlasGeo. |
| **ODM · Metashape** | Fotogrametría: ortomosaico, MDS/MDT y reportes. |
| **RustGIS** | Trabaja en la ventana abierta de RustGIS. |
| **Locales** | Memoria, workspaces, scripts validados, ingesta de documentos, reportes. |

### ArcGIS Pro

AtlasGeo trabaja con ArcGIS Pro de dos maneras que se complementan (solo Windows):

| | **Geoproceso con `arcpy`** | **Puente en vivo (add-in)** |
|---|---|---|
| Necesita | ArcGIS Pro instalado y con licencia. Pro abierto **no** hace falta. | Pro **abierto** con el add-in *AtlasGeo AI Bridge* instalado. |
| Cómo corre | En segundo plano, con el Python que trae tu Pro (`arcgispro-py3`), no con el de AtlasGeo. | Dentro de la sesión que tienes abierta: ves los cambios al instante. |
| Para qué | Buffer, recortes, reproyección, álgebra de mapas, cualquier herramienta de geoprocesamiento. | Cargar capas, simbología, etiquetas, layouts y guardar el proyecto. |

**Qué puede hacer**

- **Geoprocesar con cualquier herramienta de `arcpy`:** `list_arcpy_toolboxes` y `search_arcpy_tools` descubren la herramienta, `get_arcpy_tool_details` explica qué hace y sus parámetros; `run_arcpy_tool` la ejecuta con las licencias que necesite (Spatial, 3D, Image Analyst).
- **Operaciones de uso frecuente ya preparadas:** `buffer_features`, `clip_features`, `project_features`, `create_feature_class`, `copy_dataset`, `define_raster_projection`, `georeference_raster`.
- **Escribir en GeoPackage:** si el `.gpkg` de destino no existe, se crea solo. Los shapefile no admiten los enteros de 64 bits de un GeoPackage; si pasa, el error te dice que uses `.gdb` o `.gpkg`.
- **Proyectos `.aprx`:** `list_map_layers`, `repair_data_sources` (rutas rotas) y `export_layout` (PDF, PNG, JPEG, TIFF).
- **Cargar capas en tu mapa abierto** (`load_layers_in_arcgis`): shapefile, clases de entidad, rásteres y nubes LAS/LAZ. Quedan **encima del mapa base** (puntos, líneas, polígonos y, debajo, los rásteres). Sin el puente, escribe un `.aprx` y lo abre.
- **Dar formato:** `set_layer_symbology` (vectores: color único, valores únicos o colores graduados por clases), `set_raster_symbology` (rásteres: estirado con rampa, clasificado, valores únicos o composición RGB), `set_layer_labels` y `zoom_to_layer_arcgis`. Las etiquetas llevan **máscara (halo) blanca** por defecto para leerse sobre cualquier fondo; `halo_color`, `halo_size` o `halo=false` la ajustan.
- **Armar el mapa impreso:** `create_arcgis_layout`, `add_map_surround` (leyenda, norte, escala, tabla), `add_layout_text` (con la misma máscara), `add_map_grid` y `export_layout`.
- **Guardar y cerrar:** `save_arcgis_project` guarda en la carpeta de tu workspace activo sin abrir diálogos; `close_arcgis_pro` cierra Pro y pide confirmación.
- **Diagnóstico:** `health_check`, `ping_arcpy` y `arcgis_bridge_status`.

Lo que **borra o sobrescribe** (`delete_dataset`, herramientas como `DeleteFeatures`, `close_arcgis_pro`) pide confirmación explícita, y solo se leen y escriben las carpetas de tus workspaces registrados (y la de proyectos de ArcGIS).

**Add-in: qué versión instalar**

El add-in se compila para el .NET que usa cada versión de Pro; `atlasgeo arcgis install-addin` elige la correcta según el Pro que detecta.

| Tu ArcGIS Pro | .NET | Archivo | Incluido |
|---|---|---|---|
| 3.3 o superior | .NET 8 | `AtlasBridge_net8.esriAddinX` | Sí |
| 3.1 – 3.2 | .NET 6 | `AtlasBridge_net6.esriAddinX` | No: se compila en una máquina con Pro 3.1–3.2 (el comando te explica cómo) |

La versión mínima compatible es **Pro 3.1**. Tras instalar o actualizar el add-in, **reinicia Pro**.

```bash
atlasgeo install arcgis            # detecta Pro y configura ARCPY_PYTHON_PATH en el .env
atlasgeo arcgis install-addin      # instala el puente (elige net6 o net8 solo)
atlasgeo arcgis status             # versión de Pro, add-in instalado y si el puente está activo
```

> **Si el puente aparece como "desactualizado"** (`arcgis_bridge_status`), reinstala el add-in y reinicia Pro: el del repo es más nuevo que el que corre.

### ENVI

AtlasGeo usa el **catálogo nativo de tareas de ENVI** (`ENVITask`: clasificación, calibración, corrección atmosférica, índices, pansharpening, detección de cambios…) en lugar de reimplementar algoritmos. El flujo es el mismo que en QGIS y ArcGIS: **buscar → ver parámetros → ejecutar**. El catálogo se lee de los `.task` de tu instalación sin abrir ENVI (240 tareas en ENVI 5.6). Probado en Windows.

**Dónde trabaja**

| | **Tu ENVI (conectado)** | **ENVI abierto por AtlasGeo (lanzado)** | **Headless** (`ENVI_PERSISTENT=0`) |
|---|---|---|---|
| Cuándo | Tienes ENVI abierto con la extensión *AtlasGeo Bridge* | No hay ningún ENVI abierto | Lo activas en el `.env` |
| Cómo se ve | Los resultados aparecen en **tu ventana** | AtlasGeo abre ENVI como su acceso directo, **sin el editor IDL Workbench** | Sin ventana: un ENVI por llamada |
| Cerrar | AtlasGeo **nunca** cierra ni mata tu ENVI | `envi_close_session` lo cierra | Se cierra solo al terminar |

Si hay un ENVI abierto **sin** la extensión, AtlasGeo no abre otro (la licencia admite una sola sesión): te dice cómo instalarla o que lo cierres.

**Qué puede hacer**

- **Descubrir y ejecutar tareas nativas:** `search_envi_tasks` busca por nombre, etiqueta o descripción (mejor en inglés: `quac`, `layer stack`, `spectral index`); `get_envi_task_details` muestra tipos, rangos y opciones; `run_envi_task` ejecuta con las rutas de archivo como entrada.
- **Salidas seguras:** si no indicas la ruta, se crean en `envi_outputs/` junto a la primera entrada, con nombre único. **Nunca** sobrescribe un archivo existente sin `overwrite=true` y **nunca** escribe sobre un archivo de entrada, ni siquiera con `overwrite`.
- **Ver el resultado:** lo que produce una tarea o un código se **carga solo en la vista de ENVI**; `envi_display` abre cualquier raster.
- **Saber qué hay antes de empezar:** `envi_check` informa versión, tareas clave disponibles (por ejemplo, **FLAASH no existe como tarea en ENVI 5.6**: propone QUAC o DOS), estado de la sesión y de la extensión.
- **Landsat 9 en ENVI que no lo reconoce:** `prepare_landsat_for_envi` crea una copia del `_MTL.txt` declarada como Landsat 8 (mismos sensores), sin tocar el original.
- **Landsat Collection 2 en ENVI anterior a 2020** (*"Unable to recognize this file as a standard format"*): en una copia del `_MTL.txt`, junto a las bandas, cambia `GROUP = LANDSAT_METADATA_FILE` por `GROUP = L1_METADATA_FILE` (primera línea) y `END_GROUP = LANDSAT_METADATA_FILE` por `END_GROUP = L1_METADATA_FILE` (última). ENVI abre esa copia como varios rasters: el primero es el multiespectral.
- **Código IDL como último recurso:** `run_idl_code`, para lo que no cubre ninguna tarea. Avisa si lo que programas ya existe como tarea.

**La extensión AtlasGeo Bridge**

Es el equivalente del add-in de ArcGIS Pro: se carga al abrir ENVI, añade al menú de extensiones **"AtlasGeo Bridge (conectar/desconectar)"** y atiende los pedidos de AtlasGeo en tu ventana. Se instala en la carpeta de extensiones de tu usuario (`~/.idl/envi/extensions5_6`, sin permisos de administrador) de cualquiera de estas formas:

```bash
atlasgeo envi install-extension     # instala o actualiza (cierra ENVI antes y ábrelo después)
atlasgeo envi status                # versión de ENVI, extensión instalada y si el puente está activo
atlasgeo envi uninstall-extension
```

- También se instala sola en `atlasgeo init` si se detecta ENVI, y desde el panel web: *Sistema → Configuración → Puentes en vivo* (junto al add-in de ArcGIS Pro, con su estado).
- Si AtlasGeo necesita abrir ENVI y la extensión falta o está desactualizada, la instala antes y te lo avisa.
- `bridge_alive: False` en `atlasgeo envi status` es normal con ENVI cerrado: el puente solo existe mientras ENVI está abierto.

**Compatibilidad**

El ENVI normal arranca en **modo runtime** (`idlrt -novm envi_rt.sav`), que **no compila código `.pro`**. Por eso la extensión se distribuye **compilada** (`atlasgeo_bridge.sav`). Según la documentación de IDL, un `.sav` se carga en la misma versión de IDL y en las posteriores, pero no en las anteriores.

| Versión de ENVI | IDL | Estado |
|---|---|---|
| **5.6** | 8.8 | **Probado** (conectado, lanzado, tareas, código y vista). |
| 5.7, 6.x y posteriores | 9.x | Debería funcionar sin cambios (el `.sav` es compatible hacia adelante); **no probado**. Compruébalo con `atlasgeo envi status`. |
| 5.5 o anteriores | ≤ 8.7 | El `.sav` incluido no carga: recompílalo en ese equipo con `python atlasgeo_ai/builtin_mcps/envi/bridge/build.py`. |
| ENVI Classic | — | No compatible. |

Si cambias `envi/bridge/atlasgeo_bridge.pro`, recompila el `.sav` con `build.py` (necesita licencia de desarrollo de IDL; usa `envi_idl.exe`).

**Herramientas**

| Herramienta | Qué hace |
|---|---|
| `envi_check` | Instalación, versión, tareas clave (FLAASH, QUAC, DOS…), sesión y extensión. Llámala primero. |
| `search_envi_tasks` | Busca tareas por nombre, etiqueta o descripción. |
| `get_envi_task_details` | Parámetros de una tarea: tipo, entrada/salida, obligatorio, valor por defecto, rango y opciones. |
| `run_envi_task` | Ejecuta una tarea nativa, asigna y protege las salidas y muestra los rasters producidos. |
| `envi_display` | Abre rasters como capas en la vista de ENVI. |
| `prepare_landsat_for_envi` | Copia del MTL de Landsat 9 declarada como Landsat 8, para ENVI que no lo reconoce. |
| `run_idl_code` | Código IDL libre (último recurso), con `e` (ENVI), `u` (salida con `printf`) y `tab` ya definidos. |
| `envi_open_session` | Deja lista la sesión: usa tu ENVI o abre uno. |
| `envi_close_session` | Cierra el ENVI que abrió AtlasGeo; el tuyo nunca. |

> **A tener en cuenta**
> - **Un pedido a la vez y en el hilo de la ventana:** IDL tiene un solo hilo, así que mientras corre una tarea ENVI no responde. Si una tarea en tu ENVI supera el `timeout`, AtlasGeo **no** lo mata: descarta ese resultado cuando llegue.
> - **`run_idl_code` ejecuta una sentencia por línea** (modo runtime: no se compilan procedimientos). Los bloques van en una sola línea: `if n gt 0 then begin & a = 1 & b = 2 & endif`, `for i=0,n-1 do printf, u, i`. No se pueden definir `pro` ni `function`.
> - **ENVI 5.6.0 no abre el MTL de Landsat Collection 2** (`GROUP = LANDSAT_METADATA_FILE`), que es el que distribuye USGS hoy. Alternativa con tareas nativas: `BuildBandStack` de las bandas `.TIF` + `ApplyGainOffset` con los coeficientes del MTL (`REFLECTANCE_MULT / sin(SUN_ELEVATION)` y `REFLECTANCE_ADD / sin(SUN_ELEVATION)`).
> - **Paletas de color:** la API de ENVI 5.6 no permite asignar una paleta a un raster continuo; para mostrar índices con colores y leyenda usa la tarea `ColorSliceClassification`.

Variables opcionales del `.env`: `ENVI_HOME` (carpeta de instalación), `ENVI_IDL_EXE` (cualquier ejecutable de `IDL88\bin\bin.x86_64`), `ENVI_TASK_DIRS` (carpetas extra con `.task` propios), `ENVI_USER_EXTENSIONS_DIR` (si tu ENVI usa otra carpeta de extensiones) y `ENVI_PERSISTENT=0` (modo headless).

### Agisoft Metashape

AtlasGeo controla **Metashape Pro** completo y, para todo lo demás, **la API entera** de la versión instalada. Se autodetecta en `Program Files\Agisoft\Metashape*` (o `METASHAPE_EXE`). Probado con Metashape Pro 2.2.1 en Windows.

**Dónde trabaja** (`target` en cada tool)

| | **Tu ventana (live)** | **Headless** |
|---|---|---|
| Cuándo | Metashape abierto con el puente *AtlasGeo Bridge* (ver [COMANDOS.md](COMANDOS.md)) | Sin ventana conectada, o si lo pides |
| Cómo | Lo ves en tu ventana, sobre el proyecto abierto | Un Metashape invisible sobre el `.psx` que indiques |
| Seguridad | Nunca descarta cambios sin guardar ni cierra tu ventana | No toca tu ventana |

**Qué puede hacer**

- **Proyectos:** info (chunks, cámaras, productos, bandas), abrir, crear e importar un ortomosaico o DEM existente.
- **Pipeline por etapas** (jobs con progreso y cancelación): `add_photos`, `align`, `optimize`, `depth_maps`, `point_cloud`, `mesh`, `texture`, `tiled_model`, `dem`, `orthomosaic`, `classify_ground`, `export`; o todo de una vez con `process_photos`.
- **Tus workflows:** registra el `.xml` de tu *Batch Process* (pestaña *Workflows* o `atlasgeo workflow add`); AtlasGeo valida orden y dependencias y lo ejecuta **tal cual**, fase por fase, retomando desde el paso que falle. Deja junto al `.psx` el reporte PDF de Metashape y un resumen de AtlasGeo, y registra la corrida en el cerebro.
- **Calidad:** RMSE X/Y/Z de control y de chequeo, error de reproyección, % alineado, resolución y **deriva de la focal** respecto del EXIF (si supera 25 % en un workflow, *AlignPhotos* falla sin guardar y pide calibración fija).
- **Multiespectral** (MicaSense, DJI P4M/M3M…): agrupa las bandas por captura, calibra la reflectancia (panel o sensor de sol) y exporta índices (p. ej. NDVI) o todas las bandas.
- **Toda la API:** buscar → ver argumentos → llamar cualquier método (`search_metashape_api`, `get_metashape_api_details`, `call_metashape_method`); `run_metashape_code` como último recurso.

**Procesos largos y errores** (*Workspaces → Configuración*)

- **Atlas modo vigilante:** un script de Python (cero tokens) vigila el job y despierta al LLM **solo ante un error, un atasco o al terminar**; las fases intermedias solo se anotan. Ideal para procesos de horas.
- **Si un proceso falla:** *resolver* = el LLM corrige y retoma solo desde el paso fallido (máx. 3 intentos); *confirmar* = deja su arreglo como **propuesta** y solo relanza cuando la apruebas (*Workspaces → Confirmaciones*, CLI o chat).

**Coordenadas y alturas** (*Workspaces → Configuración → Fotogrametría*)

| Opción | Cuándo |
|---|---|
| **Solo UTM** (por defecto) | Las alturas quedan como vienen en las fotos. Para orto, formas, volúmenes, o si tu dron ya guarda la altura sobre el nivel del mar |
| **UTM + EGM2008** | Tus fotos traen altura **elipsoidal** y necesitas cotas **sobre el nivel del mar** (GCP topográficos, planos, cartografía oficial) |
| **Calibración fija** | Vuelos solo nadir sin puntos de control: evita que la focal derive y **aplaste el DEM** aunque el error de cámaras salga 0 |

- Las fotos traen la posición en **WGS 84 (grados)** y Metashape pone ese CRS al chunk al cargarlas, aunque el proyecto esté en UTM. AtlasGeo **convierte** las cámaras al cargarlas, con esta prioridad: el `crs_epsg` que pidas → el CRS que ya tenía el chunk (p. ej. uno que configuraste a mano) → la **zona UTM del workspace** (cualquier zona). Si queda en grados, avisa.
- El geoide **no** mejora la precisión ni la forma: solo pasa las cotas a sobre el nivel del mar (`EPSG::<utm>+3855`). Si tu dron ya da altura sobre el nivel del mar, elige *Solo UTM*: con EGM2008 se corregiría dos veces (decenas de metros). Revísalo con `exiftool`.
- Pedido en el chat (manda sobre la configuración): "con EGM2008, mi dron da altura elipsoidal" lo aplica; "…sobre el nivel del mar" solo ajusta EGM96 → EGM2008; sin decirlo, aplica solo UTM y te pregunta.
- El EGM2008 debe estar en `C:\Program Files\Agisoft\Metashape Pro\geoids\` (descarga en agisoft.com → *Geoids*).

**Puntos de control (GCP)**

| Paso | Quién |
|---|---|
| Cargar fotos en UTM y alinear | AtlasGeo |
| Importar el CSV de GCP (precisión, puntos de **chequeo** fuera del ajuste) | AtlasGeo |
| **Ubicar cada punto en las fotos** | **Dianas codificadas de Agisoft:** AtlasGeo las detecta (los nombres del CSV deben coincidir, p. ej. `target 1`). **Dianas comunes** (cruces, placas): **tú**, en tu ventana, en 4–6 fotos por punto: de ahí sale la precisión |
| Optimizar, medir el RMSE de control y chequeo, seguir con nube, DEM y orto (o tu workflow `from_step=2`) | AtlasGeo |

- AtlasGeo se detiene y te pide ubicar los puntos que falten; `optimize` avisa si alguno quedó fuera del ajuste.
- Un workflow usa GCP solo si su `.xml` trae esos pasos. Si los GCP tienen cotas sobre el nivel del mar, usa **UTM + EGM2008** en el chunk.
- **RTK:** el dron guarda en cada foto el estado y la precisión de la solución (Metashape los lee). Con RTK fijo no hacen falta GCP, pero conviene poner 2–3 puntos de chequeo (sobre todo por la altura).

> **A tener en cuenta**
> - Para importar rasters el proyecto debe estar **guardado** (`.psx`); si no, Metashape falla con `Empty frame path`.
> - En tu ventana las operaciones corren en el hilo de la interfaz; las largas van como job y se pueden cancelar.

### Google Earth Engine

Todo el cálculo corre en los servidores de Google; a tu equipo solo llega el **resultado final**.

**Qué puede hacer**

- **Todo el catálogo de GEE** (más de mil colecciones) y tus assets: `gee_catalog` busca la colección y da su ficha (bandas, escala, banda de calidad), así el código no adivina ids ni bandas.
- **Filtrar imágenes** de cualquier colección por zona, fechas y nubes (`gee_search`), midiendo las nubes de la escena o solo sobre tu área.
- **Recortar al área de interés (AOI) dentro de GEE**, antes de procesar: no hace falta volver a recortar fuera.
- **Reproyectar según tu workspace:** WGS84, el EPSG UTM de tu workspace (para medir áreas y distancias) o el EPSG que indiques.
- **Máscara de nubes de cualquier sensor** con la banda de calidad de la colección, o Cloud Score+ en Sentinel-2; si una colección no tiene máscara, el resultado lo avisa.
- **Código del LLM** (`gee_run_code`) para cualquier análisis: índices, compuestos, series de tiempo, umbrales, SAR, clasificación, vectorizado y áreas. AtlasGeo no trae fórmulas ni análisis predefinidos: cada análisis se escribe en el script (en el editor o en tu Code Editor) y se reutiliza desde ahí.
- **Exportar en cualquier formato** (`gee_export`): imagen (tif, COG, npy, TFRecord) o tabla (GeoJSON, CSV, KML/KMZ, shapefile, GeoPackage) al workspace, a Drive, a Cloud Storage o como asset; si no cabe en la descarga directa, sigue por Drive. En Drive, cada exportación queda ordenada en `Mi unidad/AtlasGeo-AI/GEE/<nombre>/` (la misma exportación repetida usa su misma carpeta), salvo que indiques otra carpeta.
- **Nodata explícito:** fuera del AOI y bajo nubes el valor es `-9999`, nunca ceros falsos.
- **Guarda el script que genera** en el lenguaje que elijas (JavaScript o Python) y lo muestra en el editor del panel web **al instante**, sin esperar a que termine. El LLM puede **reutilizarlo sin reescribirlo**.
- **Solo resultados:** GEE no tiene capas temporales, así que se descarga únicamente el producto final (`.tif` y/o vector) a `<workspace>/outputs/gee/`.

**Vista previa (opcional)**

Ver el resultado antes de bajarlo es opcional. Hay dos caminos:

| Camino | Qué pasa |
|---|---|
| **Con vista previa** (`gee_preview`) | El resultado aparece solo como capa en el visor del panel web (*Teledetección → Earth Engine*) del workspace, con la simbología del `Map.addLayer` del script (mínimo, máximo y paleta), igual que en el Code Editor. Si te sirve, se exporta después. |
| **Sin vista previa** | GEE procesa y AtlasGeo descarga el producto final directo al destino que elijas: el workspace (`outputs/gee/`), Google Drive, Cloud Storage o un asset. |

- **Es temporal y vive en la nube:** las teselas las genera Google y caducan en unas horas. No se descarga ningún píxel ni se guarda nada en tu equipo; el workspace solo anota la dirección temporal de cada capa, su leyenda y el grafo de su imagen (para el inspector), y se borran al caducar.
- **Al acercar:** el visor pide las teselas hasta el tamaño de píxel del producto (10 m ≈ zoom 14) y desde ahí las amplía con píxeles nítidos; más cerca no hay información nueva.
- **Al alejar,** Google promedia los píxeles de la vista previa; el archivo exportado conserva la resolución pedida.
- **Inspector (ⓘ en el mapa):** con él activo, un clic muestra el valor de cada capa visible en ese punto. Las vistas previas se consultan a Google a la resolución del producto (por eso, junto a cada una, el workspace guarda también el grafo de su imagen: la receta del cálculo, no píxeles); los rasters del workspace se leen del archivo y los vectores muestran sus atributos.

**Correr tu código desde el editor (sin pedírselo al LLM)**

En la tarjeta *Editor* abre un script de tu repositorio (o escribe uno) y usa:

| Botón | Qué hace |
|---|---|
| **▶ Run** | Corre el código en Google sobre el **área activa** del workspace elegido en el visor, con los `PARAMS` de la cabecera del script (los mismos valores que usa en el Code Editor). Cada resultado de `EXPORT` aparece como capa en el mapa, con la simbología de su `Map.addLayer`; lo que imprime con `print` sale en la pestaña **Consola** (junto a *Tareas* y *Drive*). Es una vista previa temporal: no se descarga nada. Correrlo otra vez reemplaza las capas anteriores. |
| **⬇ Descargar** | Corre el código y **descarga** cada resultado de `EXPORT` a `<workspace>/outputs/gee/` (un archivo por entrada, con el nombre del script); si uno no cabe en la descarga directa, sigue por tu Google Drive y se ve en *Exportaciones*. |
| **☁ Exportar** | Corre el código y exporta cada resultado de `EXPORT` a tu **Google Drive**, en `Mi unidad/AtlasGeo-AI/GEE/<nombre del script>/`; es una tarea de Google que sigue aunque cierres el panel y se ve en *Exportaciones*. |

- **`EXPORT` es lo que AtlasGeo ve y descarga:** `Map.addLayer` solo da la simbología; los resultados que quieras en el mapa o en tu equipo van en `var EXPORT = {ndvi: ndvi, rgb: rgb};` (o un solo resultado: `var EXPORT = ndvi;`).
- **Fechas, nubes y resolución** se cambian en la línea `var PARAMS = ...` de la cabecera (objeto JSON: llaves y textos entre comillas dobles).

**Exportar y sincronizar con tu cuenta**

| Qué | Cómo |
|---|---|
| **Resultados grandes** | La descarga directa admite hasta 48 MiB por archivo (píxeles × bandas × bytes: un índice o un RGB de 8 bits de un distrito a 10 m caben; un RGB en reflectancia, no). Las imágenes enteras bajan en su tipo (8 o 16 bits). Si no cabe, se exporta a tu **Google Drive** (`to_drive`); la tarea sigue en Google aunque cierres la conversación y se ve en el panel (*Google Earth Engine → Exportaciones*). |
| **Assets** | Lista tus assets, los ve en el mapa, sube vectores (`.geojson`, `.shp`, `.gpkg`, `.kml`, `.csv`) y GeoTIFF (este último necesita un *bucket* de Cloud Storage tuyo), y los elimina. Nunca sobrescribe. |
| **Scripts** | Guarda JS y Python en tu perfil; **importa** los de tu Code Editor y **exporta** (sube) los JS a su carpeta `atlasgeo/`. Nunca sobrescribe sin confirmación. |
| **Tareas y Drive** | Estado de exportaciones, subidas de assets y de scripts, y los archivos que llegaron a tu Drive. |

#### Conectar con tu cuenta

1. En el panel web: *Datos → Earth Engine → ⚙ Conexión → Conectar con Google* (o `atlasgeo gee login`).
2. Indica tu **proyecto de Google Cloud** con la API de Earth Engine habilitada (`atlasgeo gee project <id>` y `atlasgeo gee verify`).
3. Elige un **workspace**: cada uno conserva su propia AOI y su asset activo, así que no se mezclan entre proyectos.

La **API de Python** (`earthengine-api`) viene instalada por defecto y es la que se usa si no eliges otra cosa. Para ejecutar **JavaScript** del Code Editor desde AtlasGeo hace falta [Node.js](https://nodejs.org) y el cliente oficial: `atlasgeo gee install-js` (o el botón *Instalar cliente JS* del panel).

#### Vincular un repositorio del Code Editor (paso a paso)

1. Abre [code.earthengine.google.com](https://code.earthengine.google.com) → pestaña **Scripts** → **New → Repository** y ponle un nombre (por ejemplo `AtlasGeo`). Anota su ruta: `users/<tu_usuario>/<repositorio>`.
2. En AtlasGeo: *⚙ Conexión → Repositorio* → pega la ruta (o el enlace `accept_repo` que te da el Code Editor) → **Guardar repositorio**.
3. Para **guardar**: en la tarjeta *Editor* escribe la ruta `repo/carpeta/nombre` y pulsa **💾 Guardar** (o Ctrl+S); si el script ya existe se reemplaza, como Save en el Code Editor. También puedes pedírselo al LLM con `gee_push_script` (basta el `script_id` de uno ya guardado). Recarga la pestaña Scripts del Code Editor para verlo.
4. Para **importar**: el panel lista los scripts de tu repositorio y los abre en el editor (`gee_list_code_editor_scripts`).

Los scripts viajan por git (Google no ofrece API para ellos) con tu misma sesión de Earth Engine; AtlasGeo solo escribe en su carpeta `atlasgeo/` y no toca el resto del repo.

**Herramientas:** `gee_status` · `gee_catalog` · `gee_search` · `gee_run_code` · `gee_preview` · `gee_export` · `gee_validate_output` · `gee_list_assets` · `gee_upload_asset` · `gee_delete_asset` (irreversible: se aprueba una a una) · `gee_task_status` / `gee_download_export` · `gee_list_code_editor_scripts` · `gee_push_script`.

### Google Colab

Python en **tu** máquina de Google Colab, no en tu equipo: análisis espacial, estadística espacial, entrenamiento de
modelos y Earth Engine en Python. Basta la cuenta gratuita de Google; AtlasGeo usa la API pública oficial de Colab.

**Qué puede hacer**

- **Una máquina compartida:** tú (panel web), el LLM y los workflows usan la misma máquina y el mismo kernel; las variables siguen vivas entre ejecuciones.
- **Celdas de código y de texto** (Markdown: títulos, listas, fórmulas en código, enlaces) para que el cuaderno se lea como un informe.
- **Salidas como en Colab** dentro de *Teledetección → Colab*: texto, errores, gráficos, tablas y mapas (folium, `geemap.Map`, ipyleaflet), de quien haya ejecutado el código. El HTML de una salida corre aislado del panel.
- **CPU, GPU o TPU** según lo que tu cuenta pueda usar; el LLM usa solo CPU salvo que le permitas más.
- **Apagado automático** tras los minutos sin uso que elijas (30 por defecto) y al cerrar el panel web, para no gastar tu cuota.
- **Panel organizado:** arriba, una barra plegable con el nombre del cuaderno y el workspace de destino; al lado del cuaderno, dos pestañas: **Archivos** (la máquina) y **Drive**.
- **Archivos de la máquina:** navega por sus carpetas (por ejemplo `capas/`, donde llegan los datos que envías), sube entradas desde tu equipo y baja productos a `<workspace>/outputs/colab/`, sin sobrescribir.
- **Tus datos, directo al kernel:** «＋ Capa» trae una capa de tus bases (SpatiaLite, GeoPackage, Geodatabase, PostGIS y Supabase con todos tus esquemas), de un workspace o de la biblioteca global como `GeoDataFrame` (o raster), ya reproyectada al UTM del workspace; de una base solo viaja el subconjunto que filtras. Las tablas para estadística o machine learning (CSV, Excel, Parquet o tablas sin geometría de una base) llegan como `DataFrame`, y un CSV con columnas de coordenadas puede llegar como capa de puntos.
- **De vuelta a tu SIG:** «Capas» lista las capas del kernel y los archivos espaciales de la máquina; cada una se ve en un mapa rápido o se abre en QGIS o ArcGIS Pro (baja antes a `outputs/colab` del workspace).
- **Avisos geoespaciales:** al terminar cada celda, avisa si combinas capas con distinto CRS, si una capa no tiene CRS, si mides áreas o distancias en grados o si hay geometrías inválidas antes de una intersección (se apaga en Configuración).
- **Informe técnico:** un HTML autónomo con el texto, el código, los resultados y el linaje de los datos (origen, filtro, workspace y CRS de cada capa; herramientas usadas), listo para imprimir a PDF.
- **De cuaderno a herramienta:** cuando tú lo decides, una copia de las celdas que funcionaron se guarda como tool de Colab (`~/.atlasgeo/tools/colab`, junto a las de los demás programas) con sus parámetros (`PARAMS = {...}`); el cerebro guarda solo su referencia. Tú, el LLM y los workflows la vuelven a ejecutar con otros valores. Borrar el cuaderno no la quita; «Quitar» archiva su código y borra su referencia.
- **Carpeta en Drive:** lo que guardas en `Mi unidad/AtlasGeo-AI/colab` sobrevive al apagado de la máquina. La pestaña Drive lo muestra como árbol de carpetas desplegables: ↥ copia un archivo o una carpeta a la máquina para usarlo en el código y ⬇ lo baja a tu PC (al workspace). Las carpetas que no uses se ocultan con el ojo (solo en AtlasGeo; en Drive no cambia nada) y vuelven con «Mostrar carpetas ocultas». Opcionalmente la carpeta de trabajo se guarda sola antes de apagar. AtlasGeo solo ve lo que él mismo guardó allí: lo que copias de Drive y modificas se guarda como copia nueva, nunca sobrescribe tus originales.
- **Cuadernos `.ipynb`:** se guardan con sus salidas en tu Drive (`Mi unidad/AtlasGeo-AI/colab`), como en Colab: con el mismo nombre se actualizan. **Nuevo** guarda el actual y empieza otro (con kernel limpio si quieres) y **Abrir de Drive** vuelve a traer uno con sus resultados; también se abren en Colab web, y puedes traer al editor el código de un `.ipynb` de tu equipo.
- **Earth Engine listo:** si tienes Earth Engine configurado, cada kernel trae `ee` inicializado con tu proyecto; solo viaja un token de acceso temporal.

**Conectar con tu cuenta**

1. En el panel web: *Sistema → Configuración → Google Colab → Conectar con Google*, con la cuenta dueña de tu proyecto de Google Cloud (es un inicio de sesión distinto al de Earth Engine).
2. **Habilitar APIs** (Colab y Drive, sin costo) en ese proyecto. El proyecto de cuota es el de Earth Engine salvo que indiques otro.
3. En *Teledetección → Colab* elige la máquina y pulsa **Conectar**.

**Límites:** la cuenta gratuita no garantiza GPU y Google puede apagar la máquina por inactividad o por sus límites de
uso; AtlasGeo lo detecta y lo dice. Los widgets se ven y se manejan (zoom, capas), pero no ejecutan callbacks de Python.

**Herramientas:** `colab_status` · `colab_connect` · `colab_run_code` · `colab_files` · `colab_upload` · `colab_download` · `colab_drive_list` · `colab_drive_save` · `colab_drive_load` · `colab_drive_download` · `colab_send_layer` · `colab_layers` · `colab_get_layer` · `colab_report` · `colab_save_script` · `colab_scripts` · `colab_remove_script` · `colab_run_script` · `colab_interrupt` · `colab_restart` · `colab_stop`.

### Remote sensing (catálogos STAC)

Busca, descarga y prepara imágenes de catálogos públicos **sin cuenta**. Lee solo la ventana de tu área (COG), no la escena entera. Los índices y el análisis los hace tu GIS (QGIS, ArcGIS Pro o rustgis) con la skill `teledeteccion-optica-preproceso-indices`, que tiene la escala, el offset y la máscara de cada sensor.

**Sensores y servicios**

| Sensor | Niveles | earth-search (AWS) | Planetary Computer |
|---|---|---|---|
| Sentinel-2 | L2A · L1C | ✔ · ✔ (L1C: bucket de pago) | ✔ L2A |
| Landsat 8/9 | C2 L2 · L1 | ✔ L2 (bucket de pago) | ✔ L2 · L1 |
| Sentinel-1 (radar) | GRD · RTC | ✔ GRD (bucket de pago) | ✔ GRD · RTC |
| HLS (Landsat + Sentinel-2 armonizados) | L30 · S30 | — | ✔ |
| MODIS | índices, reflectancia, temperatura, fuego… | — | ✔ |
| DEM | Copernicus 30/90 m, NASADEM, ALOS | ✔ | ✔ |

También acepta la URL de **cualquier catálogo STAC**. Las URLs de Planetary Computer se firman solas; los buckets de pago de AWS se avisan y se sugiere la misma escena en Planetary Computer.

**Qué puede hacer**

- **Buscar** por zona, fechas y % de nubes; cada escena indica su tile, si **cubre tu área** (huella real) y su `scale`/`offset`.
- **Descargar recortado** al bbox, varias bandas en paralelo y con la misma grilla.
- **Descargar la escena completa con sus metadatos** (MTL, SAFE, XML de calibración) para calibrarla en **ENVI**. Los productos de nivel 1 vienen marcados como *sin calibrar* para no calcular índices sobre ellos.
- **Máscara de nubes:** SCL (Sentinel-2), QA_PIXEL (Landsat) y Fmask (HLS), detectada automáticamente.
- **Mosaico** de tiles o filas vecinas, reproyectando si cambia la zona UTM; rechaza mezclar productos distintos.
- **Recorte** de cualquier ráster o URL COG con bbox en WGS84 o UTM.

**Herramientas:** `list_stac_collections` · `search_stac` · `download_assets` · `download_scene` · `clip_raster` · `apply_cloud_mask` · `merge_rasters`.

> **A tener en cuenta:** para análisis usa productos de nivel 2 (L2A, C2 L2, RTC, HLS), que ya vienen corregidos. Sentinel-2 L1C completo solo está en un bucket de pago de AWS; en Planetary Computer, el Sentinel-1 GRD no trae el XML de anotación del producto.

### LiDAR (nubes de puntos LAS/LAZ)

Clasifica nubes de dron o de avión y genera **MDT, DSM y CHM** pensados para curvas de nivel. Es un extra: `atlasgeo install extras lidar`. El ejecutable `pdal` (QGIS/OSGeo4W, conda o PATH) es necesario para la calibración y el MDT por TIN.

**Cómo funciona** (pestaña LiDAR de la WebUI)

1. **Zonas:** dibujas rectángulos sobre la nube. Se procesan **una a una** (la RAM solo carga una zona) y se acumulan en un único archivo del workspace.
2. **Método:** *Calibrado* o *Machine Learning*.
3. **Clasificar:** la nube clasificada se guarda **directamente en el workspace**, con nombre único (nunca sobrescribe).
4. **Productos:** MDT, DSM y CHM desde la nube clasificada, también directos al workspace.

Antes de empezar comprueba que haya **espacio en disco** y **RAM** suficientes; si no, no arranca y dice qué hacer.

**Calibrado: suelo sin puntos de control**

- **Perfila el terreno** de una zona representativa: pendiente (P50/P90) → *llano*, *ondulado* o *escarpado*, y si hay muchos objetos (ciudad).
- **Prueba varias configuraciones** de los filtros de suelo de PDAL: 4–5 de **SMRF** (pendiente, ventana y umbral según el terreno; ventana ≥ 32 m en ciudad) y 2 de **CSF** (tela de 1 y 2 m, rigidez según el terreno).
- **Elige la mejor por validación cruzada:** aparta ~5 % del suelo, interpola con el resto (TIN) y mide el error (RMSE, P95), penalizando picos y huecos.
- **Por zona:** si una zona tiene otro tipo de terreno se recalibra sola, y contrasta SMRF con CSF (*consenso*).
- **Completa las clases ASPRS** en cada zona: ruido (7), edificios (6), vegetación baja/media/alta (3/4/5) y el resto sin clasificar (1). `classify_ground` también permite elegir `smrf`, `pmf` o `csf` a mano; sin PDAL usa una heurística de grilla.

**Machine learning**

Gradient boosting sobre ~30 rasgos por punto (altura sobre el suelo, forma local 3D, retornos, intensidad, color). En modo **auto** se entrena con los puntos de los que está seguro; con un **modelo guardado** (`atlasgeo lidar train`) aprende de nubes ya clasificadas. Usa la GPU NVIDIA si la hay (selector *Dispositivo*).

> **La calidad depende del entrenamiento.** Entrena con nubes **bien clasificadas** (sobre todo el suelo), del **mismo tipo de sensor y densidad** y de terreno parecido: un modelo entrenado con nubes de avión rinde peor en nubes de dron. Un F1 de 0.80 significa ~1 de cada 5 puntos mal clasificado. **Para el MDT usa el suelo del método Calibrado:** el ML no asegura una superficie continua y un arbusto marcado como suelo se convierte en una loma.

**MDT**

Malla **TIN** de PDAL con los puntos de suelo. Los huecos grandes sin suelo (bajo árboles o techos) se rellenan con una **superficie suave** sin tocar el terreno medido; lo que queda fuera de la nube queda sin dato y se alisan las huellas de edificios. Al terminar indica la **separación media de los puntos de suelo**: usa una resolución **igual o mayor**; más fina deja facetas.

**Nube completa, adelgazada o por teselas**

| Opción | Qué hace | A favor | En contra |
|---|---|---|---|
| **Adelgazada** (por defecto) | Guarda el punto más bajo por celda (¼ de la resolución, entre 10 y 50 cm) | Rápida y con poca RAM | Menos puntos de suelo: a resoluciones finas aparecen facetas |
| **Nube completa** | Clasifica **todos** los puntos de cada zona | **Mejor MDT**, todo el detalle del sensor | Lenta, más RAM y archivo más grande |
| **Por teselas** (Productos) | Genera el MDT/DSM en teselas de ~500 m con margen | RAM acotada con cualquier tamaño de nube: úsala **si tienes poca RAM** | Puede haber **diferencias mínimas en los bordes** de las teselas |

**Límites**

- **RAM:** un MDT, DSM o CHM con la nube entera estima ~100 bytes por punto y se detiene si supera el 80 % de la RAM libre (sugiere teselas). Completar las clases de una nube entera (CLI) también calcula su límite con la RAM libre.
- **Topes:** 50 M celdas por grilla en RAM, 30 M puntos para el filtro de ruido sin PDAL y 1 M puntos en la vista previa 3D.
- **CRS:** la nube debe estar en un CRS proyectado en metros (UTM); en grados devuelve error.
- Los filtros de suelo de PDAL **cargan la zona entera en RAM**: con nubes grandes trabaja siempre por zonas.

**Fortalezas y debilidades**

| Fortalezas | Debilidades |
|---|---|
| MDT calibrado **sin puntos de control**: elige solo la configuración del filtro de suelo | **No clasifica agua (9):** el láser casi no rebota en el agua; queda como suelo, sin clasificar o ruido |
| Nubes de cualquier tamaño por zonas y teselas, con RAM acotada | **Edificios** es una aproximación geométrica (techos lisos y planos): revísala |
| Clases ASPRS completas y MDT con huecos rellenados en suave | Bajo vegetación muy densa no hay suelo medido: esas zonas son **interpoladas** |
| Guarda directo en el workspace, nunca sobrescribe, y comprueba disco y RAM antes | El **ML depende del entrenamiento** y no garantiza un suelo continuo |
| Funciona sin PDAL (heurísticas) y usa la GPU NVIDIA para el ML | La **resolución** del MDT la limita la densidad de suelo; *Nube completa* mejora el MDT pero es pesada |

## Bases de datos

> **Tus datos espaciales, en cualquier motor y con una sola frase.** Guarda, consulta y mueve capas entre archivos, tu PostgreSQL y la
> nube sin que las filas pasen por el LLM: tus datos no gastan tokens.

| Motor | Para qué | Cómo se conecta |
|---|---|---|
| **SpatiaLite / GeoPackage** (`.sqlite`, `.gpkg`, `.gdb`) | Trabajar solo y sin instalar nada: un archivo es tu base. | **Datos → Local** o `atlasgeo spatialite add` |
| **PostGIS** | Mucho volumen o varios usuarios, en tu equipo o tu red. | **Datos → Remoto** o `atlasgeo postgis add` |
| **Supabase** | PostGIS en la nube: tus datos disponibles desde cualquier sitio. | **Datos → Remoto → Supabase** |

Pídele a tu LLM: *«migra mis distritos a Supabase»*, *«valida las geometrías de Oxapampa antes de intersectar»*, *«carga la tabla en QGIS»*.

**Lo que las hace potentes**
- **Migra en cualquier dirección** (archivo ⇄ servidor ⇄ GeoPackage). Primero ves el plan y no se escribe nada sin tu confirmación:
  `atlasgeo migrate campo supabase --ejecutar`.
- **Valida antes de operar**: `atlasgeo preflight` revisa las geometrías inválidas y los índices del subconjunto que vas a usar.
- **Extensiones espaciales de PostGIS, a un clic**: raster, topología, 3D, rutas (pgRouting) y hexágonos H3, según lo que ofrezca tu servidor. En **Datos → Remoto → Extensiones** o con `atlasgeo postgis extensions`; el LLM te muestra el plan y solo instala si tú confirmas.
- **Tus bases viven donde quieras**: no necesitan estar dentro de un workspace.
- **Las contraseñas no llegan al LLM**: solo conoce el nombre de la conexión.

**Supabase**
- **Conectar tus datos**: **Datos → Remoto → + Nueva conexión → Supabase**. La guía de la ventana te dice dónde está cada dato.
- **Reconexión automática**: si cambias el host o la contraseña, edita la conexión y AtlasGeo abre una nueva sola, sin reiniciar. Si falla, te dice por qué.
- **Para que el LLM use las herramientas de Supabase** (opcional; no hace falta para trabajar con datos espaciales), por **token**:
  `atlasgeo supabase connect --project-ref <ID>` (solo lectura salvo `--allow-write`), o con el **MCP oficial** en tu cliente:
  `atlasgeo mcp connect`. Usa una sola vía para no duplicar herramientas.

**QGIS y ArcGIS Pro**
- **QGIS**: carga la tabla de PostGIS o Supabase directamente, sin exportar archivos, usando la conexión guardada en QGIS.
- **ArcGIS Pro**: exporta a GeoPackage con `atlasgeo migrate` y ábrelo en Pro.

## Tools AtlasGeo-AI

> **Un proceso que se repite, guardado con sus parámetros.** Cuando algo se va a volver a hacer, Atlas lo guarda como
> tool en la caja **AtlasGeo-AI** de su programa y, la próxima vez, la ejecuta sin volver a programar.

Cada tool vive en la caja de herramientas de su programa (en Metashape, en el menú AtlasGeo-AI), opcionalmente dentro
de un grupo de un nivel (*AtlasGeo-AI › Tema*; RustGIS no admite grupos). Antes de guardarse, AtlasGeo la ejecuta una vez con datos de prueba y
solo la instala si funciona. Las creas desde el chat, o importas un `.py` desde la WebUI (*Sistema › Tools
AtlasGeo-AI*) o con `atlasgeo tools import`; ahí mismo las consultas y las quitas.

**Estándar de parámetros (obligatorio).** AtlasGeo lee los parámetros del código **sin ejecutarlo**: así propone los
datos de prueba y sabe cómo reutilizar la tool. Una tool cuyos parámetros no se declaran de esta forma no se guarda:

| Programa | Cómo se declaran los parámetros |
|---|---|
| **QGIS** | En `initAlgorithm`, `self.addParameter(QgsProcessingParameterX("INPUT", "Capa de polígonos"))`, con el nombre como texto o como constante de la clase (`INPUT = "INPUT"`) |
| **ArcGIS Pro** | En `getParameterInfo`, `arcpy.Parameter(name="in_features", displayName="...", datatype="...", parameterType="Required", direction="Input")`, con `name` como texto |
| **Metashape** | La lista literal `parameters = [{"name": "umbral", "type": "float", "description": "..."}]` |
| **RustGIS** | La lista literal `parameters = [{"name": "capa", "kind": "layer", "label": "..."}]` |

Las salidas no se piden al probarla: se escriben en una capa temporal. Cada programa trae su plantilla con esta forma
(`atlasgeo_tool_template`, `atlasgeo_tool_template_arcgis`, `atlasgeo_tool_template_metashape` y
`atlasgeo_tool_template_rustgis`). Comandos: [COMANDOS.md](COMANDOS.md#tools-del-toolbox-atlasgeo-ai-tools).

**Ficha de la tool (lo que el cerebro compara con tu pedido).** Atlas reutiliza una tool solo si lo que dice de sí
misma cubre al menos el 75 % de la tarea. Si cubre al menos el 60 %, la muestra entre las parecidas (hasta 5). Por eso
cada tool declara:

| Programa | Descripción | Tags | Versión (opcional) |
|---|---|---|---|
| **QGIS** | `shortHelpString()` | `tags()` | `VERSION = "1.0"` |
| **ArcGIS Pro** | `self.description` | `self.tags = [...]` | `self.version` |
| **Metashape / RustGIS** | `description` | `tags = [...]` | `version` |

- **Descripción:** qué hace, en una o dos frases.
- **Tags:** la operación y sus sinónimos (`polígono`, `entidad`; `valor`, `campo numérico`; `bbox`, `rectángulo
  envolvente`). Sin nombres de capas, lugares ni valores.
- **Parámetros:** cada uno con su descripción ("Capa de polígonos"). También se busca en ellas.

Lo que escribes manda: si mejoras la descripción o los tags a mano, el cerebro los toma al sincronizar, y Atlas no los
reescribe al corregir la tool. Si no hay tags, AtlasGeo deduce los algoritmos que llama la tool y los marca como
deducidos.

## Workflows

> **Lo que ya te salió bien, repetido siempre igual y sin gastar tokens.** Un workflow es una receta de procesamiento:
> AtlasGeo la ejecuta paso a paso con los parámetros guardados, sin que el LLM vuelva a razonar cada paso.

| Clase | Qué es | Dónde se crea |
|---|---|---|
| **Del programa** | El *Batch Process* de Metashape (`.xml`), un modelo de QGIS (`.model3`), una caja de ArcGIS Pro (`.atbx`/`.tbx`) o un modelo de ENVI Modeler (`.model`) | En ese programa, como siempre |
| **Receta de AtlasGeo** (`.atlas.json`) | Encadena herramientas de **uno o varios programas** (Earth Engine → RustGIS, Metashape → QGIS, una base PostGIS...) | La arma el LLM, la dibujas en la pestaña **Workflows** o la escribes tú |

- **Créala** pidiéndosela al LLM (*«guarda esto como receta»*) o dibujándola en el editor visual: cajas por programa,
  control de flujo (Switch, AND/OR, For, Notify, Stop, Script) y enlaces que pasan el resultado de una caja a la siguiente.
- **Ejecútala** con **▶ Ejecutar** o pidiéndosela al LLM. Corre en segundo plano dentro del gateway; las ramas de
  programas distintos corren en paralelo y cada caja muestra su estado con una luz.
- **Si falla un paso**, solo se saltan las cajas que dependen de él, y se retoma desde ese paso reutilizando lo que ya
  salió bien.

**Toda la guía** (el editor, cómo se pasan los datos con `${inputs...}`, `${steps...}`, `${workspace.path}` y
`${loop.item}`, cada caja de control, las cajas de código, el formato del `.atlas.json`, ejemplos completos, errores
frecuentes y comandos): [WORKFLOWS.md](WORKFLOWS.md).

## Lo que hace

1. **Consulta primero (Check-First).** Busca en el cerebro y en las herramientas si la tarea ya existe.
2. **Reutiliza.** Si hay una herramienta o un script validado, lo invoca con los parámetros.
3. **Crea solo si hace falta.** Escribe el script con su cabecera de contrato y lo valida en el sandbox.
4. **Se corrige.** Ante un fallo analiza el error y reintenta hasta 3 veces antes de reportarlo.
5. **Aprende.** El linaje de cada corrida queda en un registro; al cerebro solo van los errores y las lecciones, conectados a la tool, script o programa del que tratan.

## Arquitectura

```text
  Claude · Codex · Cursor · Gemini · opencode · Antigravity · …        (tu cliente LLM)
                          │   MCP (stdio)
                   atlasgeo-gateway   ← un daemon compartido: varias ventanas, un solo árbol de backends
                          │
   ┌──────────┬───────────┼──────────┬───────────┬────────────┐
  QGIS   ArcGIS Pro    ENVI      LiDAR      PostGIS     SpatiaLite · ODM · Metashape · Earth Engine · …
```

```text
atlasgeo_ai/
  gateway/        servidor MCP, daemon compartido, router, herramientas locales
  builtin_mcps/   qgis · arcgispro · envi · lidar · postgis · odm · metashape · remote_sensing · gee · rustgis
  brain/          cerebro (grafo JSONL), búsqueda e ingesta
  executor/       sandbox, inspector AST y guard SQL
  tools/          instalador, clientes LLM, configuración, workspaces
  views/          cli/ (atlasgeo) y webui/ (FastAPI + JS sin framework)
```

## Comandos

`atlasgeo <comando> --help` muestra las opciones de cada uno. La referencia completa, con todas las opciones y ejemplos, está en [COMANDOS.md](COMANDOS.md).

<details open>
<summary><b>Instalación y entorno</b></summary>

```bash
atlasgeo init                       # asistente: revisa tu equipo y eliges qué instalar
atlasgeo init --default             # instalación sin preguntas
atlasgeo doctor                     # diagnóstico de servidores, dependencias y binarios
atlasgeo detect                     # clientes LLM detectados y su configuración
atlasgeo setup list                 # clientes y rutas de configuración
atlasgeo setup --auto --client codex   # escribe el MCP de AtlasGeo en ese cliente
atlasgeo setup --manual [cliente]     # solo muestra el JSON para pegarlo a mano
atlasgeo setup --remove <cliente>   # quita AtlasGeo de ese cliente
atlasgeo setup --remove --all       # quita AtlasGeo de TODOS los clientes a la vez
atlasgeo uninstall                  # setup --remove --all + gateway stop --all + uv tool uninstall
atlasgeo install deps|spatialite|postgis|qgis|arcgis|rustgis|all   # un componente suelto
```
</details>

<details>
<summary><b>Gateway y panel</b></summary>

```bash
atlasgeo ui                         # panel web (dashboard, workflow, cerebro, LiDAR…)
atlasgeo gateway status             # daemon, clientes conectados, backends y últimas llamadas
atlasgeo gateway start              # levanta el daemon compartido
atlasgeo gateway stop [--all]       # lo apaga (--all cierra también relays, daemon y backends huérfanos de la instalación)
atlasgeo gateway restart            # stop + start
atlasgeo gateway reload             # recarga MCPs y configuración sin cortar las ventanas
```
</details>

<details>
<summary><b>Workspaces y proyectos</b></summary>

```bash
atlasgeo workspace create <nombre> [--path RUTA] [--utm 18S]   # crea una carpeta de trabajo y la registra
atlasgeo workspace add <ruta> [--alias X] [--utm 18S]         # registra una carpeta existente
atlasgeo workspace list                     # workspaces con su catálogo
atlasgeo workspace rescan [alias]           # vuelve a escanear
atlasgeo workspace put <alias> <archivos>  # copia archivos dentro del workspace
atlasgeo workspace files <alias> [--categoria C]   # archivos catalogados
atlasgeo workspace remove <alias>          # des-registra (no borra datos)
atlasgeo project list|resume|rm             # proyectos registrados
```
</details>

<details>
<summary><b>Datos y nube</b></summary>

```bash
atlasgeo spatialite add <ruta> --alias X     # archivos .sqlite / .db / .spatialite / .gpkg o carpeta .gdb (también list | remove | tables)
atlasgeo postgis add|list|remove|enable|extensions|schemas|tables   # conexiones PostGIS y qué contienen
atlasgeo migrate <origen> <destino> [--tablas T] [--esquema E]   # migra una BD espacial a una conexión PostGIS o a un .gpkg
atlasgeo preflight <base> <tabla> [--donde COND]   # geometrías inválidas del subconjunto e índices (solo lectura)
atlasgeo supabase status|connect|test|disconnect
atlasgeo mcp list|connect|disconnect|connections    # MCPs de terceros (p. ej. Supabase oficial)
atlasgeo gee status|login|project|verify|logout|install-js     # Google Earth Engine
atlasgeo ingest <archivos> [--destino auto|docs|skill] [--nombre X]   # Word/PDF/Excel/PPT/HTML → Markdown, sin LLM
```
</details>

<details>
<summary><b>Cerebro, skills y expertos</b></summary>

```bash
atlasgeo memory search "<tema>"             # consulta el cerebro antes de programar
atlasgeo memory save "<lección>" --tags a,b   # guarda una lección en tu cerebro de aprendizaje
atlasgeo brains status|list|stats           # estado de los dos cerebros y métricas
atlasgeo brains export <destino.zip>        # empaqueta el cerebro BASE
atlasgeo brains import <origen.zip>         # lo importa en otro entorno
atlasgeo brains import-obsidian <carpeta>   # importa notas .md a tu cerebro
atlasgeo skill add|list|remove|update       # skills personales
atlasgeo skill validate                     # fuentes, fechas y cifras citadas de las skills de fábrica
atlasgeo skill sync-brain                   # (mantenedores) sube las skills válidas al cerebro BASE
atlasgeo ingest <archivo> --base            # (mantenedores) guarda un documento en el cerebro BASE
atlasgeo experts list|show|install          # agentes expertos por software
atlasgeo capabilities [consulta] [--gaps]   # qué tareas GIS cubren las herramientas y cuáles faltan
```
</details>

<details>
<summary><b>Software de escritorio y LiDAR</b></summary>

```bash
atlasgeo arcgis install-addin|uninstall-addin|status   # puente en vivo con ArcGIS Pro
atlasgeo lidar info <nube.las>                         # puntos, CRS y clases
atlasgeo lidar classify <nube.las> [--method ml|ground|noise|vegetation] [-o salida]
atlasgeo lidar train <nubes.las> --name <modelo>      # entrena un modelo con nubes ya clasificadas
atlasgeo lidar models                                  # modelos guardados y GPU/CPU disponible
```
</details>

## Contribuir

Lee [CONTRIBUTING.md](CONTRIBUTING.md): cómo funciona AtlasGeo AI por dentro, cómo preparar el entorno y cómo añadir herramientas, skills y soporte para otros sistemas.

<details>
<summary>Entorno de desarrollo y pruebas</summary>

```bash
git clone https://github.com/LeoDev2p/AtlasGeo-AI && cd AtlasGeo-AI
uv sync --extra dev                  # añade --extra lidar --extra geo … según lo que toques
uv run pytest -q -p no:cacheprovider # suite completa (~3 min)
uv run ruff check atlasgeo_ai           # lint
```

- Los cambios para Linux y macOS son bienvenidos: el CI ejecuta los tests en Windows y la compatibilidad con otros
  sistemas está en progreso. Mantén el comportamiento de Windows intacto.
- Lo aprendido (lecciones, errores, scripts) va siempre al cerebro de aprendizaje del perfil; el cerebro BASE solo
  recibe skills y documentos (`skill sync-brain`, `ingest --base`).
</details>

## Licencia y créditos

Licenciado bajo la [Apache 2.0](LICENCE). Ver [NOTICE](NOTICE) para los componentes de terceros.
