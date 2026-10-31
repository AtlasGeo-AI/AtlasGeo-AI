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

ArcGIS Pro solo existe en Windows; en otros sistemas ese backend aparece como no disponible.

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

Todo lo necesario para empezar **viene incluido**: LiDAR (laspy, rasterio), machine learning (scikit-learn, xgboost), `geo` (geopandas, fiona, psycopg) y teledetección (STAC). No hay que instalar nada más.

- **GPU:** AtlasGeo detecta sola una GPU NVIDIA (RTX 3060, 5060, etc.) y entrena el ML de LiDAR en ella; sin GPU usa la CPU. No hay que configurar nada.
- **PDAL** (MDT calibrado y filtros SMRF/PMF/CSF): AtlasGeo busca el ejecutable `pdal` sola, en este orden: variable `ATLASGEO_PDAL_EXE`, el PATH, tu instalación de **QGIS/OSGeo4W** y conda. Si tienes QGIS, ya funciona. Si no tienes ninguno, instala QGIS o `conda install -c conda-forge pdal`.

El único extra que queda es `lidar-pdal`, solo para quien quiera la API de Python de PDAL (necesita `libpdal` nativo):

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
| **ENVI / IDL** | Tareas de teledetección sobre una sesión de ENVI. |
| **LiDAR** | Nubes LAS/LAZ: ruido, suelo, vegetación, ML, MDT/MDS/CHM. |
| **Remote sensing** | Búsqueda STAC, índices espectrales, máscaras de nubes y detección de cambios. |
| **Earth Engine** | Composites, series temporales y recetas en la nube de Google; lista, sube y borra tus assets; lista y sube scripts a tu Code Editor. |
| **PostGIS · SpatiaLite · GeoPackage** | Esquema, SQL espacial, índices, extents y migraciones. |
| **Supabase** | Proyecto en la nube (esquema, SQL, migraciones) vía AtlasGeo. |
| **ODM · Metashape** | Fotogrametría: ortomosaico, MDS/MDT y reportes. |
| **RustGIS** | Trabaja en la ventana abierta de RustGIS. |
| **Locales** | Memoria, workspaces, scripts validados, ingesta de documentos, reportes. |

### Earth Engine: del área a un GeoTIFF listo para usar

Todo el cálculo ocurre en los servidores de Google; tu equipo solo descarga el recorte final. Inicias sesión una vez
(botón «Conectar con Google» en el panel web o `atlasgeo gee login`) y cada **workspace** conserva su propia área de
interés (AOI) y su asset, así que no se mezclan entre proyectos.

**Cómo elige la imagen.** Si pides «una sola imagen con menos de X % de nubes», AtlasGeo no se rinde a la primera:

1. Busca escenas cuya nubosidad **de la escena completa** (el tile) sea menor que X %.
2. Si con ese criterio no queda ninguna, **repite la búsqueda midiendo las nubes solo sobre tu área** (`aoi_cloud`) y avisa
   de que cambió el criterio. Con áreas pequeñas es habitual que el tile esté nublado y tu zona esté despejada.
3. Si el área cae entre dos tiles, **suma automáticamente los tiles de la misma fecha** que la completan e informa la
   cobertura (`covered_pct`). Si aun así falta área, lo advierte en vez de entregar un mapa incompleto en silencio.

Puedes forzar un criterio con `cloud_scope`: `auto` (por defecto, lo anterior), `tile` o `aoi`. Cuando eliges una escena
concreta (`scene_ids`) o la mejor (`best_scene`), esa elección manda sobre el límite de nubes.

**Qué recibes.**

- **Recortado al AOI dentro de GEE**, antes de procesar: no hay que volver a recortar en QGIS, ArcGIS Pro ni ENVI. Fuera del
  polígono y bajo nubes el valor es nodata (`-9999` en índices, `0` en RGB), nunca ceros falsos.
- **Índices** (`ndvi`, `ndwi`, `mndwi`, `ndmi`, `nbr`, `savi`, `evi`) en `float32`, o bandas a elegir; **RGB en 8 bits**
  (`as_uint8`), cuatro veces más liviano y listo para mostrar.
- **CRS a tu medida:** vacío = WGS84, `workspace` = el EPSG UTM de tu workspace (para medir áreas y distancias) o un
  `EPSG:xxxxx` explícito.
- **Guardado en el workspace**, en `<workspace>/outputs/gee/`, con el sensor, el índice, la fecha y el tile en el nombre.
- **Sensores:** Sentinel-2, Landsat 8/9, MODIS (índices de vegetación), Sentinel-1 y tus propios assets.

**Herramientas.** `gee_status` (estado y AOI del workspace) · `gee_search` (escenas) · `gee_preview` (ver el resultado en
el mapa del panel web antes de descargar) · `gee_composite` (descarga) · `gee_timeseries` (serie por fecha, una fila por
día) · `gee_validate_output` (comprueba CRS, nodata y qué % de píxeles válidos hay dentro y fuera del AOI) ·
`gee_script` y `gee_list_recipes` (el código equivalente, en JavaScript para el Code Editor o en Python) ·
`gee_list_assets` · `gee_task_status` y `gee_download_export` · y, para gestionar tu cuenta, `gee_upload_asset`,
`gee_delete_asset`, `gee_list_code_editor_scripts` y `gee_push_script` (ver
[Earth Engine: tu cuenta desde AtlasGeo](#earth-engine-tu-cuenta-desde-atlasgeo)).

**Resultados grandes.** La descarga directa de Google admite hasta 48 MiB; si no cabe, AtlasGeo te dice qué `scale`
usar o exporta a tu **Google Drive** (`to_drive`). Esa exportación sigue corriendo en Google aunque termine la
conversación: su estado se ve en el panel web (Google Earth Engine → Exportaciones) y, cuando está `COMPLETED`,
`gee_download_export` la baja al workspace.

**Reproducible.** De cada ejecución se guarda solo su **código** (nunca los resultados) como receta reutilizable. Si
eliges escenas concretas, el código generado reproduce esas mismas imágenes.

> **A tener en cuenta:** `gee_timeseries` promedia los tiles de un mismo día y usa una resolución más gruesa por defecto
> (10× la nativa) para responder rápido; revisa los valores atípicos, pueden ser nubes que la máscara no atrapó.

### Earth Engine: tu cuenta desde AtlasGeo

AtlasGeo se conecta a tu cuenta de Google y te deja gestionar desde el panel web (Datos → Earth Engine), o pidiéndoselo al LLM:

| Qué | Cómo |
|---|---|
| **Conectar** | ⚙ *Conexión*: tu cuenta de Google, tu proyecto y (opcional) tu repositorio del Code Editor. |
| **Assets** | Lista tus assets, los ve en el mapa con un clic, sube vectores (`.geojson`, `.shp`, `.gpkg`, `.kml`, `.csv`) y GeoTIFF, y los elimina. |
| **Scripts** | Guarda JS y Python en tu perfil y sube scripts JS a tu Code Editor (carpeta `atlasgeo/`). |
| **Tareas y Drive** | Estado de exportaciones, subidas de assets y de scripts, y los archivos que llegaron a tu Drive. |

- El asset que ves en el mapa es el **activo para el LLM**. Hace falta elegir un workspace.
- **Nunca sobrescribe** un asset ni un script existente.
- Un GeoTIFF necesita un *bucket* de Cloud Storage tuyo. Un vector de más de ~8 MB se rechaza.
- Los scripts del Code Editor se manejan por git (Google no tiene API para ellos), con tu misma sesión de Earth Engine.

Herramientas nuevas: `gee_upload_asset` · `gee_delete_asset` (irreversible: se aprueba una a una) ·
`gee_list_code_editor_scripts` · `gee_push_script`.

### LiDAR: dos formas de obtener el suelo

| | **Calibración (MDT automático)** | **Machine learning** |
|---|---|---|
| Para qué | Obtener un **MDT** limpio sin puntos de control | **Clasificar** la nube (suelo, vegetación, edificios, ruido) |
| Cómo funciona | Perfila el terreno en una ventana pequeña, prueba varias configuraciones de los filtros de suelo de PDAL (**SMRF** y **CSF**) y elige la mejor por validación cruzada (aparta ~5 % del suelo, interpola con el resto y mide el error). La ganadora se aplica a toda la nube por teselas y se construye un TIN. | Gradient boosting sobre ~30 rasgos geométricos (altura sobre el suelo, forma local 3D, retornos, intensidad, color). Sin umbrales a mano. |
| Modos | Una calibración por zona; si una tesela tiene otro tipo de terreno, se recalibra sola (`adaptive`), y puede contrastar SMRF contra CSF (`consensus`). | **auto**: se auto-entrena con los puntos de los que está seguro. **Modelo guardado**: `atlasgeo lidar train` aprende de nubes ya clasificadas y se reutiliza en otras hojas. |
| Salida | Ráster MDT + informe de calidad por tesela (RMSE, P95, picos, huecos) | Nube clasificada + conteo por clase, métricas y confianza |
| Requiere | El ejecutable `pdal` (se detecta en QGIS/OSGeo4W, conda o PATH) | Nada extra; usa la GPU NVIDIA si la hay |

Además, `classify_ground` permite elegir directamente `smrf`, `pmf` o `csf` de PDAL; sin PDAL degrada a una heurística de grilla de laspy.

## Lo que hace

1. **Consulta primero (Check-First).** Busca en el cerebro y en las herramientas si la tarea ya existe.
2. **Reutiliza.** Si hay una herramienta o un script validado, lo invoca con los parámetros.
3. **Crea solo si hace falta.** Escribe el script con su cabecera de contrato y lo valida en el sandbox.
4. **Se corrige.** Ante un fallo analiza el error y reintenta hasta 3 veces antes de reportarlo.
5. **Aprende.** Registra el resultado, el linaje y las lecciones en tu cerebro de aprendizaje.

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
atlasgeo install deps|graphify|spatialite|postgis|qgis|arcgis|rustgis|all   # un componente suelto
atlasgeo update                     # refresca el grafo de conocimiento del código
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
atlasgeo spatialite add <ruta> --alias X     # archivos .db / .sqlite / .gpkg (también list | remove)
atlasgeo postgis add|list|remove|enable    # conexiones PostGIS (enable instala la extensión)
atlasgeo migrate <origen> <destino> [--tablas T] [--esquema E]   # migra una BD espacial a una conexión PostGIS
atlasgeo supabase status|connect|test|disconnect
atlasgeo mcp list|connect|disconnect|connections    # MCPs de terceros (p. ej. Supabase oficial)
atlasgeo gee status|login|project|verify|logout     # Google Earth Engine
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
atlasgeo graphify install|rm|list|update    # grafo de conocimiento del código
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
