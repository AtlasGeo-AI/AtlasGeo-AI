> [Espanish](/docs/i18n/es/WORKFLOWS.es.md) | **English**

<p align="center"><img src="docs/assets/workflow.png" alt="AtlasGeo AI in action" width="800px"></p>

# AtlasGeo Workflows

> **What already worked for you, repeated in exactly the same way and without spending tokens.** A workflow is a processing recipe:
> processing: AtlasGeo executes it step by step with the saved parameters, without the LLM having to reason through each step again.

This guide explains everything about workflows: how they are created, how they run, how data is passed from one box to another, each
control box, the format of the `.atlas.json` file, and the commands. The parameters of each tool (what goes
inside `arguments`) and what each one returns can be found in [TOOLS.md](TOOLS.md).

## Contents

1. [Two types of workflows](#1-dos-clases-de-workflow)
2. [Getting started](#2-primeros-pasos)
3. [The visual editor](#3-el-editor-visual)
4. [How a recipe runs](#4-cómo-corre-una-receta)
5. [Passing data between boxes: References](#5-pasar-datos-entre-cajas-las-referencias)
6. [Flow control boxes](#6-cajas-de-control-de-flujo)
7. [Boxes that execute code](#7-cajas-que-ejecutan-código)
8. [The `.atlas.json` file](#8-el-archivo-atlasjson)
9. [Complete examples](#9-ejemplos-completos)
10. [Common errors](#10-errores-frecuentes)
11. [LLM commands and tools](#11-comandos-y-tools-del-llm)

---

## 1. Two types of workflow

| Class | What it is | Where it is created |
|---|---|---|
| **From the program** | The Metashape *Batch Process* (`.xml`), a QGIS model (`.model3`), an ArcGIS Pro toolbox (`.atbx`/`.tbx`), or an ENVI Modeler model (`.model`) | In that program, as always |
| **AtlasGeo recipe** (`.atlas.json`) | It links tools from **one or more programs**: Earth Engine → RustGIS, Metashape → QGIS, a PostGIS database... | The LLM puts it together, you draw it in the editor, or you write it yourself |

The rest of this guide deals **with AtlasGeo recipes**. A workflow from the program is used within a recipe with
`"tool": "workflow_run"` and `"arguments": {"name": "<alias>"}`.

## 2. Getting started

### Choose your workflows folder

Once in **Workflows → File → Workflows folder** (or `atlasgeo workflow folder`). It can be one that you already
already have or a new one, even in OneDrive, Drive or a Git repository. AtlasGeo creates a subfolder for each program:

```text
D:\Mis workflows\
├── atlas\       recetas de AtlasGeo (.atlas.json): aquí guarda el LLM las suyas
├── qgis\        modelos de QGIS (.model3)
├── arcgis\      cajas de ArcGIS Pro (.atbx / .tbx)
├── metashape\   Batch Process de Metashape (.xml)
└── envi\        modelos de ENVI Modeler (.model)
```

Whatever you save there is automatically recorded. If a file is in the wrong subfolder, it is still registered (it is recognized by
its content) and a warning is issued. A workflow outside the folder is registered with **File → Register workflow** or
`atlasgeo workflow add`.

### Create the recipe

- **Asking the LLM:** After a successful processing run, *"save this as a recipe."* It builds it with the
   the exact tools and parameters that worked; what changes between runs (area, dates, thresholds) remains as
   input.
- **Drawing it** in the **Workflows tab** ([Section 3](#3-el-editor-visual)).
- **With the LLM and the editor open:** Ask it to create or change the recipe you have on the screen. Any LLM
   connected to AtlasGeo builds it **live**: you see each box appear and connect, part of what you have on the screen
   (even with unsaved changes) and only saves when you approve it. If the editor is closed, it asks you to
   open it before starting.
- **Writing it by hand** ([section 8](#8-el-archivo-atlasjson)): `atlasgeo workflow template <file>` creates an
   example to edit. **File → My workflows → Open opens** it with your editor; when you save, AtlasGeo reads it again
   on its own and notifies you if there are any problems.

### Run it

With **▶ Run** (you choose the workspace and the input values) or by asking the LLM: *"Run the recipe
NDVI August with the area aoi/rio.geojson"*. Before running it, it is validated: that the inputs are present, that the references
between steps are correct, and that each tool exists and its program is connected.

**What you need:** a selected **workspace** (where the progress, in `.atlasgeo/workflow_jobs/`, and the products are stored) and
**the programs for each step connected** to the gateway.

## 3. The visual editor

The **Workflows tab** functions like a drawing application:

- **File**, Edit, View and Recipe menus, with an icon bar.
- **Palette** (left): **Flow control** boxes at the top; tools grouped by server at the bottom,
   each server with its own color. Drag to the canvas or click.
- **Canvas** (center): Each box has a strip with the color of its server (QGIS green, ArcGIS Pro blue, RustGIS
   orange, Earth Engine teal, ENVI purple, Metashape red...).
- **Properties** (right): **Recipe** (name, description, inputs requested when running, outputs, issues) and
   **Parameters** (the selected box).

### Connecting boxes

Drag from the output point of one box and drop **anywhere** on the next box. The lines surround
the other boxes and exit on the most direct side (if the next box is below, they exit at the bottom). When linking, the first
data input of the second box automatically takes the main result of the first.

### Parameters of a box, in order

1. **Algorithm** (`run_processing`, `run_envi_task`, `rustgis_run_tool`, `run_arcpy_tool`): a search engine that only
   displays the algorithms of that program. When you select it, its parameters appear.
2. **Code** (boxes that execute code): Write it, upload a file using the browser, or select a saved script
   ([Section 7](#7-cajas-que-ejecutan-código)).
3. **Input data:** Each layer, raster or file is selected as **File** (with browser), **Database (**a
   registered database, the table and a filter: only that subset is copied to the workspace, in its UTM), **Result** of a
   previously connected box, or **Value**.
4. **CRS:** By default, the one from the workspace (UTM); also from the input file, from the previous result, or manual (EPSG or
   zone, e.g. `18S`). If the tool has its own CRS parameter, it is passed to it; if not, the inputs in another CRS
   are reprojected on their own to `outputs/_crs/`before running the tool.
5. **Mandatory**, then **Optional** (collapsed) and **Advanced**.

**Area as a rectangle (`bbox`):** In the boxes that require a rectangle (`search_stac`, `download_assets`,
`clip_raster`...) you load your **polygon** like any other input data: a file (shp, kml, kmz, gpkg, geojson), a
database (a registered `.gdb` or `.gpkg`) or the output of another box. When run, the recipe calculates its rectangle in
longitude/latitude; you can also enter the 4 numbers. In `search_stac`, the **collection** has a search engine (Sentinel,
Landsat, HLS, MODIS, DEM...) and, when you select it, the box only sets the catalog where it is located (Earth Search or Planetary
Computer).

**Nothing is written in JSON:** The lists (the layers of `load_layers`, `export_layers_to_gpkg`) are created with
**＋ Add**, and the free parameters (those of a RustGIS or arcpy command) with **name/value** rows. The
fields with fixed options are lists, and those in Earth Engine (collection, image, band) have a search function. What the recipe itself handles
recipe itself (workspace, confirmations) is not displayed.

### What each box does on its own

- **Lists instead of typing:** collections and bands from the STAC and Earth Engine catalogs, registered databases and tables,
   registered, PostGIS connections, ASPRS classes, trained LiDAR models, validated scripts, workflows, color ramps,
   formats and geometry types.
- **Proposed outputs:** When creating the box, its output already points to the workspace (`outputs/<box>.tif`, `.laz`, `.pdf`...;
   in ArcGIS, `outputs/arcgis.gpkg/<box>`) and the CRS to that of the workspace. You can change them.
- **Link when joining:** Each box knows what to take from the previous one. For example, `download_assets` takes the bands from
   `search_stac`; the QGIS layer boxes, the layer that the previous one loaded or created; the Metashape boxes, their `.psx` project;
   the ArcGIS layout boxes, the name of the layout; `gee_download_export`, the task exported to Drive.
- **Results with their own name:** The menu lists each output by name: the bands of a download
   (`assets.qa_pixel.output_path`), the outputs of the algorithm chosen in `run_processing` or `run_envi_task`
   (`output.OUTPUT_RASTER`) and the `EXPORT` files.
- **Colors** with selector, instead of `[r, g, b]`.
- **What it does not provide**, such as the STAC catalog (`stac_url`), which is set by the collection, or the repeated `bbox` from Earth
   Engine, is not displayed; rarely used options are moved to **Advanced**.

### Choose the result from another box

The 🔗 button for each field, the `↤` selector for each row, and the **Result tab** display, in this order:

1. **For (this iteration)**: Only within the body of a For (file of this iteration, iteration number, total).
2. **Previous box: `<id>`**: What the box linked immediately before returns. The control boxes that only let the
   flow (Switch, AND, Notify...) are crossed, so after a Switch you see the data from the box that comes before it.
3. **Boxes further back**: the rest, collapsed.

In code boxes that export multiple files, the menu offers one per file (`export.files.ndvi.output_path`...),
read from the script itself.

### During the run

Each box has a light: gray for waiting, **flashing amber for** running, **green** for completed, **red** for error or
Stop. The line entering the box that is running is animated, and the line where the flow has already passed turns green. The
**Recipe → Last run** panel shows the current step, the error, the warnings or the outputs (and **⏹ Cancel**).

## 4. How a recipe runs

- **In the background, within the gateway**, without the LLM: zero tokens per step.
- **By dependencies:** Each box starts as soon as the boxes connected to its input or the ones it uses with
   `${steps...}` are finished.
- **Parallel branches:** When the flow splits, the branches of **different programs** run at the same time (one from QGIS
   and another from RustGIS); the boxes of **the same program** run in sequence, one at a time, because each program has only one
   window.
- **The body of a For loop** runs iteration by iteration, in the order of the recipe.
- **A standalone box** (without any lines) waits for the one before it in the list. A recipe without any lines (written by
   hand or by the LLM) runs in the order of the list.
- **Wait for long processes:** If a step launches a Metashape job or an export from Earth
   Engine to Drive, Cloud Storage or asset, wait for it to finish (`wait`, enabled by default). The box shows
   "waiting for N exports (RUNNING)"; if Google marks it as FAILED, the step fails with its message.
- **Same protections as the LLM:** nothing outside the workspace, and replace an existing output only if you
   confirm it.
- **It keeps a record:** each run is stored in your brain, linked to the workflow.

### If something goes wrong

- **The branches are independent:** only the boxes that depend on the failed step are skipped (either because of a line or because
   they use its result); the others are completed.
- **A step that does nothing fails:** If a tool that processes a list (e.g. `load_layers`) does not return any
   element, the step remains in error; if it succeeds for part of it, it is completed with a warning.
- **Resume:** **Resume from step N**, right-click → **Resume from here**, or `from_step`. What has already been successful is reused,
   has already been successful is reused, including that from other branches.
- **Stop or Cancel** stops the entire recipe; a branch that was halfway through is **canceled**.
- What the LLM does in the event of an error (correct it alone or ask you for confirmation) is determined by the workspace configuration
   (`atlasgeo workspace config`).

## 5. Passing data between boxes: references

A `${...}` value is replaced when executed. There are four:

| Reference | What it is | When to use it |
|---|---|---|
| `${inputs.<name>}` | A value that is requested when running | So that the same recipe can be used with another zone, dates or thresholds |
| `${steps.<id>.<field>}` | A piece of data **produced by a previous box** | To **use what has already been done**: the exported TIF, the loaded layer, the created database |
| `${workspace.path}` · `${workspace.name}` · `${workspace.epsg}` | Folder, name and EPSG UTM of the workspace with which you are running | To **create a new path** where you can save something that does not yet exist |
| `${loop.item}` · `${loop.index}` · `${loop.count}` | The item in this loop, its number (starting from 0) and the total | Only within the body of a For |

**The quick rule:** If the file **has already been created by another box**, use `steps`; if **you are going to create a new one**, set up its path
with `workspace.path`.

```text
Guardar el proyecto de QGIS como archivo nuevo   →  ${workspace.path}/proyecto.qgz
Guardar polígonos en el workspace                →  ${workspace.path}/outputs/franja.gpkg
Usar el GeoTIFF que exportó la caja run_code     →  ${steps.run_code.export.output_path}
Usar la capa que cargó la caja carga en RustGIS  →  ${steps.carga.layersAdded.0}
Usar la base que creó la caja db_create          →  ${steps.db_create.path}
Un nombre distinto por cada vuelta de un For     →  ${workspace.path}/outputs/poligonos_${loop.index}.gpkg
```

Details that matter:

- **`<id>` is the ID of the box, not the name of the tool.** In `${steps.run_code.export.count}`, `run_code` is the
   box; its tool is `gee_run_code`. When you create a box, its ID is based on the name of the tool, and you can change it.
- **`<field>` is what that tool returns:** it is in [TOOLS.md](/TOOLS.md), under "Returns" for
   each one. You access the data with dots: `output.OUTPUT`, `layersAdded.0` (the first item in a list),
   `export.files.ndvi.output_path`.
- **If the response is a list**, it is stored in `items` (`items.0.id`). If the step waited for a job, its final status is in
   `${steps.<id>.job...}`.
- **A single reference retains its type:** `"${steps.search.count}"` comes through as a number, not as text, and a list
   comes through as a list. Within a longer text, it is converted to text.
- **If the field does not exist, the step fails** and indicates which fields the response had.
- **The results of a For** (`items`, `count`, `iterations`...) are the summary of the loop: they only exist when
   it ends. Within the body, use `${loop.item}`.

## 6. Flow control boxes

They go at the top of the palette. In the file, they are steps with `"tool": "atlas_control"` and `"control": "<type>"`.

| Box | `control` | What it does |
|---|---|---|
| **Switch** | `if` | A condition: continues with **Yes** or **No** |
| **AND** · **OR** · **XOR** | `and` · `or` · `xor` | Multiple conditions, one per line: **all** are met, **at least one** is met, or **exactly one is met** |
| **NOT** | `not` | It is met when its condition is **not** met |
| **For** | `for` | Repeats its body N times or once per file |
| **Notify** | `notify` | Notifies you in AtlasGeo and in Windows with a message |
| **Timer** | `timer` | Waits for a period of time, until a time of day, or until a file appears |
| **Stop** | `Stop` | Ends the recipe as **Stopped** (not an error) and notifies you of the reason |
| **Script** | `script` | Your own Python (written or from a `.py file`) in the AtlasGeo sandbox, after the security review |
| **Workspace** | `workspace` | Copy a file to another workspace to deliver it to another program |

`elif` and `else` are still accepted in previous recipes; today they are replaced by linking another decision to the **No** output.

### Decisions: Switch, AND, OR, XOR, NOT

- They have two outputs: **Yes** (`output_1`, fulfilled) and **No** (`output_2`, not fulfilled). If it is not met and **No**
   is free, **the recipe stops and notifies you**.
- **Chain** ("if not, try another"): links another decision box to the **No** output.
- **Suggested condition:** The selector sets the condition based on what the previous box returns, without writing it:

   | Data type | Condition that it writes |
   |---|---|
   | Quantity (`count`, `export.count`, `iterations`...) | `${...} >= 1` (there is at least 1) |
   | List (`loaded`, `layersAdded`, `scenes`...) | `${...}` (not empty) |
   | Path (`path`, `output_path`, `OUTPUT`) | `${...} != ""` (generated the file) |
   | True/false (`ok`, `valid`, `result`...) | `${...}` (is true) |

**How to write a condition:**

- Compare with `==  !=  >  >=  <  <=`.
- In a **Switch**, it is also possible to combine with `and`, `or`, `xor`, `not` and parentheses. With short conditions, a
   Switch; with three or more, an AND/OR box is easier to read (one per line).
- Texts go in single quotes (`'Lima'`); an empty list is `[]`. A data point is only fulfilled if it is true (a number
   other than 0, a non-empty list or text).

```text
${steps.search.count} >= 1
${steps.run_code.export.count} >= 1 and ${inputs.max_cloud} < 30
not (${steps.validar.ok})
(${steps.a.count} > 0 or ${steps.b.count} > 0) and ${steps.carga.loaded}
```

### For

- **Mode:** a number of times (`count`) or once for each file in a list (`items`, e.g. the files that
   exported by a previous box). Maximum 100 iterations.
- **Outputs:** The **first** (`output_1`) is the **body**, what is repeated; the **second** (`output_2`) is
   **"when finished"**, what follows when all the loops have finished. The second output is **not** an error branch: it
   is executed whenever the loop ends.
- **Inside the body:** `${loop.item}` (the file for this iteration), `${loop.index}` (from 0) and `${loop.count}`.
- **After the loop:** its summary, `${steps.<for>.items}`, `count`, `results.<box>.items` (what each
   box in the body returned on each iteration), and if the body validates something, `valid_items`, `invalid_items`, `valid_count`,
   `invalid_count`, `all_valid`, `any_valid`.
- An error within a loop skips the boxes that depend on it **in that loop**; the next loop starts fresh.

### Notify and Stop

The message supports references: `${workspace.name} finished: ${steps.search.count} scenes`. Notify continues with the
recipe; Stop ends it.

### Timer

It stops that branch until its wait time is up and then continues along its single output. The other branches continue to run.
It has three modes, in the `timer key`:

| Mode | Keys | Continue when |
|---|---|---|
| Wait a while | `{"mode": "duration", "seconds": 300}` | Those seconds elapse (the editor requests them in seconds, minutes or hours) |
| Up to one hour | `{"mode": "until", "time": "10:30 PM"}` | The computer clock shows that time; if it has already passed today, wait until tomorrow. |
| Until a file | `{"mode": "file", "path": "${steps.x.output_path}", "timeout_min": 60}` | The file exists and its size stops changing; if it does not appear before the deadline, the box fails |

The maximum wait time is 24 hours. The recipe can be canceled while waiting. Its `waited_s` result tells you how many
seconds it waited (and `path` in file mode).

### Script

Your own **Python**, written in the box or loaded from a `.py file` (read when run). It does not require a server and does not need to
to be validated: Before running, it undergoes the **same security check** as `run_generated_script` (no system commands,
system commands, processes, undeclared network or `eval`/`exec`) and then runs in the AtlasGeo sandbox with a time limit.
It is used to test a script before validating it. It receives:

- `ARGS`: its data, as name/value rows (each value can be the result of another box).
- `WORKSPACE` and `OUTPUTS`: workspace folder and outputs folder.

If the **last line it prints** is a JSON, its fields are the output of the box:

```python
out = OUTPUTS + '/resultado.gpkg'
# ... tu proceso con ARGS['capa'] ...
print(json.dumps({'path': out}))        # la caja siguiente usa ${steps.<id>.path}
```

### Workspace

Copies a file (or several files) that is already inside a registered workspace to another workspace, to deliver it to a
tool that works there. Keys: `workspace` (destination), `artifact` (the file, usually a `${steps...}`) and
`filename` (optional). Its `path` result is the copy.

### run_generated_script

Runs an **already validated** script that you saved (the scripts folder in your Library or the brain) by its `script_id`: it does not validate it
again, checks it and runs it in the sandbox. In the box, you choose it using the search tool or the folder button: if
you choose a `.py`, the box takes the validated script from that file. If the file has not yet been validated, test it in a **Script** box.

## 7. Boxes that run code

`gee_run_code` (Earth Engine), `run_qgis_code` (QGIS), `run_arcpy_code` (ArcGIS Pro), `run_metashape_code` (Metashape) and `run_idl_code` (ENVI). The
code comes from **a single source**:

| Source | Key | When |
|---|---|---|
| Written in the box | `code` | A short process or one specific to this recipe |
| File from your PC | `code_file` | A script that you keep separate or that a colleague gave you; it is read when executed, so its current version is always used |
| Saved script (Earth Engine only) | `script_id` | A script from your Code Editor (`<repo>/<folder>/<name>`) with its `params` |

### Template: Script inputs and output

For the same script to work in any area, do not enter the path of the area in it: use `AOI`, which brings up the polygon
that you configure in the box (`region`). The values that change go in `params`, and the script reads them from `PARAMS`.

```python
if AOI is None:
    raise ValueError("Elige el AOI en la caja del workflow")
zona = AOI                    # o una ruta fija, si prefieres: zona = r"C:\datos\mi_poligono.gpkg"
# ... tu proceso usando zona y PARAMS ...
result = {"salida": ruta_de_salida}      # las cajas siguientes leen ${steps.<id>.result.salida}
```

### In Earth Engine: `AOI` input, `EXPORT` output

In `gee_run_code`, `AOI` already arrives as **an Earth Engine geometry**: use it directly in `filterBounds`, `clip` or
`reduceRegion`. Do not enter the path of a file on your PC: Earth Engine runs on Google and cannot read it.

To export, leave the result in `EXPORT` and fill in the **Export result** section of the box (destination, format,
scale, CRS, name). There is no need to write the export in the code, and it is calculated only once. Earth Engine code
Engine code is always JavaScript.

```js
var nubes = require('users/<usuario>/AtlasGeo-AI:preproceso/nubes');   // tool de AtlasGeo-AI: mascara de nubes
var aoi = AOI;
var ndvi = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(aoi).filterDate(PARAMS.date_start, PARAMS.date_end)
  .map(nubes.sentinel2.preparar)                                  // sin nubes, en reflectancia, bandas por nombre
  .median().clip(aoi).normalizedDifference(['nir', 'red']).rename('NDVI');
var EXPORT = ndvi;                    // sale ndvi.tif → ${steps.<id>.export.output_path}
```

**Multiple results, raster and vector together:** a dictionary; each key is the name of its file.

```js
var EXPORT = {ndvi: ndvi, ndwi: ndwi, agua: poligonos_agua};
// → ${steps.<id>.export.files.ndvi.output_path}, ...files.agua.output_path y ${steps.<id>.export.count} = 3
```

The format of the section applies to what is
is useful and the rest comes out in its default format:

| Chosen format | Raster | Vector |
|---|---|---|
| `tif` | tif | geojson |
| `gpkg` | tif | gpkg |
| empty | tif | geojson |

- It is advisable to choose the **vector** format: the raster already comes out in `TIF`.
- The scale only affects rasters. `gpkg` only works with a `local` destination; for Drive, use `shp`, `geojson` or `kml`.
- **`Local` limit:** Direct download from Earth Engine supports **48 MB per file**. The size is pixels ×
   bands × bytes per band: a district of ~1000 km² at 10 m (~10 million pixels) fits with an index (1 decimal band,
   band, ~43 MB) or with an 8-bit RGB from `visualize` (3 bands of 1 byte, ~32 MB), but not with an RGB in
   reflectance (3 decimal bands, ~130 MB). Entire images retain their type when downloaded (8-bit, 16-bit).
- **Large areas:** `export_destination = drive`. The recipe waits for Google to finish, and the next box,
   `gee_download_export` with `task_id = ${steps.<id>.export.files.<key>.task_id}`, downloads it to the workspace
   (`${steps.<download>.files.0.output_path}`).
- If you enter a name in the section, it is prefixed to each file (`agosto_ndvi.tif`).
- If one entry fails, the others are still saved and the step indicates which one failed.

`gee_export` is something else: it downloads data from the catalog or an asset **as is, without code** (e.g., the DEM
`USGS/SRTMGL1_003` cropped to your area).

## 8. The `.atlas.json` file

A recipe has **two layers of keys**:

1. **AtlasGeo's fixed keys**: Always the same and in English. Any others are rejected.
2. **The parameters of each tool**: they go **inside `arguments`** and are defined by that tool
   ([TOOLS.md](TOOLS.md)).

### Root

| Key | Required | Value |
|---|---|---|
| `atlasgeo_workflow` | yes | `1` (format version) |
| `name` · `description` | | Name and what it does |
| `inputs` | | `{name: definition}`: what changes between runs |
| `steps` | yes | The steps (max. 50) |
| `outputs` | | `{nombre: referencia}`: the final outputs, which appear in the job status upon completion |
| `layout` | | The editor diagram: `nodes` (position of each box) and `links` (the lines) |

### `inputs.<name>`

| Key | Required | Value |
|---|---|---|
| `type` | yes | `string`, `path`, `layer`, `number`, `integer`, `boolean`, `object` or `array` |
| `default` | | Default value; with it, the input is optional |
| `required` · `description` | | `false` makes it optional with no default value; help for whoever runs it |

`layer` is a path or a subset of a database that is extracted to the workspace at startup:
`{"source": "spatial_db" | "postgis", "db" | "conn": "<registered name>", "table": "...", "where": "..."}`.

### `steps[]`

| Key | For | Value |
|---|---|---|
| `id` | all (required) | Lowercase letters, numbers and `_`, starting with a letter (e.g. `ndvi`); no repetition |
| `tool` | all (mandatory) | Tool name, or `atlas_control` for a control box |
| `server` | tools | Server (`gee`, `qgis`, `rustgis`...); check that the tool is from that program |
| `arguments` | Tools, Script | Tool parameters (or Script `ARGS`) |
| `crs` | tools | `{"mode": "workspace" \| "input" \| "previous" \| "manual", "epsg": 4326}`. Without `crs`, the one from the workspace |
| `wait` · `timeout_min` | tools | Wait for long jobs (`true` by default) and step limit in minutes |
| `when` | tools | Condition for executing the step (as in a Switch); if not met, it is skipped |
| `repeat` | tools | Call the tool N times in a row |
| `description` | all | Help |
| `control` | control | `if`, `and`, `or`, `xor`, `not`, `for`, `notify`, `stop`, `script`, `workspace`, `timer` |
| `expression` | decisions | Text (`if`, `not`) or list of conditions (`and`, `or`, `xor`) |
| `count` · `items` | For | Number of laps, or list of routes to follow |
| `message` | Notify, Stop | The message (supports references) |
| `code` · `file` | Script | The Python code or the path to its `.py file` (one of the two) |
| `workspace` · `artifact` · `filename` | Workspace | Destination, file to be copied, and optional name |
| `timer` | Timer | `{"mode": "duration" \| "until" \| "file", ...}`: see [Timer](#timer) |

### `layout`

```json
"layout": {
  "nodes": {"search": {"x": 120, "y": 80}, "if": {"x": 380, "y": 80}},
  "links": [["search", "if", "output_1"], ["if", "run_code", "output_1"], ["if", "aviso", "output_2"]]
}
```

Each line is `[source, destination, output]`: in decisions `output_1` = Yes and `output_2` = No; in a For `output_1` =
body and `output_2` = when finished. The lines determine the branches, the body of the For loops, and the order of execution.

### What is not allowed in a recipe

Deleting, changing workspaces, launching another recipe, validating scripts (`validate_script`), or leaving confirmations enabled
(`confirm_destructive`...). If a step would replace an output that already exists, you will be asked beforehand. Prohibited tools
are marked in [TOOLS.md](TOOLS.md).

> Validation checks the fixed keys, the references, the inputs and that each tool exists, but **it does not**
> compare the `argument` keys with the tool parameters: copy them as they are from
> [TOOLS.md](TOOLS.md). A misspelled name can be ignored and the default value used.

## 9. Complete examples

### Vectorized August NDVI (Earth Engine → RustGIS)

Earth Engine calculates the Sentinel-2 NDVI for August, clipped to your area; RustGIS loads it, classifies it into 5 zones,
vectorizes it and saves the polygons in the workspace.

```json
{
  "atlasgeo_workflow": 1,
  "name": "NDVI agosto vectorizado",
  "description": "NDVI de Sentinel-2 de agosto recortado al área, clasificado y vectorizado en RustGIS",
  "inputs": {
    "aoi":             {"type": "path",    "description": "Área de interés (polígono)"},
    "date_start":      {"type": "string",  "default": "2026-08-01"},
    "date_end":        {"type": "string",  "default": "2026-09-01", "description": "Excluido: agosto completo"},
    "max_cloud_cover": {"type": "number",  "default": 22},
    "zones":           {"type": "integer", "default": 5},
    "vector_name":     {"type": "string",  "default": "ndvi_agosto_clases"}
  },
  "steps": [
    {"id": "ndvi", "tool": "gee_run_code", "server": "gee", "timeout_min": 30,
     "arguments": {"script_id": "MiRepo/Analisis/ndvi_compuesto", "region": "${inputs.aoi}",
                   "params": {"date_start": "${inputs.date_start}", "date_end": "${inputs.date_end}",
                              "cloud_max": "${inputs.max_cloud_cover}"},
                   "export_name": "ndvi_agosto", "export_destination": "local", "export_scale": 10,
                   "export_crs": "EPSG:4326"}},
    {"id": "load", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "layer.addData",
                   "params": {"path": "${steps.ndvi.export.output_path}", "name": "ndvi_agosto"}}},
    {"id": "classes", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:slice_raster",
                   "params": {"input": "${steps.load.layersAdded.0}", "number_zones": "${inputs.zones}",
                              "slice_type": "natural_breaks"}}},
    {"id": "vectorize", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:raster_to_vector_polygons",
                   "params": {"input": "${steps.classes.layersAdded.0}"}}},
    {"id": "export", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "share.exportLayer",
                   "params": {"layer": "${steps.vectorize.layersAdded.0}",
                              "path": "${workspace.path}/outputs/${inputs.vector_name}.gpkg"}}}
  ],
  "outputs": {
    "ndvi_raster": "${steps.ndvi.export.output_path}",
    "ndvi_vector": "${workspace.path}/outputs/${inputs.vector_name}.gpkg"
  }
}
```

- **`ndvi`**: your Code Editor script `MyRepo/Analysis/ndvi_composite` (cloud-free composite for the period, with the NDVI in
   `EXPORT`) with these `parameters`, which the script reads from `PARAMS`;
   Its Export section (`export_*`) downloads the GeoTIFF to `outputs/gee/`. It is exported in longitude/latitude because
   RustGIS vectorization requires it ([Section 10](#10-errores-frecuentes)).
- **`load`**: In RustGIS, the tools receive **layers by name**, so the file is loaded first; the new layer
   new layer comes in `layersAdded`.
- **`classes`** and **`vectorize`**: Each step uses the layer created by the previous one. It is classified beforehand because vectorizing a
   continuous NDVI would result in one polygon per pixel.
- **`export`**: saves the polygons; the path is new, so it is created with `${workspace.path}`. Without the RustGIS window
   RustGIS window open, the layer only exists in memory.

To run it: *"Run vectorized August NDVI with the area aoi/rio.geojson"*, or *"...with 30% cloud cover and 7 zones"*.

### Decision, loop and two parallel branches

Search for scenes; if there are any, calculate NDVI and NDWI in Earth Engine. From there, two branches run simultaneously: QGIS loads the
rasters and RustGIS vectorizes each one in a For loop. When finished, it sends a notification.

```json
{
  "atlasgeo_workflow": 1,
  "name": "Indices y vectores",
  "inputs": {"aoi": {"type": "path"}},
  "steps": [
    {"id": "search", "tool": "gee_search", "server": "gee",
     "arguments": {"region": "${inputs.aoi}", "collection": "COPERNICUS/S2_SR_HARMONIZED",
                   "date_start": "2026-08-01", "date_end": "2026-09-01", "max_cloud_cover": 30}},
    {"id": "hay_escenas", "tool": "atlas_control", "control": "if", "expression": "${steps.search.count} >= 1"},
    {"id": "sin_escenas", "tool": "atlas_control", "control": "notify", "message": "No hay escenas en agosto"},
    {"id": "indices", "tool": "gee_run_code", "server": "gee",
     "arguments": {"region": "${inputs.aoi}", "code_file": "D:/scripts/indices.js",
                   "export_destination": "local", "export_scale": 10, "export_crs": "EPSG:4326"}},
    {"id": "ver_qgis", "tool": "load_layers", "server": "qgis",
     "arguments": {"items": [{"path": "${steps.indices.export.files.ndvi.output_path}", "name": "ndvi"},
                             {"path": "${steps.indices.export.files.ndwi.output_path}", "name": "ndwi"}]}},
    {"id": "cada_indice", "tool": "atlas_control", "control": "for",
     "items": ["${steps.indices.export.files.ndvi.output_path}", "${steps.indices.export.files.ndwi.output_path}"]},
    {"id": "carga", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "layer.addData", "params": {"path": "${loop.item}"}}},
    {"id": "vector", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:raster_to_vector_polygons", "params": {"input": "${steps.carga.layersAdded.0}"}}},
    {"id": "fin", "tool": "atlas_control", "control": "notify", "message": "Listo en ${workspace.name}"}
  ],
  "layout": {"links": [["search", "hay_escenas", "output_1"], ["hay_escenas", "indices", "output_1"],
                       ["hay_escenas", "sin_escenas", "output_2"], ["indices", "ver_qgis", "output_1"],
                       ["indices", "cada_indice", "output_1"], ["cada_indice", "carga", "output_1"],
                       ["carga", "vector", "output_1"], ["cada_indice", "fin", "output_2"]]}
}
```

- `hay_escenas` uses a suggested condition; its output is **No** notification instead of stopping the recipe.
- `ver_qgis` (QGIS) and `cada_indice` (RustGIS) come out of the same box: they run **at the same time**.
- Within the For loop, `load` uses `${loop.item}` and `vector` uses the layer that `load` created in that iteration.
- `end` is in the output **at the end** of the For loop: it runs once, after the two iterations.
- The `indices.js` script ends with `var EXPORT = {ndvi: ndvi, ndwi: ndwi};`.

## 10. Common errors

| Symptom | Cause | Fix |
|---|---|---|
| `Total request size (...) must be less than or equal to 50331648 bytes` | The file exceeds the 48 MB limit for direct download | 8-bit RGB (`image.visualize(...)`), plus `export_scale` or destination `drive` + `gee_download_export` ([Section 7](#7-cajas-que-ejecutan-código)) |
| `Invalid GeoJSON geometry` in an Earth Engine script | The script sets the path of a file as an area | Use `AOI` (the geometry that comes from the box) |
| `'steps.X' does not have 'result'` in a Switch | That box does not return `result` (a JS script only returns `export`, `stdout`...) | Choose the suggested condition, e.g. `${steps.run_code.export.count} >= 1` |
| `path is required` within a For | `${steps.<for>.items}` (the entire list) was used | Within the body, use `${loop.item}` |
| `'${loop.items}' invalid` | Writing error | It is `${loop.item}`, without an s |
| `The path {...} does not exist` in `load_layers` | `export.files` (all files) was passed as a path | One item per file: `export.files.ndvi.output_path` |
| RustGIS: `couldn't be converted to longitude/latitude` | RustGIS vectorization cannot handle a raster in UTM | Manual CRS `4326` in the box that loads the raster (or export it in `EPSG:4326`) |
| RustGIS: `is a raster layer; it has no rows` | `rustgis_read_features` points to the loaded raster | Point it to the vector layer, e.g. `${steps.vector.layersAdded.0}` |
| Hundreds of thousands of polygons | A continuous index (NDVI, NDWI) was vectorized | First classify it into a few classes |
| `save_project`: `Output path rejected` | Its `path` pointed to a temporary layer | Empty `path` = saves the open project in its file; a new one: `${workspace.path}/proyecto.qgz` |
| A database called `2.gpkg` | `db_create` had `name = ${steps.<for>.iterations}` (the number of iterations) | A fixed name, e.g. `results` |
| The second iteration of a For loop conflicts with the first | Both are saved with the same name | Use `${loop.index}` in the name or path |
| A "failed" Notify is always sent | It is in output 2 of the For, which is "on completion", not "error" | To be notified of errors, check the red light or the status of the job |
| `Connection closed` in RustGIS | The connection to your program was lost; AtlasGeo reconnects it automatically | Run again; if it happens again, check that RustGIS is open with its MCP Relay |

## 11. LLM commands and tools

The full commands, with all their options, can be found in [COMMANDS.md](COMMANDS.md#workflows-workflow).

| Command | What it does |
|---|---|
| `atlasgeo workflow folder "<path>"` | Select the workflows folder and create its subfolders |
| `atlasgeo workflow template <file>` | Creates a sample recipe to edit |
| `atlasgeo workflow add <file>` | Registers a workflow that is outside the folder |
| `atlasgeo workflow list` · `show <name>` | Lists workflows / shows the steps of one |
| `atlasgeo workflow validate <name>` | Check keys, references and inputs before running |
| `atlasgeo workflow open <name>` | Opens it in your editor (`workflow editor code` to choose VS Code, Cursor...) |
| `atlasgeo workflow job` · `job <id>` · `job <id> --cancel` | Latest runs / steps, error and outputs of a run / cancel it |
| `atlasgeo workflow remove <name>` | Removes it from the registry (does not delete the file) |

An AtlasGeo recipe is **launched** from the WebUI or from the LLM, because it uses the programs connected to the gateway. The
LLM uses these tools:

| Tool | What it does |
|---|---|
| `workflow_list` · `workflow_info` | Lists the workflows and displays one |
| `workflow_validate` | Validates a recipe |
| `workflow_run` | Runs it (`parameters` for inputs, `from_step` to resume) |
| `workflow_canvas` | Create or edit a recipe **live in** the open editor (the way to create or edit) |
| `workflow_save` | Saves as a recipe what has just worked well in the chat, when the editor is not open |
| `workflow_job` | Check the latest runs or the progress of a recipe; it also allows you to cancel it with `action="cancel"` |
| `job_watch` · `job_events` | Leave a long run under watch or check pending events from the watcher |
| `job_confirmation` | Leaves a proposed fix for you to approve before relaunching |

`workspace_settings` reports the error policy and the status of the workspace monitor. In the recipes, you can
use `colab_run_code` to run Python in the Colab kernel; its parameters and its response are in
[TOOLS.md](TOOLS.md#google-colab). The other Colab tools are used from the chat or the CLI; the
commands are in [COMMANDS.md](COMMANDS.md#google-colab-colab).
