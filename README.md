<h1 align="center">AtlasAI</h1>

<p align="center">
  <b>Un gateway MCP que conecta a tu LLM con el software GIS y de teledetección.</b><br>
  Herramientas listas para usar, memoria que se reutiliza y el mínimo de tokens.
</p>

<p align="center">
  <a href="https://github.com/LeoDev2p/AltasAI/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/LeoDev2p/AltasAI/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="MCP" src="https://img.shields.io/badge/protocol-MCP-6E56CF">
  <img alt="Plataforma: Windows" src="https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white">
  <img alt="Linux y macOS en progreso" src="https://img.shields.io/badge/Linux%20%7C%20macOS-en%20progreso-lightgrey">
  <img alt="Licencia Apache 2.0" src="https://img.shields.io/badge/license-Apache%202.0-D22128">
  <img alt="Versión 0.1.0" src="https://img.shields.io/badge/version-0.1.0-blue">
  <img alt="uv" src="https://img.shields.io/badge/built%20with-uv-DE5FE9">
</p>

<!--
  DEMO: graba un GIF corto (10-20 s) del panel "Workflow" mientras tu LLM ejecuta una tarea, guárdalo como
  docs/assets/demo.gif y descomenta la línea de abajo.

  <p align="center"><img src="docs/assets/demo.gif" alt="AtlasAI en acción" width="820"></p>
-->

```text
  Claude · Codex · Cursor · Gemini · opencode · Antigravity · …        (tu cliente LLM)
                          │   MCP (stdio)
                   atlas-gateway   ← un daemon compartido: varias ventanas, un solo árbol de backends
                          │
   ┌──────────┬───────────┼──────────┬───────────┬────────────┐
  QGIS   ArcGIS Pro    ENVI      LiDAR      PostGIS     SpatiaLite · ODM · Metashape · Earth Engine · …
```

El LLM **no programa** lo que ya existe: el gateway le ofrece más de 100 herramientas curadas y solo le deja escribir
código cuando ninguna sirve. Todo lo que se aprende queda en un cerebro propio (un grafo de conocimiento) y se reutiliza.

## Inicio rápido

```bash
uv tool install git+https://github.com/LeoDev2p/AltasAI   # instala atlas-ai y atlas-gateway
atlas-ai init                                              # revisa tu equipo y conecta tus clientes LLM
atlas-ai ui                                                # panel en http://127.0.0.1:8787
```

Abre tu cliente LLM y pídele una tarea: verá las herramientas de Atlas. `atlas-ai doctor` te dice qué falta.

> **Requiere:** Python 3.12+ y [uv](https://docs.astral.sh/uv/). Opcionales según lo que uses: QGIS, ArcGIS Pro, ENVI,
> PDAL, PostgreSQL/PostGIS, `mod_spatialite`.
> Extras: `uv tool install "atlasai[lidar,geo,remote_sensing] @ git+https://github.com/LeoDev2p/AltasAI"`
> (`lidar`, `lidar-pdal`, `lidar-ml`, `lidar-gpu`, `geo`, `remote_sensing`).

## Compatibilidad

| Sistema | Estado |
|---|---|
| **Windows 10/11** | Completo (es donde se desarrolla y se prueba). |
| **Linux** | En progreso: el núcleo es portable, falta verificarlo en CI. |
| **macOS** | Planeado. |

ArcGIS Pro solo existe en Windows; en otros sistemas ese backend aparece como no disponible.

## Qué obtienes

- **Herramientas, no código.** Geoproceso, teledetección, LiDAR, bases de datos espaciales y fotogrametría ya empaquetados como
  herramientas MCP. El LLM las reutiliza en vez de reescribirlas, y gasta menos tokens.
- **Varios clientes a la vez.** Claude, Codex, Cursor y otros comparten un solo daemon; cada ventana tiene su propio
  contexto y su workspace.
- **Workspaces obligatorios.** Cada sesión elige o crea un workspace antes de trabajar: nada se guarda fuera de él.
- **Cerebro propio.** Un grafo de conocimiento con dos capas: **BASE** (skills y documentos que distribuye el proyecto)
  y **APRENDIZAJE** (lo que aprende cada usuario: lecciones, errores, scripts; vive en `~/.atlasai`).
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
| **Earth Engine** | Composites, series temporales y recetas en la nube de Google. |
| **PostGIS · SpatiaLite · GeoPackage** | Esquema, SQL espacial, índices, extents y migraciones. |
| **Supabase** | Proyecto en la nube (esquema, SQL, migraciones) vía Atlas. |
| **ODM · Metashape** | Fotogrametría: ortomosaico, MDS/MDT y reportes. |
| **RustGIS** | Trabaja en la ventana abierta de RustGIS. |
| **Locales** | Memoria, workspaces, scripts validados, ingesta de documentos, reportes. |

## Comandos

`atlas-ai <comando> --help` muestra las opciones de cada uno.

<details open>
<summary><b>Instalación y entorno</b></summary>

```bash
atlas-ai init                       # asistente: revisa tu equipo y eliges qué instalar
atlas-ai init --default             # instalación sin preguntas
atlas-ai doctor                     # diagnóstico de servidores, dependencias y binarios
atlas-ai detect                     # clientes LLM detectados y su configuración
atlas-ai setup list                 # clientes y rutas de configuración
atlas-ai setup --auto --client codex   # escribe el MCP de Atlas en ese cliente
atlas-ai setup --manual [cliente]     # solo muestra el JSON para pegarlo a mano
atlas-ai setup --remove             # quita Atlas de los clientes
atlas-ai install deps|graphify|spatialite|postgis|qgis|arcgis|rustgis|all   # un componente suelto
atlas-ai update                     # refresca el grafo de conocimiento del código
```
</details>

<details>
<summary><b>Gateway y panel</b></summary>

```bash
atlas-ai ui                         # panel web (dashboard, workflow, cerebro, LiDAR…)
atlas-ai gateway status             # daemon, clientes conectados, backends y últimas llamadas
atlas-ai gateway start              # levanta el daemon compartido
atlas-ai gateway stop [--all]       # lo apaga (--all cierra también los relays de los clientes)
atlas-ai gateway restart            # stop + start
atlas-ai gateway reload             # recarga MCPs y configuración sin cortar las ventanas
```
</details>

<details>
<summary><b>Workspaces y proyectos</b></summary>

```bash
atlas-ai workspace create <nombre> [--path RUTA] [--utm 18S]   # crea una carpeta de trabajo y la registra
atlas-ai workspace add <ruta> [--alias X] [--utm 18S]         # registra una carpeta existente
atlas-ai workspace list                     # workspaces con su catálogo
atlas-ai workspace rescan [alias]           # vuelve a escanear
atlas-ai workspace put <alias> <archivos>  # copia archivos dentro del workspace
atlas-ai workspace files <alias> [--categoria C]   # archivos catalogados
atlas-ai workspace remove <alias>          # des-registra (no borra datos)
atlas-ai project list|resume|rm             # proyectos registrados
```
</details>

<details>
<summary><b>Datos y nube</b></summary>

```bash
atlas-ai spatialite add <ruta> --alias X     # archivos .db / .sqlite / .gpkg (también list | remove)
atlas-ai postgis add|list|remove|enable    # conexiones PostGIS (enable instala la extensión)
atlas-ai migrate <origen> <destino> [--tablas T] [--esquema E]   # migra una BD espacial a una conexión PostGIS
atlas-ai supabase status|connect|test|disconnect
atlas-ai mcp list|connect|disconnect|connections    # MCPs de terceros (p. ej. Supabase oficial)
atlas-ai gee status|login|project|verify|logout     # Google Earth Engine
atlas-ai ingest <archivos> [--destino auto|docs|skill] [--nombre X]   # Word/PDF/Excel/PPT/HTML → Markdown, sin LLM
```
</details>

<details>
<summary><b>Cerebro, skills y expertos</b></summary>

```bash
atlas-ai memory search "<tema>"             # consulta el cerebro antes de programar
atlas-ai memory save "<lección>" --tags a,b   # guarda una lección en tu cerebro de aprendizaje
atlas-ai brains status|mode|list|stats      # estado de los dos cerebros y métricas
atlas-ai brains export <destino.zip>        # empaqueta el cerebro BASE
atlas-ai brains import <origen.zip>         # lo importa en otro entorno
atlas-ai brains import-obsidian <carpeta>   # importa notas .md a tu cerebro
atlas-ai skill add|list|remove|update       # skills personales
atlas-ai skill validate                     # fuentes, fechas y cifras citadas de las skills de fábrica
atlas-ai skill sync-brain                   # (mantenedores) sube las skills válidas al cerebro BASE
atlas-ai ingest <archivo> --base            # (mantenedores) guarda un documento en el cerebro BASE
atlas-ai experts list|show|install          # agentes expertos por software
atlas-ai graphify install|rm|list|update    # grafo de conocimiento del código
atlas-ai capabilities [consulta] [--gaps]   # qué tareas GIS cubren las herramientas y cuáles faltan
```
</details>

<details>
<summary><b>Software de escritorio y LiDAR</b></summary>

```bash
atlas-ai arcgis install-addin|uninstall-addin|status   # puente en vivo con ArcGIS Pro
atlas-ai lidar info <nube.las>                         # puntos, CRS y clases
atlas-ai lidar classify <nube.las> [--method ml|ground|noise|vegetation] [-o salida]
atlas-ai lidar train <nubes.las> --name <modelo>      # entrena un modelo con nubes ya clasificadas
atlas-ai lidar models                                  # modelos guardados y GPU/CPU disponible
```
</details>

## Estructura

```text
atlas_ai/
  gateway/        servidor MCP, daemon compartido, router, herramientas locales
  builtin_mcps/   qgis · arcgispro · envi · lidar · postgis · odm · metashape · remote_sensing · gee · rustgis
  brain/          cerebro (grafo JSONL), búsqueda e ingesta
  executor/       sandbox, inspector AST y guard SQL
  tools/          instalador, clientes LLM, configuración, workspaces
  views/          cli/ (atlas-ai) y webui/ (FastAPI + JS sin framework)
```

## Contribuir

Lee [CONTRIBUTING.md](CONTRIBUTING.md): cómo funciona Atlas por dentro, cómo preparar el entorno y cómo añadir herramientas, skills y soporte para otros sistemas.

<details>
<summary>Entorno de desarrollo y pruebas</summary>

```bash
git clone https://github.com/LeoDev2p/AltasAI && cd AltasAI
uv sync --extra dev                  # añade --extra lidar --extra geo … según lo que toques
uv run pytest -q -p no:cacheprovider # suite completa (~3 min)
uv run ruff check atlas_ai           # lint
```

- Los cambios para Linux y macOS son bienvenidos: el CI ejecuta los tests en Windows y la compatibilidad con otros
  sistemas está en progreso. Mantén el comportamiento de Windows intacto.
- Lo aprendido (lecciones, errores, scripts) va siempre al cerebro de aprendizaje del perfil; el cerebro BASE solo
  recibe skills y documentos (`skill sync-brain`, `ingest --base`).
</details>

## Licencia

[Apache 2.0](LICENSE) · ver [NOTICE](NOTICE) para componentes de terceros.
