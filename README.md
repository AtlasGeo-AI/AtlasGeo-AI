> [Español](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/docs/i18n/es/README.es.md) | **English**

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/logo-dark.svg">
    <img alt="AtlasGeo AI" src="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/logo-light.svg" width="420">
  </picture>
</p>

<p align="center">
  <b>An MCP gateway connecting your LLM to GIS and remote sensing software.</b><br>
  Ready-to-use tools, reusable memory, and minimal token use.
</p>

<p align="center">
  <a href="https://github.com/AtlasGeo-AI/AtlasGeo-AI/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/AtlasGeo-AI/AtlasGeo-AI/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="QGIS" src="https://img.shields.io/badge/QGIS-589632?logo=qgis&logoColor=white">
  <img alt="ArcGIS Pro" src="https://img.shields.io/badge/ArcGIS Pro-2C7AC3?logo=arcgis&logoColor=white">
  <img alt="PostGIS" src="https://img.shields.io/badge/PostGIS-336791?logo=postgresql&logoColor=white">
  <img alt="Supabase" src="https://img.shields.io/badge/Supabase-3FCF8E?logo=supabase&logoColor=white">
  <img alt="Google Earth Engine" src="https://img.shields.io/badge/Earth%20Engine-4285F4?logo=googleearth&logoColor=white">
  <img alt="PDAL" src="https://img.shields.io/badge/PDAL-LiDAR-2D7DD2">
  <img alt="MCP" src="https://img.shields.io/badge/protocol-MCP-6E56CF">
  <img alt="Platform: Windows" src="https://img.shields.io/badge/platform-Windows-0078D4?logo=windows&logoColor=white">
  <img alt="Apache 2.0 License" src="https://img.shields.io/badge/license-Apache%202.0-D22128">
  <img alt="PyPI version" src="https://img.shields.io/pypi/v/atlasgeo-ai">
  <img alt="uv" src="https://img.shields.io/badge/built%20with-uv-DE5FE9">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#security-sandbox-and-limits">Security</a> ·
  <a href="#supported-software">Software</a> ·
  <a href="#databases">Databases</a> ·
  <a href="#atlasgeo-ai-tools">Tools</a> ·
  <a href="#workflows">Workflows</a> ·
  <a href="#commands">Commands</a>
</p>

> **Early development (v0.1.1).** AtlasGeo AI can make mistakes or change between versions.
> Review results before using them and work with copies of your data.

<p align="center"><img src="https://raw.githubusercontent.com/AtlasGeo-AI/AtlasGeo-AI/master/docs/assets/demo.gif" alt="AtlasGeo AI demo" width="800px"></p>

The LLM **does not write code** for tasks that already have a solution: the gateway offers more than 100 curated tools and only lets it write code when none of them can do the job. What it learns is saved in its own knowledge graph and reused.

## Quick Start

```bash
uv tool install atlasgeo-ai   # installs atlasgeo and atlasgeo-gateway
atlasgeo init                 # checks your computer and connects your LLM clients
atlasgeo ui                   # panel at http://127.0.0.1:8787
```

Open your LLM client and ask it to do a task: it will see AtlasGeo's tools. `atlasgeo doctor` tells you what is missing.
**QGIS:** install the **AtlasGeo AI** plugin from *Plugins → Manage and Install Plugins*.

## Why AtlasGeo AI

| Without AtlasGeo | With AtlasGeo |
|---|---|
| The LLM rewrites the same GIS script in every conversation. | More than 100 curated tools; it writes code only when none of them can do the job. |
| Each LLM client needs its own configuration for each software package. | One shared gateway: Claude, Codex, Cursor, and others use the same backends. |
| What the LLM learned is lost when the chat closes. | Its own brain stores and reuses lessons, errors, tools, and workflows. |
| Generated scripts run without control over what they touch. | A sandbox with AST validation and required workspaces: nothing is saved outside them. |
| High token use from context and repeated code. | Tools and memory instead of code: fewer tokens. |

## Requirements

| | Required | Optional |
|---|---|---|
| **Operating system** | Windows 10/11 (full support) | Linux in progress · macOS planned |
| **Base** | Python 3.12+ and [uv](https://docs.astral.sh/uv/) | [Git](https://git-scm.com/install/win), [Node.js](https://nodejs.org) (for Earth Engine) |
| **Software** | — | QGIS 4.0+, ArcGIS Pro 3.3+ (Windows only), ENVI 5.6+, Metashape Pro 2.2+, PDAL, PostgreSQL/PostGIS, RustGIS 0.3+ |

| LLM client | Status |
|---|---|
| Claude (desktop and Claude Code), Codex, opencode, Antigravity (IDE and CLI) | Tested |
| Cursor, Qwen, Cline, Copilot, Aider, Hermes | Detected and configurable, **not tested** |

## Installation

```bash
uv tool install atlasgeo-ai
atlasgeo init            # step-by-step setup (or `atlasgeo init --default` to skip prompts)
atlasgeo doctor          # checks servers, dependencies, and binaries
```

`init` installs what it detects on your computer: SpatiaLite, the ArcGIS Pro add-in, the ENVI extension, and the Metashape bridge. Items that need your details (PostGIS, Supabase, Earth Engine, Colab) are left pending with the command to configure them.

| Component | How to install it |
|---|---|
| **QGIS plugin** | From QGIS: *Plugins → Manage and Install Plugins → “AtlasGeo AI”*. It finds AtlasGeo automatically. |
| **ArcGIS Pro add-in** | `atlasgeo arcgis install-addin` (also run by `init`) |
| **ENVI extension** | `atlasgeo envi install-extension` (also run by `init`) |
| **Metashape bridge** | `atlasgeo metashape install-bridge` (also run by `init`) |
| **RustGIS plugin** | `atlasgeo rustgis install-plugin` |

**Extras** (not everyone needs them):
> **Installation of the LiDAR add-on with UV**
>
> If you install AtlasGeo AI using `uv tool`, run it in PowerShell
>
> ```powershell
> uv tool install --force "atlasgeo-ai[lidar]"
> ```
>
> If you already have other add-ons installed, include them to keep them.
> For example
>
> ```powershell
> uv tool install --force "atlasgeo-ai[lidar,lidar-pdal]"
> ```
>
> Restart AtlasGeo AI after installation.

| Extra | Purpose | Command |
|---|---|---|
| `lidar` | `.las`/`.laz` point clouds and ML on NVIDIA GPUs (laspy, lazrs, xgboost) | `uv tool install --force "atlasgeo-ai[lidar]"` |
| `lidar-pdal` | PDAL Python API (requires native `libpdal`) (opcional) | `uv tool install --force "atlasgeo-ai[lidar-pdal]"` |

Rasters, geopandas, scikit-learn, and STAC support are included. With the `lidar` extra, NVIDIA GPUs are detected automatically. The `pdal` executable is searched for in `ATLASGEO_PDAL_EXE`, PATH, your QGIS/OSGeo4W installation, and conda.

**Uninstall:** `atlasgeo uninstall` (removes AtlasGeo from LLM clients, stops the gateway, and uninstalls it). Your data in `~/.atlasgeo` is not deleted.

## How It Works

1. **Check first.** Search the brain and tools to see whether the task already exists.
2. **Reuse.** If a tool, script, or workflow exists, run it with your parameters.
3. **Find an algorithm.** Look for the native algorithm in the MCP server.
4. **Create only if needed.** Write code and validate it in the sandbox.
5. **Correct errors.** Analyze failures and retry up to three times before reporting them.
6. **Learn.** Record lineage in a log; save lessons and errors to the brain, connected to the relevant items.

| Component | What it is |
|---|---|
| **Workspace** | A project folder. Each session selects or creates one before working; outputs are saved there (`outputs/`). |
| **Global library** | Data folders shared by any workspace (DEM, imagery, point clouds, shapefiles, CSV, XLSX, scripts, and more). Read-only; files are not copied. |
| **Brain** | A graph with two layers: **BASE** (project skills and documents) and **LEARNING** (your lessons, errors, and references to your tools and workflows). |
| **Sandbox** | LLM code is reviewed before running and runs with limits ([Security](#security-sandbox-and-limits)). |
| **Gateway** | One shared daemon for multiple windows and clients, with one backend tree. |
| **Web panel** | Status, live workflow, brain, workspaces, databases, LiDAR, Earth Engine, Colab, and workflows. Listens only on `127.0.0.1`. |

**What is saved and where:**

| Reusable item | Where it goes |
|---|---|
| A process for QGIS, ArcGIS Pro, Metashape, or RustGIS | A **tool** in that program's AtlasGeo-AI toolbox ([Tools](#atlasgeo-ai-tools)) |
| A multi-step process | A **workflow** ([Workflows](#workflows)) |
| A script for another server | Only if you ask: in your Library's **script folder** (*Library → Use for scripts*), under `<server>/` |
| One-off code | Not saved; any resulting lesson goes to the brain |

<details>
<summary><b>Your profile: <code>~/.atlasgeo</code></b></summary>

| Folder | Contents |
|---|---|
| `.env`, `atlasgeo_config.json` | Program paths, databases, registered connections, Earth Engine and Colab settings |
| `biblioteca/` | Global library registry (your folders), LiDAR models, database backups |
| `binarios/` | `mod_spatialite` and the Earth Engine JavaScript client |
| `brain_learning/` | Your learning brain |
| `cache/` | Downloaded catalogs (safe to delete) |
| `gateway/` | Runtime state: daemon, bridges, sessions |
| `logs/` | One log per server and lineage (`lineage.jsonl`) |
| `skills/`, `tools/`, `workflows/`, `workspace/` | Skills, per-program tools, workflow registry, and workspace registry |

</details>

## Security: Sandbox and Limits

The LLM writes code only as a last resort. Anything it writes passes checks before it runs.

| Control | What it does |
|---|---|
| **Reuse first** | The gateway rejects `run_qgis_code`, `run_arcpy_code`, `run_idl_code`, `run_metashape_code`, `gee_run_code`, `colab_run_code`, and `validate_script` if the LLM has not first searched for a tool, script, or native algorithm. |
| **Code review (AST)** | Before execution, blocks `eval`/`exec`, `os.system`, `subprocess`, dynamic imports, `ctypes`, sockets (unless the script declares `# NETWORK: yes`), and deletions using absolute paths or `..`. Applies to `validate_script`, saved scripts, `run_qgis_code`, and `run_arcpy_code`. |
| **Sandbox** (`validate_script`) | Isolated temporary folder and environment without credentials or repository paths; removed when the run finishes. |
| **Limits** | 60 s runtime (max 300), 60 s CPU, 512 MB RAM, and 500 KB output. On a limit, the process and its children are stopped. |
| **Tested tools** | A tool is saved only if it works with test data (`test_parameters`); in Metashape, the test opens your `.psx` read-only. |
| **Workspaces** | Writes only inside your workspaces, never over original data. |
| **Global databases** | Writing requires your explicit authorization and creates a backup first. |
| **Destructive actions** | Deleting, overwriting, or closing programs requires confirmation. |

> **Honest limitation:** the sandbox does not isolate code from the operating system. Code runs as your user and could read files or use the network; AST review is a best-effort barrier, not a container. Review code before saving it as a tool, especially code imported from third parties (`atlasgeo tools import`).

Limits can be adjusted in `.env`: `ATLASGEO_SANDBOX_TIMEOUT`, `ATLASGEO_SANDBOX_MAX_TIMEOUT`, `ATLASGEO_SANDBOX_CPU_SECONDS`, `ATLASGEO_SANDBOX_MEM_MB`, and `ATLASGEO_SANDBOX_MAX_OUTPUT_BYTES`.

## Supported Software

| Software | What it does | Mode |
|---|---|---|
| [**QGIS**](#qgis) | Processing, layers, symbology, labels, and layouts | Live (plugin) or windowless |
| [**ArcGIS Pro**](#arcgis-pro) | Any `arcpy` tool, symbology, and layouts | Live (add-in) or windowless |
| [**ENVI / IDL**](#envi) | About 240 native remote sensing tasks | Live (extension) or windowless |
| [**Metashape**](#agisoft-metashape) | Full photogrammetry and the complete API | Live (bridge) or windowless |
| [**Earth Engine**](#google-earth-engine) | The full GEE catalog and Google's cloud computing | Cloud |
| [**Colab**](#google-colab) | Heavy Python workloads on your free Colab instance | Cloud |
| [**STAC catalogs**](#stac-catalogs) | Search and download Sentinel, Landsat, HLS, MODIS, and DEM data | No account |
| [**LiDAR**](#lidar) | LAS/LAZ point cloud classification and DTM/DSM/CHM | Local (extra) |
| [**Databases**](#databases) | SpatiaLite, GeoPackage, Geodatabase, PostGIS, and Supabase | Local or server |
| [**RustGIS**](#rustgis) | Work in the open RustGIS window | Live |

Each server follows the same pattern: **search → inspect parameters → run**. Custom code is the last resort. See [TOOLS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/TOOLS.md) for processing tools, their parameters, and return values.

### QGIS

The **AtlasGeo AI** plugin opens a local server (`127.0.0.1`, with a token) inside QGIS 3.22+ and QGIS 4+. When QGIS is not open, AtlasGeo uses QGIS without a window.

| Task | Tools |
|---|---|
| Search and run Processing algorithms | `search_geoprocessing_tools` · `get_algorithm_details` · `run_processing` (runs in the background so QGIS does not freeze) |
| Load and read data | `load_layer_from_path` · `load_layers` · `load_postgis_layer` · `get_project_context` · `get_layer_features` · `get_raster_info` |
| Format layers | `set_vector_symbology` · `set_raster_style` · `set_vector_labels` · `zoom_to_layer` |
| Print layout | `create_qgis_layout` · `add_qgis_layout_item` · `add_qgis_map_grid` · `export_qgis_layout` · `export_map_image` |
| Save | `export_layers_to_gpkg` (multiple vectors in one GeoPackage) · `save_project` · `remove_temporary_layers` |
| Models and tools | `qgis_run_model` (`.model3`) · `save_atlasgeo_tool` |
| Last resort | `run_qgis_code` |

- **Intermediate steps without files:** `TEMPORARY_OUTPUT` results remain as temporary project layers, and their IDs can be passed to the next step. Only the final product is written to disk.
- **PostGIS without exporting:** `load_postgis_layer` uses the connection saved in QGIS; the password never leaves QGIS.
- In the plugin, use **Ctrl+Alt+K** for the command palette. Configure the port and auto-start from the button menu.

### ArcGIS Pro

Windows only. Pro 3.3 or newer.

| | **Geoprocessing with `arcpy`** | **Live bridge (add-in)** |
|---|---|---|
| Requires | Pro installed and licensed (it does not need to be open) | Pro **open** with the *AtlasGeo AI Bridge* add-in |
| Runs | In the background, using your Pro Python | Inside your session; changes appear immediately |
| For | Any geoprocessing tool | Layers, symbology, labels, layouts, and saving |

| Task | Tools |
|---|---|
| Any `arcpy` tool | `list_arcpy_toolboxes` · `search_arcpy_tools` · `get_arcpy_tool_details` · `run_arcpy_tool` (reserves Spatial, 3D, and Image Analyst) |
| Common operations | `buffer_features` · `clip_features` · `project_features` · `create_feature_class` · `copy_dataset` · `define_raster_projection` · `georeference_raster` |
| `.aprx` projects | `list_map_layers` · `repair_data_sources` · `export_layout` (PDF, PNG, JPEG, TIFF) |
| Your open map | `load_layers_in_arcgis` (above the basemap) · `set_layer_symbology` · `set_raster_symbology` · `set_layer_labels` · `zoom_to_layer_arcgis` |
| Print layout | `create_arcgis_layout` · `add_map_surround` (legend, north arrow, scale) · `add_layout_text` · `add_map_grid` |
| Save and close | `save_arcgis_project` · `close_arcgis_pro` (asks for confirmation) · `export_layers_to_gpkg` |
| Models and tools | `arcgis_run_model` (`.atbx`/`.tbx`) · `save_atlasgeo_tool_arcgis` · `run_arcpy_code` (last resort) |
| Diagnostics | `health_check` · `ping_arcpy` · `arcgis_bridge_status` |

- Labels and text use a **white halo** by default (`halo_color`, `halo_size`, or `halo=false`).
- A destination `.gpkg` is created if it does not exist. Shapefiles do not support 64-bit integers; use `.gdb` or `.gpkg`.
- Without the bridge, `load_layers_in_arcgis` writes an `.aprx` and opens it in Pro.
- Deleting or overwriting asks for confirmation. Writes are limited to your workspaces.

| Your Pro version | Add-in | Included |
|---|---|---|
| 3.3 or newer | `AtlasBridge_net8.esriAddinX` (.NET 8) | Yes |
| 3.1–3.2 | `AtlasBridge_net6.esriAddinX` (.NET 6) | No: it must be compiled on a computer with that Pro version |

`atlasgeo arcgis install-addin` chooses the correct add-in. **Restart Pro** after installing it. If `arcgis_bridge_status` reports *outdated*, reinstall it.

### ENVI

Uses ENVI's native task catalog (`ENVITask`), read from your installation without opening ENVI (240 tasks in version 5.6).

| | **Your ENVI** | **Opened by AtlasGeo** | **Windowless** |
|---|---|---|---|
| When | ENVI is open with the *AtlasGeo Bridge* extension | ENVI is not open | `ENVI_PERSISTENT=0` in `.env` |
| What you see | Your window | ENVI without IDL Workbench | A new ENVI process per call |
| Closing | AtlasGeo never closes it | `envi_close_session` | Only the current session |

| Tool | What it does |
|---|---|
| `envi_check` | Checks the version, key tasks (FLAASH, QUAC, DOS), session, and extension. Run it first. |
| `search_envi_tasks` · `get_envi_task_details` · `run_envi_task` | Search (English works best), inspect parameters, and run a task |
| `envi_display` | Opens rasters in the ENVI view |
| `envi_run_model` | Runs an ENVI Modeler model (`.model`) |
| `prepare_landsat_for_envi` | Copies a Landsat 9 MTL as Landsat 8 metadata for ENVI versions that do not recognize it |
| `run_idl_code` | Unrestricted IDL code (last resort) |
| `envi_open_session` · `envi_close_session` | Opens or closes the AtlasGeo session |

- **Safe outputs:** without an output path, files go to `envi_outputs/` beside the input. It never overwrites without `overwrite=true` or writes over an input.
- **FLAASH is not an ENVI 5.6 task:** use QUAC or DOS.
- **One request at a time:** ENVI does not respond while a task is running. If it exceeds `timeout`, AtlasGeo does not kill it.
- **`run_idl_code` takes one statement per line** (ENVI runs in runtime mode). Put blocks on one line: `if n gt 0 then begin & a = 1 & endif`.
- **Landsat Collection 2 in ENVI 5.6.0:** ENVI cannot open its MTL. Use `BuildBandStack` + `ApplyGainOffset` with coefficients from the MTL, or edit a copy of the MTL (`GROUP = LANDSAT_METADATA_FILE` → `END_GROUP =L1_METADATA_FILE`).
- **Color palettes:** use `ColorSliceClassification` for indices that need colors and a legend.
- **The extension** adds *AtlasGeo Bridge (connect/disconnect)* to the extensions menu. If AtlasGeo opens ENVI and the extension is missing, it installs it first. `bridge_alive: False` when ENVI is closed is normal.

| ENVI version | Status |
|---|---|
| 5.6 (IDL 8.8) | **Tested** |
| 5.7, 6.x | Should work (the `.sav` is forward-compatible); not tested |
| 5.5 or older | Rebuild the extension: `python atlasgeo_ai/builtin_mcps/envi/bridge/build.py` |
| ENVI Classic | Not supported |

Optional `.env` variables: `ENVI_HOME`, `ENVI_IDL_EXE`, `ENVI_TASK_DIRS`, `ENVI_USER_EXTENSIONS_DIR`, `ENVI_PERSISTENT=0`.

### Agisoft Metashape

Full Metashape Pro and its API. Detected in `Program Files\Agisoft\Metashape*` (or via `METASHAPE_EXE`). Tested with version 2.2.1.

| | **Your window** | **Windowless** |
|---|---|---|
| When | Metashape is open with the *AtlasGeo Bridge* | No connected window, or when requested with `target` |
| Safety | Never discards changes or closes your window | Does not touch your window |

| Task | Tools |
|---|---|
| Diagnostics and session | `metashape_check` · `metashape_open_session` · `list_photos` |
| Projects | `metashape_project_info` · `metashape_open_project` · `metashape_create_project` · `metashape_import_raster` |
| Processing | `metashape_run_stage` (add_photos, align, optimize, depth_maps, point_cloud, mesh, texture, tiled_model, dem, orthomosaic, classify_ground, export) · `process_photos` (all at once) |
| Long-running jobs | `get_job_status` · `list_jobs` · `cancel_job` |
| Your workflows | `metashape_run_workflow` (your *Batch Process* `.xml`, unchanged and resumable) |
| Control points | `metashape_import_markers` · `metashape_detect_markers` · `metashape_quality` (control-point RMSE and checks) |
| Multispectral | `metashape_calibrate_reflectance` · `metashape_export_index` · `metashape_export_bands` |
| Full API | `search_metashape_api` · `get_metashape_api_details` · `call_metashape_method` · `run_metashape_code` |
| Tools | `save_atlasgeo_tool_metashape` · `run_metashape_tool` |

**Coordinates and elevations** (*Workspaces → Settings → Photogrammetry*):

| Option | When to use it |
|---|---|
| **UTM only** (default) | Elevations remain as recorded in the photos. |
| **UTM + EGM2008** | Your photos have **ellipsoidal** elevations and you need heights above sea level. |
| **Fixed calibration** | Nadir-only flights without control points: prevents focal length from flattening the DEM. |

- Cameras are converted to UTM when loaded: the requested `crs_epsg` → the chunk CRS → the workspace UTM zone.
- If your drone already reports elevations above sea level, use *UTM only*; EGM2008 would apply the correction twice.
- EGM2008 belongs in `C:\Program Files\Agisoft\Metashape Pro\geoids\` (download it from agisoft.com → *Geoids*).
- **GCPs:** AtlasGeo imports the CSV and detects Agisoft coded targets. You must place common targets yourself in 4–6 photos per point. Fixed RTK does not require GCPs, but 2–3 check points are recommended.
- **Focal length drift:** if it exceeds 25% relative to EXIF in a workflow, the step fails without saving and asks for fixed calibration.
- The project must be saved as `.psx` before importing rasters.
- When a workflow finishes, the Metashape PDF report and AtlasGeo summary are saved beside the `.psx`.

### Google Earth Engine

All computation runs in Google. Only the **final result** reaches your computer.

| Task | Tools |
|---|---|
| Status and catalog | `gee_status` · `gee_catalog` (collection details: bands, scale, quality) · `gee_search` |
| Analyze | `gee_run_code` (LLM-generated code or a script from your Code Editor) |
| Preview before download | `gee_preview` (temporary layer in the panel viewer) |
| Export | `gee_export` (TIFF, COG, Shapefile, GeoJSON, CSV, KML, GeoPackage, and more to a workspace, Drive, Cloud Storage, or asset) · `gee_task_status` · `gee_download_export` · `gee_validate_output` |
| Assets | `gee_list_assets` · `gee_upload_asset` · `gee_delete_asset` (irreversible; approve each one) |
| Code Editor scripts | `gee_list_code_editor_scripts` · `gee_push_script` · `gee_move_script` · `gee_delete_script` · `gee_follow_repo` |

- **Clip to the AOI inside GEE** and reproject to WGS84, the workspace UTM zone, or the EPSG code you specify.
- **Cloud masking** for any sensor using its quality band (or Cloud Score+ for Sentinel-2).
- **Explicit nodata:** `-9999` outside the AOI and under clouds; never use false zeros.
- **No built-in analysis presets:** write indices, composites, and classifications in a script and reuse them there.
- **Script standard:** `var aoi = AOI;`, put variable values in `PARAMS` (dates, cloud cover, `scale`), and put results in `EXPORT` (`var EXPORT = {ndvi: ndvi};`).
- **Direct downloads** up to 48 MiB per file; larger exports continue through Drive at `My Drive/AtlasGeo-AI/GEE/<name>/`.
- **Preview:** temporary Google tiles (expire after hours) using the `Map.addLayer` styling. The inspector (ⓘ) shows each layer's value at a point. Nothing is downloaded.
- **Uploading a GeoTIFF as an asset** requires your own Cloud Storage bucket; vectors do not.

| In the panel editor | What it does |
|---|---|
| **Run** | Runs the script over the workspace area and shows each `EXPORT` on the map (does not download it). |
| **Download** | Runs the script and downloads each `EXPORT` to `<workspace>/outputs/gee/`. |
| **Export** | Runs the script and exports each `EXPORT` to your Google Drive. |
| **Save** | Saves it in your Code Editor repository (`repo/folder/name`). |

**Connect:** *Data → Earth Engine → Connection → Connect with Google* (or `atlasgeo gee login`), then set your Google Cloud project (`atlasgeo gee project <id>` and `atlasgeo gee verify`). Earth Engine code is written in **JavaScript**, as in the Code Editor. It needs [Node.js](https://nodejs.org) and `atlasgeo gee install-js` (or the *Install JS client* button). See [COMMANDS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/COMMANDS.md#google-earth-engine-gee) for Code Editor repositories and JavaScript tools.

### Google Colab

Python on **your** Colab instance (a free account is enough) for spatial analysis, statistics, models, and Earth Engine in Python.

| Feature | How it works |
|---|---|
| **One shared machine** | You (the panel), the LLM, and workflows use the same kernel; variables stay alive. |
| **Colab-style outputs** | Text, errors, plots, tables, and maps appear in *Remote Sensing → Colab*. |
| **Text cells** | Markdown between code cells makes the notebook read like a report. |
| **Machine files** | Browse, upload inputs, and download products to `outputs/colab` without overwriting. |
| **CPU, GPU, or TPU** | Depends on your account; the LLM uses CPU unless you allow more. |
| **Automatic shutdown** | After 30 minutes of inactivity (configurable) and when the panel closes. |
| **Send your data to the kernel** | Use “＋ Layer” to send data from your databases (only the filtered subset), a workspace, or the library, already in the workspace UTM CRS. |
| **Back to your GIS** | “Layers” downloads a layer to `outputs/colab` and opens it in QGIS or ArcGIS Pro. |
| **Geospatial warnings** | Different CRSs, missing CRS, measurements in degrees, or invalid geometries. |
| **Technical report** | HTML with text, code, results, and lineage, ready to save as PDF. |
| **Notebook to tool** | Save successful cells as a tool with `PARAMS` in `~/.atlasgeo/tools/colab`. |
| **Earth Engine ready** | Every kernel has `ee` initialized with your project. |

**Drive** (`My Drive/AtlasGeo-AI/colab`): anything you save there persists after shutdown.

| Action | What it does |
|---|---|
| ↥ | Copies a file or folder from Drive to the machine. |
| ⬇ | Downloads it to the workspace. |
| 👁 | Hides a folder in AtlasGeo (does not change anything in Drive). |
| `.ipynb` notebooks | Saved with their outputs; use **New**, **Open from Drive**, or open them in Colab web. |

AtlasGeo only sees what it saved in that folder and never overwrites your originals.

**Connect:** *System → Settings → Google Colab → Connect with Google* (a separate session from Earth Engine), enable the Colab and Drive APIs, and click **Connect** in *Remote Sensing → Colab*. Widgets are visible and interactive, but their Python callbacks do not run.

**Tools:** `colab_status` · `colab_connect` · `colab_run_code` · `colab_files` · `colab_upload` · `colab_download` · `colab_drive_list` · `colab_drive_save` · `colab_drive_load` · `colab_drive_download` · `colab_send_layer` · `colab_layers` · `colab_get_layer` · `colab_report` · `colab_save_script` · `colab_scripts` · `colab_remove_script` · `colab_run_script` · `colab_interrupt` · `colab_restart` · `colab_stop`.

### STAC Catalogs

Search, download, and prepare imagery from public catalogs **without an account**. It reads only the window covering your area (COG). Your GIS calculates indices using the `teledeteccion-optica-preproceso-indices` skill.

| Sensor | earth-search (AWS) | Planetary Computer |
|---|---|---|
| Sentinel-2 L2A · L1C | ✔ · ✔ (L1C: paid bucket) | ✔ L2A |
| Landsat 8/9 C2 L2 · L1 | ✔ L2 (paid bucket) | ✔ L2 · L1 |
| Sentinel-1 GRD · RTC | ✔ GRD (paid bucket) | ✔ GRD · RTC |
| HLS L30 · S30 | — | ✔ |
| MODIS | — | ✔ |
| DEM (Copernicus, NASADEM, ALOS) | ✔ | ✔ |

| Tool | What it does |
|---|---|
| `list_stac_collections` · `search_stac` | Lists collections and scenes by area, dates, and cloud cover (reports whether a scene covers your area). |
| `download_assets` | Downloads bands clipped to the bounding box, in parallel and on the same grid. |
| `download_scene` | Downloads the full scene with metadata (MTL, SAFE) for calibration in ENVI. |
| `apply_cloud_mask` | SCL (Sentinel-2), QA_PIXEL (Landsat), or Fmask (HLS). |
| `merge_rasters` · `clip_raster` | Mosaics (reprojects if the UTM zone changes) and clips rasters. |

Accepts the URL of **any STAC catalog**. For analysis, use Level 2 products (L2A, C2 L2, RTC, HLS).

### LiDAR

Classifies drone or aircraft point clouds and creates **DTM, DSM, and CHM**. Extra: `uv tool install --force "atlasgeo-ai[lidar]"`.

| Tool | What it does |
|---|---|
| `las_info` · `point_density` · `las_preview` | Reports points, CRS, classes, density, and a 3D view. |
| `classify_ground` (smrf, pmf, csf) · `classify_noise` · `classify_vegetation` | Standard classification. |
| `classify_ml` · `train_lidar_model` · `list_lidar_models` | Machine learning (uses an NVIDIA GPU if available). |
| `generate_dem` · `canopy_height_model` | Creates DTM/DSM using TIN and CHM. |
| `filter_points` · `clip_points` | Filters and clips points. |

| Cloud option | Advantages | Disadvantages |
|---|---|---|
| **Thinned** (default) | Fast, low RAM use | Facets at fine resolutions |
| **Full** | Better DTM | Slower, more RAM |
| **Tiled** (~500 m) | Bounded RAM for any cloud | Minor differences at tile edges |

| Method | How it works | Use it for |
|---|---|---|
| **Calibrated** | Profiles terrain, tests several SMRF and CSF settings, and chooses the best with cross-validation | The **DTM** (ground without control points) |
| **Machine learning** | Gradient boosting with about 30 features per point; automatic mode or a trained model | Quickly classifying clouds similar to the training data |

- In the panel's LiDAR tab, draw **zones** and process them one at a time. Results go directly to the workspace without overwriting. Check disk space and RAM first.
- DTM **resolution** should be equal to or larger than the average spacing between ground points (reported at the end).
- **Limits:** water is not classified; buildings are a geometric approximation; ground under very dense vegetation is interpolated; the cloud must use a projected CRS in meters.
- An ML model performs well only on clouds from the **same sensor type and density**. Use the *Calibrated* ground method for a DTM.
- Fills **ASPRS classes**: noise (7), buildings (6), low/medium/high vegetation (3/4/5), and unclassified (1).
- DTM generation with the full cloud stops if estimated memory use exceeds 80% of free RAM; use tiles instead.

### RustGIS

Work in the open RustGIS window (MCP Relay active, Ctrl+K). `atlasgeo install rustgis` registers `rustgis-cli`; `atlasgeo rustgis install-plugin` adds the AtlasGeo-AI plugin to its toolbox. Tools: RustGIS MCP Relay tools with the `rustgis_` prefix · `run_rustgis_tool` · `save_atlasgeo_tool_rustgis`.

## Databases

> Save, query, and move layers between files, your PostgreSQL server, and the cloud **without sending rows through the LLM**.

| Engine | Use | How to connect |
|---|---|---|
| **SpatiaLite / GeoPackage** (`.sqlite`, `.gpkg`) | One file is your database | *Data → Local* or `atlasgeo spatialite add` |
| **Geodatabase** (`.gdb`) | Your ESRI data, **read-only**, read directly with GDAL (no copies) | *Data → Local* or `atlasgeo spatialite add` |
| **PostGIS** | Large volumes or multiple users | *Data → Remote* or `atlasgeo postgis add` |
| **Supabase** | PostGIS in the cloud | *Data → Remote → Supabase* |

| Task | Tools |
|---|---|
| Files (SpatiaLite, GeoPackage, `.gdb`) | `spatial_db_list` · `spatial_db_schema` · `spatial_db_query` (use `attach` to join databases) · `spatial_db_extent` · `spatial_db_create_index` · `spatial_db_write` |
| PostGIS and Supabase | `postgis_conn_list` · `postgis_conn_schema` · `postgis_conn_query` · `enable_extension` |
| PostGIS server configured in `.env` | `execute_read_query` · `execute_write_query` · `spatial_join` · `spatial_buffer_search` · `find_nearest_neighbors` · `cluster_points_dbscan` · `validate_and_fix_geometries` · `reproject_geometry_column` · `create_spatial_index` … |
| Between databases and workspaces | `db_migrate` · `db_extract_layer` · `db_create` · `db_save_layers` |
| Before operations | `geometry_preflight` (invalid geometries and indexes for the subset) |

- **Migrate in any direction** (file ⇄ server ⇄ GeoPackage). Review the plan first; nothing is written without confirmation: `atlasgeo migrate field supabase --ejecutar`.
- **Global databases** can live anywhere (outside a workspace) and are read-only to the LLM. Writes require your authorization and create a backup.
- **Passwords are not sent to the LLM:** it only knows the connection name.
- **PostGIS extensions** (raster, topology, 3D, pgRouting, H3): *Data → Remote → Extensions* or `atlasgeo postgis extensions`.
- A `.gdb` cannot be written to or joined with another database in the same query; migrate the layer to a GeoPackage.
- **Supabase for the LLM** (optional): `atlasgeo supabase connect --project-ref <ID>` (read-only unless `--allow-write`) or the official MCP using `atlasgeo mcp connect`. Use one method only.

## AtlasGeo-AI Tools

> A reusable process saved with its parameters in your program's **AtlasGeo-AI** toolbox. Next time, it runs without being programmed again.

| Program | Where to find it | How to run it |
|---|---|---|
| QGIS | *Processing Toolbox → AtlasGeo-AI* | `run_processing('atlasgeoai:<name>')` |
| ArcGIS Pro | *Catalog → AtlasGeo-AI.pyt* | `run_arcpy_tool(toolbox='atlasgeoai', tool_name='<name>')` |
| Metashape | *AtlasGeo-AI → Tools* menu | `run_metashape_tool(tool='<name>')` |
| RustGIS | *Plugins → AtlasGeo-AI* | `run_rustgis_tool(tool='<name>')` |
| Colab | Colab tab | `colab_run_script(script_id='<name>')` |

- A tool is tested with test data before it is saved; if it fails, it is not installed.

**Required tool metadata.** Each tool declares in its code what it is and what it does. AtlasGeo reads this **without running** the code, and the brain compares it with your request to decide whether to reuse it:

| Field | QGIS | ArcGIS Pro | Metashape | RustGIS | Earth Engine | Colab |
|---|---|---|---|---|---|---|
| **Name** (= `script_id`) | `name()` | class name | class name | class name | `repo/folder/name` path | when saved |
| **Display name** | `displayName()` | `self.label` | `label` | `label` | — | — |
| **Short description** | `shortHelpString()` | `self.description` | `description` | `description` | first `// ...` line | `--description` when saved |
| **Tags** | `tags()` | `self.tags` | `tags` | `tags` | `// tags: ...` line | — |
| **Parameters** | `addParameter(...)` in `initAlgorithm` | `arcpy.Parameter(name=...)` in `getParameterInfo` | `parameters` list (`type`) | `parameters` list (`kind`) | `PARAMS` | `PARAMS` |
| **Version** (optional) | `VERSION` | `self.version` | `version` | `version` | — | — |
| **Group** (optional) | `group()` + `groupId()` | `self.group` | `group` | not supported | repository folder | — |

- **Description:** what it does, in one or two sentences. **Tags:** the operation and its synonyms (`polygon`, `feature`; `bbox`, `bounding rectangle`), without layer names, places, or values. **Each parameter** needs a description (for example, “Polygon layer”).
- The brain reuses a tool if it covers **75%** of the task and shows it as similar starting at **60%**.
- **Your edits take precedence:** descriptions and tags you edit manually are not overwritten when a tool is corrected. If there are no tags, AtlasGeo infers the algorithms it calls.
- Templates: `atlasgeo_tool_template`, `atlasgeo_tool_template_arcgis`, `atlasgeo_tool_template_metashape`, `atlasgeo_tool_template_rustgis`.
- Import, inspect, and remove tools in *System → AtlasGeo-AI Tools* or with `atlasgeo tools`.

**Scripts for other servers** (ENVI, LiDAR, STAC, and others), when you ask to save them, use this contract header:

```python
# ============================================================================
# SCRIPT_ID: ndvi_from_bands
# DESCRIPTION: Calculates NDVI from the red and near-infrared bands of a raster.
# INPUTS: {"raster": "str path to a multiband raster", "red_band": "int", "nir_band": "int"}
# OUTPUTS: {"ndvi": "str path to the output GeoTIFF"}
# DEPENDENCIES: [rasterio, numpy]
# EPSG_TARGET: same as the input raster
# ============================================================================
```

### Tool Structure

Everything that changes between uses must be a **parameter**: do not hard-code paths, dates, or layer names. Each program has its own format:

<details>
<summary><b>QGIS</b>: a <code>QgsProcessingAlgorithm</code> class</summary>

```python
from qgis.core import (QgsFeatureSink, QgsProcessing, QgsProcessingAlgorithm,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFeatureSource)


class CopyFeatures(QgsProcessingAlgorithm):
    VERSION = "1.0"                      # optional
    INPUT, OUTPUT = "INPUT", "OUTPUT"

    def name(self):            return "copy_features"          # = script_id; id: atlasgeoai:copy_features
    def displayName(self):     return "Copy features"
    def group(self):           return "Vectors"                 # optional (with groupId)
    def groupId(self):         return "vectors"
    def shortHelpString(self): return "Copies features from one vector layer to a new layer."
    def tags(self):            return ["copy", "duplicate", "features", "vector"]
    def createInstance(self):  return CopyFeatures()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Input layer", [QgsProcessing.SourceType.TypeVectorAnyGeometry]))
        self.addParameter(QgsProcessingParameterFeatureSink(self.OUTPUT, "Output"))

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

Run it with `run_processing(algorithm='atlasgeoai:copy_features', parameter={...})`.
</details>

<details>
<summary><b>ArcGIS Pro</b>: a Python toolbox class (<code>getParameterInfo</code> + <code>execute</code>)</summary>

```python
import arcpy


class copy_features(object):                  # the class name matches the tool
    def __init__(self):
        self.label = "Copy features"
        self.group = "Vectors"                # optional
        self.description = "Copies features from a layer to a new feature class."
        self.tags = ["copy", "duplicate", "features"]
        self.version = "1.0"                   # optional
        self.canRunInBackground = False

    def getParameterInfo(self):
        entrada = arcpy.Parameter(name="in_features", displayName="Input layer", datatype="GPFeatureLayer",
                                  parameterType="Required", direction="Input")
        salida = arcpy.Parameter(name="out_features", displayName="Output", datatype="DEFeatureClass",
                                 parameterType="Required", direction="Output")
        return [entrada, salida]

    def execute(self, parameters, messages):
        in_features, out_features = (p.valueAsText for p in parameters)
        arcpy.management.CopyFeatures(in_features, out_features)
        arcpy.AddMessage("Done")
```

Run it with `run_arcpy_tool(toolbox='atlasgeoai', tool_name='copy_features', params={...})`.
</details>

<details>
<summary><b>Metashape</b>: <code>parameters</code> + <code>execute(self, ctx, params)</code></summary>

```python
class check_alignment(object):
    label = "Check alignment"
    group = "Quality"                       # optional: AtlasGeo-AI > Tools > Quality submenu
    description = "Reports whether the chunk has enough aligned cameras."
    tags = ["alignment", "cameras", "quality"]
    version = "1.0"                          # optional
    writes = False                            # True if it modifies the project (only then can it be saved)
    parameters = [
        {"name": "min_pct", "type": "float", "default": 80.0,
         "description": "Minimum percentage of aligned cameras."},
    ]

    def execute(self, ctx, params):           # ctx.Metashape, ctx.doc, ctx.chunk, ctx.progress(pct)
        cams = list(ctx.chunk.cameras)
        ok = [c for c in cams if c.transform is not None]
        pct = 100.0 * len(ok) / len(cams) if cams else 0.0
        return {"aligned_pct": round(pct, 1), "ok": pct >= params["min_pct"]}
```

Parameter types: `str`, `path`, `int`, `float`, `bool`. Run it with `run_metashape_tool(tool='check_alignment', params={...})`.
</details>

<details>
<summary><b>RustGIS</b>: <code>parameters</code> with <code>kind</code> + <code>execute(self, ctx, params)</code></summary>

```python
class count_by_field:
    label = "Count by field"
    description = "Counts layer features by the values in a field."
    tags = ["count", "group", "field"]
    parameters = [
        {"name": "capa", "kind": "vectorLayer", "label": "Layer", "description": "Layer to summarize"},
        {"name": "campo", "kind": "field", "label": "Field", "description": "Field used for grouping"},
    ]

    def execute(self, ctx, params):           # ctx.features(name) returns GeoJSON in EPSG:4326
        conteo = {}
        for f in ctx.features(params["capa"]):
            clave = (f.get("properties") or {}).get(params["campo"])
            conteo[clave] = conteo.get(clave, 0) + 1
        return {"messages": [f"{k}: {n}" for k, n in sorted(conteo.items(), key=str)]}
```

`kind`: `layer`, `vectorLayer`, `polygonLayer`, `pointLayer`, `field`, `numericField`, `number`, `text`, `choice`, `bool`, `file`. Python standard library only.
</details>

<details>
<summary><b>Earth Engine</b>: an analysis (<code>AOI</code> · <code>PARAMS</code> · <code>EXPORT</code>) and a tool (<code>exports.</code>)</summary>

An **analysis** lives in your Code Editor repository. AtlasGeo sets the area (`AOI`) and `PARAMS`:

```javascript
// Mean NDVI for the period over the area
// tags: ndvi, vegetation, index
var PARAMS = (typeof PARAMS !== 'undefined') ? PARAMS : {"date_start": "2024-01-01", "date_end": "2024-03-31", "cloud_max": 20, "scale": 10};
var aoi = AOI;                                 // in the Code Editor, replace with your geometry

var nubes = require('users/<user>/AtlasGeo-AI:preproceso/nubes');
var img = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(aoi).filterDate(PARAMS.date_start, PARAMS.date_end)
  .map(nubes.sentinel2.preparar).median().clip(aoi);
var ndvi = img.normalizedDifference(['nir', 'red']).rename('ndvi');

Map.addLayer(ndvi, {min: 0, max: 1, palette: ['brown', 'yellow', 'green']}, 'NDVI');   // styling only
var EXPORT = {ndvi: ndvi};                     // what AtlasGeo displays, downloads, or exports
```

A **tool** is a module with `exports.` (and without `EXPORT`) in the `AtlasGeo-AI` repository. Analyses import it with `require`:

```javascript
// Mask Sentinel-2 clouds and shadows using the SCL band
// tags: clouds, mask, sentinel-2
exports.preparar = function (img) {
  var scl = img.select('SCL');
  var limpio = scl.neq(3).and(scl.neq(8)).and(scl.neq(9)).and(scl.neq(10));
  return img.updateMask(limpio).divide(10000);
};
```
</details>

<details>
<summary><b>Colab</b>: a literal <code>PARAMS</code> dictionary</summary>

```python
PARAMS = {"capa": "parcelas", "distancia_m": 50}      # values that change between runs

gdf = globals()[PARAMS["capa"]]                         # a layer sent with “＋ Layer”
zona = gdf.to_crs(gdf.estimate_utm_crs()).buffer(PARAMS["distancia_m"])
print(f"Total area: {zona.area.sum() / 10_000:.1f} ha")
```

Save it from the cells that worked and run it with `colab_run_script(script_id='...', params={...})`, changing only the specified `PARAMS` values.
</details>

## Workflows — Experimental

> Repeat what already worked the same way every time, **without spending tokens**: AtlasGeo runs the recipe step by step.

| Type | What it is | Where it is created |
|---|---|---|
| **Program workflow** | Metashape *Batch Process* (`.xml`), QGIS model (`.model3`), ArcGIS Pro toolbox (`.atbx`/`.tbx`), or ENVI model (`.model`) | In that program |
| **AtlasGeo recipe** (`.atlas.json`) | Chains tools from **one or more programs** | The LLM builds it, you draw it in the **Workflows** tab, or you write it |

- **Create it** by asking the LLM or using the visual editor: boxes by program and flow control (Switch, AND/OR, For, Notify, Stop, Timer, Script).
- **Run it** with **▶ Run** or from chat. It runs in the gateway; branches for different programs run in parallel.
- **If a step fails**, resume from that step and reuse earlier successful results.
- **Long processes:** token-free watch mode wakes the LLM only when a step fails, gets stuck, or finishes.

Full guide (editor, `${...}` references, boxes, format, and examples): [WORKFLOWS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/WORKFLOWS.md).

## Architecture

```text
  Claude · Codex · Cursor · Gemini · opencode · Antigravity · …        (your LLM client)
                          │   MCP (stdio)
                   atlasgeo-gateway   ← one shared daemon: multiple windows, one backend tree
                          │
   ┌──────────┬───────────┼──────────┬───────────┬────────────┐
  QGIS   ArcGIS Pro    ENVI      LiDAR      PostGIS     Metashape · Earth Engine · Colab · STAC · RustGIS
```

```text
atlasgeo_ai/
  gateway/        MCP server, shared daemon, router, and local tools
  builtin_mcps/   qgis · arcgispro · envi · metashape · gee · colab · remote_sensing · lidar · postgis · rustgis
  brain/          brain (JSONL graph), search, and ingestion
  executor/       sandbox, AST inspector, and SQL guard
  tools/          installer, LLM clients, configuration, workspaces, workflows
  views/          cli/ (atlasgeo) and webui/ (FastAPI + framework-free JS)
  paths.py        single source of profile paths
```

## Commands

`atlasgeo <command> --help` shows available options. Full reference: [COMMANDS.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/COMMANDS.md).

| Group | Main commands |
|---|---|
| Installation | `init` · `doctor` · `detect` · `setup` · `install` · `uninstall` |
| Gateway and panel | `ui` · `gateway status\|start\|stop\|restart\|reload` |
| Workspaces | `workspace create\|add\|list\|rescan\|config\|remove` · `biblioteca` (also `biblioteca scripts`) · `vigilante` · `confirmacion` |
| Data | `spatialite` · `postgis` · `migrate` · `preflight` · `supabase` · `mcp` |
| Cloud | `gee` · `colab` |
| Desktop | `arcgis` · `envi` · `metashape` · `rustgis` · `lidar` |
| Knowledge | `memory` · `brains` · `skill` · `ingest` · `experts` · `capabilities` |
| Reuse | `tools` · `workflow` |

## Contributing

Read [CONTRIBUTING.md](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/CONTRIBUTING.md) to learn how the project works, how to prepare the environment, and how to add tools, skills, and support for other systems.

```bash
git clone https://github.com/AtlasGeo-AI/AtlasGeo-AI && cd AtlasGeo-AI
uv sync --extra dev                  # add --extra lidar … depending on your changes
uv run pytest -q -p no:cacheprovider # full suite (~5 min)
uv run ruff check atlasgeo_ai        # lint
```

Linux and macOS changes are welcome (CI runs on Windows). Learned knowledge goes to the learning brain; BASE receives only skills and documents.

## License

AtlasGeo AI: [Apache 2.0](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/LICENSE). The QGIS plugin (`atlasgeo_ai/builtin_mcps/qgis/plugin_mcp_qgis`) is GPL-2.0-or-later, as required by the QGIS plugin repository. Third-party components: [NOTICE](https://github.com/AtlasGeo-AI/AtlasGeo-AI/blob/master/NOTICE).
