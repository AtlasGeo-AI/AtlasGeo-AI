# Herramientas de AtlasGeo para armar workflows

Las herramientas de **procesamiento** disponibles para workflows de cada servidor (126 en esta versión): qué parámetros
recibe cada una
(tomados de sus esquemas reales) y **qué devuelve**, para pasar su resultado al paso siguiente. Qué es una receta,
sus llaves fijas y un ejemplo completo: [WORKFLOWS.md](WORKFLOWS.md). En la WebUI, la pestaña **Workflows** usa
esta misma lista para armar la receta arrastrando cajas.

**Cómo se usa este documento**

| En el paso de la receta | Sale de |
|---|---|
| `"tool"` | El nombre de la herramienta (cada título `###`) |
| `"server"` | El `server` indicado al inicio de cada sección |
| `"arguments"` | Su tabla de parámetros: las mismas llaves, tal cual. Los que no dicen «sí» en Obligatorio se pueden omitir |
| `${steps.<id>.<campo>}` en el paso siguiente | Su línea **Devuelve** |

**Ejemplo: encadenar dos servidores**

```json
"steps": [
  {"id": "dem", "tool": "generate_dem", "server": "lidar",
   "arguments": {"input_path": "${inputs.nube}", "output_path": "${workspace.path}/outputs/mdt.tif"}},
  {"id": "slope", "tool": "run_processing", "server": "qgis",
   "arguments": {"algorithm": "native:slope",
                 "parameter": {"INPUT": "${steps.dem.output_path}",
                               "OUTPUT": "${workspace.path}/outputs/pendiente.tif"}}}
]
```

`generate_dem` **devuelve** `output_path` → el paso `slope` lo usa como `${steps.dem.output_path}`.
`run_processing` devuelve sus salidas en `output` → un tercer paso usaría `${steps.slope.output.OUTPUT}`.

- Si una herramienta devuelve una **lista**, queda en `items`: `${steps.<id>.items.0.id}`.
- Si una herramienta lanza un **proceso largo** (Metashape), la receta espera a que termine y su estado final
  queda en `job`: `${steps.<id>.job.products...}`.
- Si un campo no existe al ejecutar, el paso falla y dice qué campos traía la respuesta.
- No están aquí las herramientas de consulta y administración (buscar algoritmos, estado de un servidor, cerebro,
  workspaces): esas las usa el LLM en el chat. Tampoco las que no se permiten en una receta (borrar, validar scripts); las de código (`gee_run_code`, `run_qgis_code`, `run_arcpy_code`, `run_idl_code`, `run_metashape_code`) sí se permiten y aceptan `code_file`.
- `export_layers_to_gpkg` existe en QGIS y en ArcGIS Pro: indica `server` en el paso.

## Servidores

- [QGIS](#qgis): 19 herramientas
- [ArcGIS Pro](#arcgis-pro): 21 herramientas
- [ENVI](#envi): 4 herramientas
- [Agisoft Metashape](#agisoft-metashape): 12 herramientas
- [Google Earth Engine](#google-earth-engine): 12 herramientas
- [Google Colab](#google-colab): 11 herramientas
- [Remote sensing (STAC)](#remote-sensing-stac): 6 herramientas
- [LiDAR](#lidar): 10 herramientas
- [PostGIS](#postgis): 11 herramientas
- [Bases de datos locales, biblioteca y workflows (gateway)](#bases-de-datos-locales-biblioteca-y-workflows-gateway): 14 herramientas
- [RustGIS](#rustgis): 6 herramientas

**Total actual: 126 herramientas.** El índice refleja las tools disponibles para workflows; las secciones de abajo
describen los parámetros y respuestas documentados en esta guía.

## QGIS

`server`: `qgis`. Necesita QGIS abierto con el complemento de AtlasGeo. Los parámetros de cada algoritmo de `run_processing` (p. ej. `native:buffer`) se consultan en el chat con `get_algorithm_details`.

### `run_processing`

Execute a QGIS processing algorithm (the FIRST choice: hundreds of native, GDAL, GRASS and SAGA algorithms).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `algorithm` | string | sí |  |
| `parameter` | object |  | `{}` |
| `load_outputs` | boolean |  | `true` |
| `confirm_geographic` | boolean |  | `false` |

**Devuelve:** `algorithm`, `output` (las salidas del algoritmo por nombre: `output.OUTPUT` es la ruta del archivo, o el id de la capa temporal si pusiste `TEMPORARY_OUTPUT`), `loaded_layers`. Enlace: `${steps.<id>.output.OUTPUT}`

### `qgis_run_model`

Run a model from the QGIS Model Designer (.model3) AS IS with its inputs (adapter of AtlasGeo workflows: prefer workflow_run with the registered alias). `parameters`: {input_name: value}; an unknown name is rejected with the list of valid inputs. Output files…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `model_path` | string | sí |  |
| `parameters` | object |  | `{}` |
| `load_outputs` | boolean |  | `true` |

**Devuelve:** `status`, `modelo`, `output` (salidas del modelo por nombre), `loaded_layers`. Enlace: `${steps.<id>.output.<salida>}`

### `load_layer_from_path`

Load a local spatial file (vector or raster) into the QGIS canvas.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `name` | string | sí |  |

**Devuelve:** `status`, `layer_id`, `name`. Enlace: `${steps.<id>.layer_id}`

### `load_layers`

Carga varias capas de una vez: items = [{"path": "...", "name": "..."}]. Para ver resultados al terminar.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `items` | array de object | sí |  |

**Devuelve:** `loaded` (capas cargadas), `errors`

### `load_postgis_layer`

Load a PostGIS table into the QGIS canvas WITHOUT exporting it to a file first.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `connection` | string | sí |  |
| `schema` | string | sí |  |
| `table` | string | sí |  |
| `geom_column` | string |  | `"geom"` |
| `name` | string |  | `""` |
| `key_column` | string |  | `""` |
| `sql` | string |  | `""` |

**Devuelve:** `status`, `layer_id`, `name`, `features`, `crs`

### `get_raster_info`

Informacion de un raster cargado (tamano, bandas, CRS, resolucion, NoData y estadisticas por banda) sin programar. Usa el id de `get_project_context`. Las estadisticas son APROXIMADAS (muestra de `sample_size` pixeles) para no congelar QGIS en rasters grandes.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |
| `sample_size` | integer |  | `250000` |

**Devuelve:** `name`, `width`, `height`, `bands`, `crs`, `pixel`, `extent`, `source`, `band_stats`

### `get_layer_features`

Read rows from a vector layer's attribute table.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |
| `limit` | integer |  | `10` |
| `offset` | integer |  | `0` |
| `filter_expression` | string |  | `""` |
| `include_geometry` | boolean |  | `false` |

**Devuelve:** `features` (lista), `fields`, `total_features`, `returned`, `layer_id`

### `set_raster_style`

Aplica simbologia a un raster sin programar: `mode` = 'rgb' (bands=[R,G,B]), 'gray' (bands=[B]) o 'pseudocolor' (bands=[B], `color_ramp` de QGIS: Viridis, Spectral, RdYlGn...). Sin min/max usa un estiramiento del 2 al 98 % de la capa (calculado sobre una…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |
| `mode` | string |  | `"rgb"` |
| `bands` | array de integer |  | `null` |
| `min_value` | number |  | `null` |
| `max_value` | number |  | `null` |
| `color_ramp` | string |  | `"Viridis"` |
| `sample_size` | integer |  | `250000` |

**Devuelve:** Confirmación del cambio (sin campos para enlazar)

### `set_vector_labels`

Pone (o quita) etiquetas a una capa vectorial sin programar. `field` = nombre de un campo, o una expresion de QGIS si `expression=true` (p. ej. "nombre" \|\| ' ' \|\| round("area_ha", 1)). `halo` dibuja un contorno blanco para que se lea sobre cualquier fondo.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |
| `field` | string |  | `""` |
| `expression` | boolean |  | `false` |
| `size` | number |  | `10.0` |
| `color` | string |  | `"#000000"` |
| `halo` | boolean |  | `true` |
| `enabled` | boolean |  | `true` |

**Devuelve:** Confirmación del cambio (sin campos para enlazar)

### `set_vector_symbology`

Simbologia de una capa vectorial sin programar: `mode` = `single` (un solo color), `categorized` (un color por valor de `field`, de `color_ramp` o fijados en `value_colors`) o `graduated` (rangos de un `field` numérico con `method` = quantile, jenks, equal, pretty o stddev). `qml_path` aplica un estilo .qml ya hecho.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |
| `mode` | string |  | `"single"` |
| `field` | string |  | `""` |
| `color` | string |  | `""` |
| `outline_color` | string |  | `"#232323"` |
| `width` | number |  | `0.26` |
| `opacity` | number |  | `1.0` |
| `color_ramp` | string |  | `"Spectral"` |
| `classes` | integer |  | `5` |
| `method` | string |  | `"quantile"` |
| `value_colors` | object |  | `null` |
| `qml_path` | string |  | `""` |

**Devuelve:** `status`, `mode`, `classes` (número de categorías o lista de rangos)

### `zoom_to_layer`

Centra el mapa de QGIS en una capa (usa el id de `get_project_context`).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer_id` | string | sí |  |

**Devuelve:** Confirmación del cambio (sin campos para enlazar)

### `export_layers_to_gpkg`

Guarda varias capas VECTORIALES como capas de UN SOLO GeoPackage (en vez de un .gpkg por capa). items = [{"layer_id": "<id de get_project_context o de run_processing>", "name": "nombre de la capa en el gpkg"}] (o {"path": "archivo.shp\|gpkg", "name": ...}).…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `gpkg_path` | string | sí |  |
| `items` | array de object | sí |  |
| `overwrite` | boolean |  | `false` |

**Devuelve:** `status` (`ok`/`parcial`/`error`), `gpkg` (ruta), `layers`, `errors`. Enlace: `${steps.<id>.gpkg}`

### `export_map_image`

Guarda en PNG lo que se ve ahora en el lienzo de QGIS (para revisar un resultado o adjuntarlo a un informe).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |

**Devuelve:** `status`, `path` (imagen), `exists`. Enlace: `${steps.<id>.path}`

### `create_qgis_layout`

Crea un layout de impresion EDITABLE dentro del proyecto abierto (o reutiliza el que ya tenga ese nombre), con un marco de mapa y un `title` opcional, y lo abre en el disenador de QGIS. Se completa con `add_qgis_layout_item` y `add_qgis_map_grid` y se exporta con `export_qgis_layout(layout_name=...)`. Necesita QGIS abierto.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `layer_ids` | array de string |  | `null` |
| `paper` | string |  | `"A4"` |
| `orientation` | string |  | `"landscape"` |
| `scale` | number |  | `null` |
| `title` | string |  | `""` |

**Devuelve:** `status`, `layout`, `reused`, `map_item`, `page_mm`, `scale`. Enlace: `${steps.<id>.layout}`

### `add_qgis_layout_item`

Agrega un elemento a un layout de `create_qgis_layout`: `item_type` = `legend`, `north_arrow`, `scale_bar`, `text` (con `text`) o `table` (tabla de atributos de `layer_id`). Sin `x`/`y`/`width`/`height` (mm) va a una posición por defecto.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `item_type` | string | sí |  |
| `map_item` | string |  | `""` |
| `layer_id` | string |  | `""` |
| `text` | string |  | `""` |
| `font_size` | number |  | `null` |
| `color` | string |  | `"#000000"` |
| `halo` | boolean |  | `true` |
| `max_rows` | integer |  | `20` |
| `x` | number |  | `null` |
| `y` | number |  | `null` |
| `width` | number |  | `null` |
| `height` | number |  | `null` |

**Devuelve:** `status`, `layout`, `item_type`, `item_id`, `position_mm`

### `add_qgis_map_grid`

Agrega una grilla al marco de mapa de un layout de `create_qgis_layout`: `grid_type` = `measured` (CRS proyectado del mapa, `interval` en unidades del mapa) o `graticule` (latitud/longitud, `interval` en grados). `style` = lines, crosses o frame_only. Reemplaza la grilla del mismo `grid_name`.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `interval` | number | sí |  |
| `grid_type` | string |  | `"measured"` |
| `grid_name` | string |  | `""` |
| `map_item` | string |  | `""` |
| `style` | string |  | `"lines"` |
| `annotations` | boolean |  | `true` |
| `frame_style` | string |  | `"exterior_ticks"` |
| `font_size` | number |  | `null` |

**Devuelve:** `status`, `layout`, `grid`, `grid_type`, `interval`, `lines_per_axis`

### `export_qgis_layout`

Guarda un mapa impreso como PDF o imagen segun la extension de `path` (.pdf, .png, .jpg). Con `layout_name` exporta ese layout del proyecto (el de `create_qgis_layout`). Sin el, arma un mapa rapido (titulo, mapa, leyenda y barra de escala) con las capas visibles o las de `layer_ids`.…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `title` | string |  | `""` |
| `layer_ids` | array de string |  | `null` |
| `paper` | string |  | `"A4"` |
| `orientation` | string |  | `"landscape"` |
| `dpi` | integer |  | `150` |
| `scale` | number |  | `null` |
| `legend` | boolean |  | `true` |
| `scalebar` | boolean |  | `true` |
| `layout_name` | string |  | `""` |

**Devuelve:** Ruta del archivo exportado

### `save_project`

Save the active QGIS project to disk.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string |  | `""` |

**Devuelve:** `status`, `path`, `message`

### `remove_temporary_layers`

Remove from the project ALL temporary layers (memory results of intermediate run_processing steps).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `confirm` | boolean |  | `false` |

**Devuelve:** `status`, `removed`, `layers`

## ArcGIS Pro

`server`: `arcgispro`. Toda respuesta trae `status` (`ok`/`error`) y el resultado dentro de `result`. Los parámetros de cada herramienta de `run_arcpy_tool` se consultan en el chat con `search_arcpy_tools` y `get_arcpy_tool_details`.

### `run_arcpy_tool`

Despacha cualquier funcion de arcpy: ``arcpy.<toolbox>.<tool_name>(**params)``.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `toolbox` | string | sí |  |
| `tool_name` | string | sí |  |
| `params` | object |  | `null` |
| `path_params` | array de string |  | `null` |
| `confirm` | boolean |  | `false` |
| `timeout` | number |  | `300.0` |
| `extensions` | array de string |  | `null` |

**Devuelve:** `status`, `result.output_0` (primera salida de la herramienta), `result.messages`. Enlace: `${steps.<id>.result.output_0}`

### `arcgis_run_model`

Ejecuta una herramienta de una caja de ArcGIS Pro del usuario (.atbx/.tbx: modelo de ModelBuilder o script) TAL CUAL, con ``params`` = {nombre_parametro: valor}. Adaptador de los workflows de AtlasGeo: usa workflow_run con el alias registrado. La caja debe…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `toolbox` | string | sí |  |
| `tool` | string | sí |  |
| `params` | object |  | `null` |
| `timeout` | number |  | `1800.0` |

**Devuelve:** `status`, `result.result.output_0` (salida del modelo), `result.messages`

### `buffer_features`

Genera poligonos de buffer alrededor de las geometrias de entrada.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `in_path` | string | sí |  |
| `out_path` | string | sí |  |
| `distance` | string | sí |  |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.output_0` (ruta de la salida). Enlace: `${steps.<id>.result.output_0}`

### `clip_features`

Recorta (clip) las geometrias de ``in_path`` con la extension de ``clip_path``.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `in_path` | string | sí |  |
| `clip_path` | string | sí |  |
| `out_path` | string | sí |  |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.output_0` (ruta de la salida)

### `project_features`

Reproyecta un dataset a otro sistema de coordenadas.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `in_path` | string | sí |  |
| `out_path` | string | sí |  |
| `out_coor_system` | string | sí |  |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.output_0` (ruta de la salida)

### `copy_dataset`

Copia un dataset (feature class, tabla o raster) a una nueva ubicacion.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `in_path` | string | sí |  |
| `out_path` | string | sí |  |
| `convert` | boolean |  | `false` |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.output_0` (ruta de la copia)

### `create_feature_class`

Crea una feature class vacia en una geodatabase o shapefile folder.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `out_path` | string | sí |  |
| `geometry_type` | string |  | `"POLYGON"` |
| `spatial_reference` | string |  | `null` |
| `timeout` | number |  | `120.0` |

**Devuelve:** `status`, `result.output_0` (ruta de la clase creada)

### `define_raster_projection`

Asigna un sistema de coordenadas a un raster que no tiene uno declarado (no reproyecta datos, solo declara el CRS sobre las coordenadas ya existentes). Para reproyectar un raster que YA tiene CRS usa ``run_arcpy_tool`` con ``management.ProjectRaster``.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `raster_path` | string | sí |  |
| `spatial_reference` | string | sí |  |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `result.raster_path`, `result.spatial_reference`

### `georeference_raster`

Georreferencia un raster sin coordenadas (foto/escaneo) contra puntos de control conocidos, igual que la barra Georreferenciacion de ArcGIS Pro (``arcpy.management.Warp``).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `in_path` | string | sí |  |
| `out_path` | string | sí |  |
| `source_control_points` | array de array | sí |  |
| `target_control_points` | array de array | sí |  |
| `transform_type` | string |  | `"POLYORDER1"` |
| `spatial_reference` | string |  | `null` |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.out_path`

### `export_layers_to_gpkg`

Guarda varias clases de entidad FINALES como capas de UN SOLO GeoPackage (estandar abierto, en vez de un archivo por capa). items = [{"path": "<feature class o capa; los pasos intermedios en 'memory\nombre'>", "name": "nombre de la capa en el gpkg"}].…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `gpkg_path` | string | sí |  |
| `items` | array de object | sí |  |
| `overwrite` | boolean |  | `false` |
| `timeout` | number |  | `600.0` |

**Devuelve:** `status`, `result.gpkg`, `result.layers`, `result.errors`

### `repair_data_sources`

Repara rutas de datos rotas en un proyecto ``.aprx``: reemplaza ``old_path`` por ``new_path`` en todas las capas/tablas del proyecto y reporta las que sigan rotas tras el reemplazo. Guarda el proyecto si el reemplazo tuvo efecto.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project_path` | string | sí |  |
| `old_path` | string | sí |  |
| `new_path` | string | sí |  |
| `timeout` | number |  | `120.0` |

**Devuelve:** `status`, `result.repaired`, `result.changed`, `result.still_broken`

### `export_layout`

Exporta un layout de un proyecto ``.aprx`` a PDF/PNG/JPEG/TIFF.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project_path` | string | sí |  |
| `layout_name` | string | sí |  |
| `out_path` | string | sí |  |
| `out_format` | string |  | `"PDF"` |
| `timeout` | number |  | `300.0` |

**Devuelve:** `status`, `result.exported_to` (ruta), `result.format`

### `load_layers_in_arcgis`

Carga shapefiles, feature classes (.gdb), rasters o nubes LAS/LAZ en ArcGIS Pro.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `data_paths` | array de string | sí |  |
| `project_path` | string |  | `null` |
| `map_name` | string |  | `null` |
| `layer_names` | array de string |  | `null` |
| `open_in_pro` | boolean |  | `true` |
| `mode` | string |  | `"auto"` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `300.0` |
| `workspace` | string |  | `null` |

**Devuelve:** `status`, `message`, `mode` (puente en vivo o `.aprx`)

### `set_layer_symbology`

Simbología de una capa vectorial en la sesión EN VIVO de ArcGIS Pro: símbolo único, valores únicos o colores graduados.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer` | string | sí |  |
| `fill_color` | array de integer |  | `null` |
| `outline_color` | array de integer |  | `null` |
| `outline_width` | number |  | `null` |
| `field` | string |  | `null` |
| `field_colors` | object |  | `null` |
| `map_name` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |
| `mode` | string |  | `null` |
| `color_ramp` | string |  | `null` |
| `colors` | array de array de integer |  | `null` |
| `invert` | boolean |  | `false` |
| `classes` | integer |  | `5` |
| `method` | string |  | `"natural_breaks"` |
| `breaks` | array de number |  | `null` |

**Devuelve:** `status`, `message`

### `set_raster_symbology`

Simbología de una capa raster en la sesión EN VIVO de ArcGIS Pro: estirada, clasificada, valores únicos o composición RGB.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer` | string | sí |  |
| `mode` | string |  | `"stretch"` |
| `bands` | array de integer |  | `null` |
| `stretch_type` | string |  | `null` |
| `min_percent` | number |  | `null` |
| `max_percent` | number |  | `null` |
| `std_devs` | number |  | `null` |
| `color_ramp` | string |  | `null` |
| `colors` | array de array de integer |  | `null` |
| `invert` | boolean |  | `false` |
| `field` | string |  | `null` |
| `classes` | integer |  | `5` |
| `method` | string |  | `"natural_breaks"` |
| `breaks` | array de number |  | `null` |
| `value_colors` | object |  | `null` |
| `map_name` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `message`

### `set_layer_labels`

Activa/desactiva el etiquetado de una capa en el mapa activo de la sesion EN VIVO de ArcGIS Pro.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer` | string | sí |  |
| `enabled` | boolean |  | `true` |
| `label_field` | string |  | `null` |
| `font_size` | number |  | `10.0` |
| `text_color` | array de integer |  | `null` |
| `map_name` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |
| `halo` | boolean |  | `true` |
| `halo_color` | array de integer |  | `null` |
| `halo_size` | number |  | `1.5` |

**Devuelve:** `status`, `message`

### `zoom_to_layer_arcgis`

Centra y ajusta la escala de la vista activa a la extension de una capa, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo y que el mapa de la capa tenga una vista abierta. (Solo ArcGIS Pro. En QGIS se usa `zoom_to_layer`; el sufijo evita que el…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layer` | string | sí |  |
| `map_name` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `message`

### `create_arcgis_layout`

Crea (o reutiliza si ya existe un layout con ese nombre) un layout de impresion con un marco de mapa y lo abre en vista de diseno, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `map_name` | string |  | `null` |
| `page_width` | number |  | `29.7` |
| `page_height` | number |  | `21.0` |
| `page_units` | string |  | `"Centimeters"` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `message`

### `add_map_surround`

Agrega leyenda, norte, barra de escala o tabla de atributos a un layout existente, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo y que el layout ya tenga un marco de mapa (create_arcgis_layout).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `surround_type` | string | sí |  |
| `layer` | string |  | `null` |
| `map_name` | string |  | `null` |
| `map_frame` | string |  | `null` |
| `x` | number |  | `null` |
| `y` | number |  | `null` |
| `width` | number |  | `null` |
| `height` | number |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `message`

### `add_layout_text`

Agrega un texto libre (titulo, nota, mensaje) a un layout existente, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo. Sin ``x``/``y`` se ubica centrado cerca del borde superior.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `text` | string | sí |  |
| `x` | number |  | `null` |
| `y` | number |  | `null` |
| `font_size` | number |  | `18.0` |
| `text_color` | array de integer |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |
| `halo` | boolean |  | `true` |
| `halo_color` | array de integer |  | `null` |
| `halo_size` | number |  | `1.5` |

**Devuelve:** `status`, `message`

### `add_map_grid`

Agrega una grilla de coordenadas o graticula al marco de mapa de un layout existente, en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo y que el layout ya tenga un marco de mapa (create_arcgis_layout).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `layout_name` | string | sí |  |
| `grid_spacing` | number | sí |  |
| `grid_type` | string |  | `"measured"` |
| `grid_name` | string |  | `null` |
| `map_frame` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |

**Devuelve:** `status`, `message`

### `save_arcgis_project`

Guarda el proyecto ``.aprx`` abierto en la sesion EN VIVO de ArcGIS Pro. Requiere el puente activo.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project_path` | string |  | `null` |
| `session_pid` | integer |  | `null` |
| `timeout` | number |  | `60.0` |
| `workspace` | string |  | `null` |

**Devuelve:** `status`, `message`

## ENVI

`server`: `envi`. Los parámetros de cada tarea de `run_envi_task` se consultan en el chat con `get_envi_task_details`.

### `run_envi_task`

Ejecuta una tarea nativa de ENVI en la sesion de ENVI y devuelve sus salidas.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `task_name` | string | sí |  |
| `params` | object |  | `null` |
| `output_dir` | string |  | `null` |
| `overwrite` | boolean |  | `false` |
| `timeout` | number |  | `900.0` |
| `show` | boolean |  | `true` |

**Devuelve:** `status`, `task_name`, `outputs` (parámetro de salida → ruta), `elapsed_s`. Enlace: `${steps.<id>.outputs.OUTPUT_RASTER}`

### `envi_run_model`

Ejecuta un modelo de ENVI Modeler (.model) TAL CUAL: sus tareas en orden, pasando la salida de cada una a la siguiente. `params`: valores del nodo de entradas del modelo ({INPUT_RASTER: ruta, ...}). Las salidas de las tareas finales van a `output_dir`…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `model` | string | sí |  |
| `params` | object |  | `null` |
| `output_dir` | string |  | `null` |
| `overwrite` | boolean |  | `false` |
| `timeout` | number |  | `3600.0` |
| `show` | boolean |  | `true` |

**Devuelve:** `status`, `model`, `outputs` / `salidas` (rutas de salida), `elapsed_s`

### `prepare_landsat_for_envi`

Prepara una escena Landsat 9 para ENVI que no la reconoce: crea junto al original una copia del *_MTL.txt declarada como Landsat 8 (SPACECRAFT_ID) y devuelve su ruta. No modifica el original. Usala cuando ENVI falle al abrir un Landsat 9 (LC09_*). Para…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `mtl_path` | string | sí |  |

**Devuelve:** `status`, `mtl_path` (MTL listo para ENVI), `changed`. Enlace: `${steps.<id>.mtl_path}`

### `envi_display`

Abre uno o varios rasters (rutas) y los muestra como capas en la vista de la sesion de ENVI.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `paths` | array de string | sí |  |

**Devuelve:** `status`, `shown` (lo que se mostró en ENVI)

## Agisoft Metashape

`server`: `metashape`

### `metashape_create_project`

Crea un proyecto .psx vacio con un chunk (CRS opcional, p. ej. 32718). No sobrescribe sin overwrite. Metashape cambia el CRS del chunk al del EXIF al cargar fotos; add_photos lo restaura (y convierte).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `chunk_label` | string |  | `null` |
| `crs_epsg` | integer |  | `null` |
| `overwrite` | boolean |  | `false` |
| `target` | string |  | `"auto"` |

**Devuelve:** Información del proyecto creado (chunk, CRS)

### `metashape_open_project`

Abre un proyecto .psx en TU ventana de Metashape (o en una que abre AtlasGeo). Falla si tu proyecto abierto tiene cambios sin guardar (no se descartan).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `read_only` | boolean |  | `false` |

**Devuelve:** Información del proyecto abierto

### `metashape_import_raster`

Importa un GeoTIFF existente como `orthomosaic` o `dem` en el proyecto (chunk nuevo con `new_chunk=true`). El proyecto debe estar guardado (.psx). `options`: argumentos extra de importRaster.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `project` | string |  | `null` |
| `raster_type` | string |  | `"orthomosaic"` |
| `crs_epsg` | integer |  | `null` |
| `new_chunk` | boolean |  | `false` |
| `chunk_label` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `options` | object |  | `null` |
| `target` | string |  | `"auto"` |
| `timeout` | number |  | `1800.0` |

**Devuelve:** `chunk`, `imported` (ruta), `raster_type`

### `metashape_run_stage`

Ejecuta UNA etapa sobre un proyecto como job (devuelve job_id; usa get_job_status).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `stage` | string | sí |  |
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `quality` | string |  | `"medium"` |
| `photos_dir` | string |  | `null` |
| `multispectral` | boolean |  | `false` |
| `crs_epsg` | integer |  | `null` |
| `product` | string |  | `null` |
| `path` | string |  | `null` |
| `overwrite` | boolean |  | `false` |
| `options` | object |  | `null` |
| `target` | string |  | `"auto"` |
| `calibracion_fija` | boolean |  | `false` |
| `geoide` | string |  | `null` |
| `altura_fotos` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` (`job.state`, `job.products`; en la etapa de exportar, `job.products.path`). Enlace: `${steps.<id>.job.products.path}`

### `process_photos`

Pipeline completo en segundo plano: fotos -> proyecto nuevo -> alinear -> nube densa -> DEM -> ortomosaico -> exportar. Devuelve job_id (usa get_job_status). `products`: dem, orthomosaic, point_cloud, report (default todos). `multispectral=true` agrupa las…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `photos_dir` | string | sí |  |
| `output_dir` | string | sí |  |
| `name` | string |  | `"proyecto"` |
| `quality` | string |  | `"medium"` |
| `products` | array de string |  | `null` |
| `crs_epsg` | integer |  | `null` |
| `overwrite` | boolean |  | `false` |
| `multispectral` | boolean |  | `false` |
| `use_sun_sensor` | boolean |  | `false` |
| `target` | string |  | `"headless"` |
| `calibracion_fija` | boolean |  | `false` |
| `geoide` | string |  | `null` |
| `altura_fotos` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` con `job.products.project`, `job.products.dem`, `job.products.orthomosaic`, `job.products.point_cloud`, `job.products.report`. Al lanzarlo: `job_id`, `output_dir`. Enlace: `${steps.<id>.job.products.orthomosaic}`

### `metashape_run_workflow`

Ejecuta un workflow del usuario (Batch Process de Metashape: alias de workflow_list o ruta al .xml) TAL CUAL, como job fase por fase (get_job_status muestra cada paso). Antes lo valida contra lo que ya tiene el proyecto (orden y dependencias); si un paso…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `workflow` | string | sí |  |
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `desde_paso` | integer |  | `1` |
| `target` | string |  | `"auto"` |
| `solo_validar` | boolean |  | `false` |
| `forzar` | boolean |  | `false` |
| `reporte` | boolean |  | `true` |
| `calibracion_fija` | boolean |  | `false` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` con `job.products.project`, `job.products.calidad`, `job.products.reporte_metashape`, `job.products.reporte_atlasgeo`

### `metashape_import_markers`

Importa puntos de control (GCP) desde CSV/TXT como marcadores. `columns` en notacion de Metashape (n=etiqueta, x/y/z=coordenadas). `check_points`: etiquetas que quedan como puntos de CHEQUEO (fuera del ajuste, miden la exactitud real). Luego hay que ubicarlos…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `columns` | string |  | `"nxyz"` |
| `delimiter` | string |  | `","` |
| `skip_rows` | integer |  | `0` |
| `crs_epsg` | integer |  | `null` |
| `accuracy_m` | number |  | `null` |
| `accuracy_z_m` | number |  | `null` |
| `check_points` | array de string |  | `null` |
| `target` | string |  | `"auto"` |
| `timeout` | number |  | `600.0` |

**Devuelve:** Resultado de la importación de puntos de control

### `metashape_detect_markers`

Detecta dianas codificadas en las fotos y crea marcadores (job). target_type: CircularTarget12bit, CircularTarget14bit, CircularTarget16bit, CircularTarget20bit, CrossTarget, AprilTag36h11...

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `target_type` | string |  | `"CircularTarget12bit"` |
| `tolerance` | integer |  | `50` |
| `options` | object |  | `null` |
| `target` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` (`job.state`, `job.products`)

### `metashape_quality`

Metricas de calidad: % de camaras alineadas, puntos de enlace, error de reproyeccion (px), incertidumbre, RMSE X/Y/Z de puntos de control y de CHEQUEO por marcador, error de posiciones de camara y resolucion de DEM/ortomosaico. Para juzgar si el resultado…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `target` | string |  | `"auto"` |

**Devuelve:** Métricas: % de cámaras alineadas, error de reproyección, RMSE de control y de chequeo, resolución de DEM y ortomosaico

### `metashape_calibrate_reflectance`

Calibra la reflectancia de un proyecto multiespectral (job): ubica los paneles por su QR y/o usa el sensor de irradiancia (sol) y normaliza los valores a reflectancia (float). Antes de construir el ortomosaico.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `use_panels` | boolean |  | `true` |
| `use_sun_sensor` | boolean |  | `false` |
| `locate_panels` | boolean |  | `true` |
| `target` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` (`job.state`, `job.products`)

### `metashape_export_index`

Exporta un indice de bandas del ortomosaico a GeoTIFF (job), p. ej. NDVI '(B5-B3)/(B5+B3)'. Las bandas se llaman B1..Bn (ver metashape_project_info detail=true). No cambia lo que ves en tu ventana.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `formula` | string \| array de string | sí |  |
| `path` | string | sí |  |
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `overwrite` | boolean |  | `false` |
| `options` | object |  | `null` |
| `target` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` (`job.products`: ruta del índice exportado)

### `metashape_export_bands`

Exporta el ortomosaico con todas sus bandas a GeoTIFF (job; reflectancia si se calibro).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `project` | string |  | `null` |
| `chunk` | string \| integer |  | `null` |
| `overwrite` | boolean |  | `false` |
| `save_alpha` | boolean |  | `false` |
| `options` | object |  | `null` |
| `target` | string |  | `"auto"` |

**Devuelve:** Lanza un job y la receta **espera a que termine**: al acabar, su estado queda en `job` (`job.products`: ruta de las bandas exportadas)

## Google Earth Engine

`server`: `gee`

### `gee_search`

Cuenta y lista las escenas disponibles (fecha y % de nubes) de cualquier colección de GEE (`collection` = id del catálogo o asset propio) para un área y un período.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `bbox` | array de number |  | `null` |
| `date_start` | string |  | `""` |
| `date_end` | string |  | `""` |
| `collection` | string |  | `""` |
| `max_cloud_cover` | number |  | `30.0` |
| `limit` | integer |  | `50` |
| `region` | string |  | `""` |
| `region_filter` | string |  | `""` |
| `orbit_pass` | string |  | `""` |
| `cloud_scope` | string |  | `"auto"` |

**Devuelve:** `scenes` (lista; cada escena con su `id`), `count`. Enlace a `params` de un script (p. ej. `scene_id`): `${steps.<id>.scenes.0.id}`

### `gee_preview`

Vista previa SIN descargar: teselas de mapa (`tile_url`) y estadísticas del área de una imagen de GEE, para aprobar el resultado antes de exportarlo. Qué pintar: `source` (id de una imagen del catálogo o asset propio) o `script_id` (script de tu Code Editor que deja la imagen en `variable`: `EXPORT` o `EXPORT.<clave>`). Sin `vis`, se pinta un RGB si la imagen tiene red/green/blue (o la primera banda, con paleta si es un índice) estirado entre los percentiles 2 y 98.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `source` | string |  | `""` |
| `script_id` | string |  | `""` |
| `variable` | string |  | `"EXPORT"` |
| `params` | object |  | `null` |
| `bands` | array de string |  | `null` |
| `vis` | object |  | `null` |
| `scale` | number |  | `0.0` |
| `bbox` | array de number |  | `null` |
| `region` | string |  | `""` |
| `region_filter` | string |  | `""` |
| `workspace` | string |  | `""` |

**Devuelve:** `tile_url` (mapa para ver), `vis`, `stats` (media, mín, máx, p2, p98), `bounds`

### `gee_run_code`

Ejecuta tu propio proceso de Earth Engine, en Python o JavaScript. El código sale de una sola fuente: escrito en la caja (`code`), un archivo de tu PC (`code_file`, `.py` o `.js`, se lee al ejecutar) o un script de tu Code Editor (`script_id`: la ruta del script en tus repositorios, `<repo>/<carpeta>/<nombre>`; `params` cambia fechas, nubes o umbrales sin reescribirlo). El script recibe `AOI` (la geometría de `region`; estándar: `var aoi = AOI;`) y `PARAMS`. El código no se guarda en local.

**Exportar el resultado (opcional):** deja el producto final en la variable `EXPORT` (o varios en un diccionario: `EXPORT = {"ndvi": ndvi, "ndwi": ndwi, "rgb": rgb}`, un archivo por entrada llamado como su clave, con `export_name` como prefijo; si una entrada es una tabla y el formato elegido es de imagen, sale en geojson) y llena `export_destination` (`auto`, `local`, `drive`, `gcs`, `asset`). Al terminar se exporta en la misma corrida, sin escribir la exportación en el código y sin calcular dos veces; vale también para JavaScript con destino local. Formatos de imagen: tif, cog, tif_zip, npy, tfrecord; de tabla: geojson, csv, kml, kmz, shp, gpkg (solo local), tfrecord. En imágenes `export_scale` (m) es obligatorio. Vacío = el script exporta por su cuenta (`gee.export`) o no exporta.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `code` | string |  | `""` |
| `code_file` | string |  | `""` |
| `script_id` | string |  | `""` |
| `lang` | string |  | `""` |
| `params` | object |  | `null` |
| `bbox` | array de number |  | `null` |
| `region` | string |  | `""` |
| `region_filter` | string |  | `""` |
| `export_destination` | string |  | `""` |
| `export_format` | string |  | `""` |
| `export_scale` | number |  | `0.0` |
| `export_crs` | string |  | `""` |
| `export_name` | string |  | `""` |
| `export_drive_folder` | string |  | `""` |
| `export_bucket` | string |  | `""` |
| `export_asset_id` | string |  | `""` |
| `timeout` | number |  | `600.0` |
| `workspace` | string |  | `""` |

**Devuelve:** `result` (lo que el script deja en `result`), `stdout`, `task_ids` y, si se exportó, `export` (`status`, `destination`, `output_path`, `task_id`, `asset_id`; con un diccionario, `export.files.<clave>` con esos mismos datos por archivo). Enlace: `${steps.<id>.export.output_path}` (o `${steps.<id>.export.files.ndvi.output_path}`) o `${steps.<id>.export.task_id}` hacia `gee_download_export`

### `gee_export`

Exporta un dato de Earth Engine tal cual, sin escribir código: `source` es el id de una imagen o tabla del catálogo o de un asset propio (por ejemplo `USGS/SRTMGL1_003`), recortado al área, al workspace, a Google Drive, a Cloud Storage o como asset. Lo que procesa un script se exporta desde `gee_run_code` (su sección Exportar). Formatos de imagen: tif, cog, tif_zip, npy, tfrecord; de tabla: geojson, csv, kml, kmz, shp, gpkg (solo local), tfrecord. `auto` descarga si cabe y si no exporta a Drive.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `source` | string | sí | `""` |
| `name` | string |  | `""` |
| `destination` | string |  | `"auto"` |
| `format` | string |  | `""` |
| `scale` | number |  | `0.0` |
| `crs` | string |  | `""` |
| `bbox` | array de number |  | `null` |
| `region` | string |  | `""` |
| `region_filter` | string |  | `""` |
| `drive_folder` | string |  | `""` |
| `bucket` | string |  | `""` |
| `asset_id` | string |  | `""` |
| `overwrite` | boolean |  | `false` |
| `workspace` | string |  | `""` |

**Devuelve:** `status` (`ok` en local, `exportando` si va a Google), `destination`, `format`, `output_path` (o `output_dir` y `files`), `task_id`, `asset_id`. Enlace: `${steps.<id>.output_path}` o `${steps.<id>.task_id}` hacia `gee_download_export`

### `gee_download_export`

Baja a tu workspace (`<workspace>/outputs/gee/`) los archivos de una exportación a Drive ya COMPLETED (de `gee_export`, de la sección Exportar de `gee_run_code` o de `gee.export`, en cualquier formato: GeoTIFF y sus teselas, CSV, GeoJSON, KML/KMZ, las piezas de un shapefile, TFRecord): pasa su `task_id` (o `name` = descripción de la tarea).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `task_id` | string |  | `""` |
| `name` | string |  | `""` |
| `output_dir` | string |  | `""` |
| `workspace` | string |  | `""` |

**Devuelve:** `state`, `output_dir`, `files` (cada uno con `output_path`). Enlace: `${steps.<id>.files.0.output_path}`

### `gee_validate_output`

Comprueba un resultado descargado (el `output_path` de `gee_export`, de `gee_run_code` o de `gee_download_export`). Vector (.geojson, .gpkg, .zip de shapefile, .kml, .csv de GEE): elementos, CRS, geometrías inválidas o vacías y, con AOI, el % fuera de él. GeoTIFF: CRS, tamaño de píxel, tipo de dato, nodata, estadísticas por banda y, con AOI, el % de píxeles con dato dentro y fuera.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `bbox` | array de number |  | `null` |
| `region` | string |  | `""` |
| `region_filter` | string |  | `""` |

**Devuelve:** `ok`, `issues` (lista de problemas); raster: `valid_pct`, `valid_pct_inside_aoi`, `stats`; vector: `features`, `invalid_geometries`, `outside_aoi_pct`

## Google Colab

`server`: `colab` (11 tools disponibles). Ejecuta Python en el kernel compartido de Google Colab. En recetas
`.atlas.json` está disponible `colab_run_code`; las demás tools de Colab (subida y descarga, Drive, capas, informes
y administración del kernel) se usan desde el chat o la CLI. Esta guía detalla aquí la tool compatible con recetas.

### `colab_run_code`

Ejecuta el código Python en Colab. Si no hay una máquina encendida, conecta una CPU. Las variables del kernel
permanecen disponibles entre llamadas. Para pasarle un archivo local, usa `code_file` en vez de `code`.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `code` | string | sí* |  |
| `code_file` | string | sí* |  |
| `timeout_s` | integer | no | `0` (sin límite de inactividad) |

*Indica `code` o `code_file` como fuente del código.

**Devuelve:** `execution_id`, `status`, `output` y, si el código generó figuras, `files` con sus rutas. El texto
impreso por Python vuelve en `output`.

## Remote sensing (STAC)

`server`: `remote_sensing`

### `search_stac`

Busca escenas satelitales en un catálogo STAC público. Sin credenciales.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `bbox` | array de number | sí |  |
| `date_start` | string | sí |  |
| `date_end` | string | sí |  |
| `max_cloud_cover` | number |  | `15.0` |
| `collection` | string |  | `"sentinel-2-l2a"` |
| `stac_url` | string |  | `"https://earth-search.aws.element84.com/v1"` |
| `limit` | integer |  | `50` |
| `assets` | array de string |  | `null` |

**Devuelve:** Una **lista** de escenas (queda en `items`): cada una con `id`, `collection`, `datetime`, `cloud_cover`, `assets` (banda → URL). Enlace: `${steps.<id>.items.0.id}` o `${steps.<id>.items.0.assets}`

### `download_scene`

Descarga una escena COMPLETA tal como la publica el catálogo: bandas enteras (sin recortar ni reescalar) y TODOS sus archivos de metadatos (MTL/ANG de Landsat, manifest y XML de calibración/ruido de Sentinel-1...), con sus nombres y carpetas originales.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `item_id` | string | sí |  |
| `collection` | string | sí |  |
| `output_dir` | string | sí |  |
| `stac_url` | string |  | `"https://earth-search.aws.element84.com/v1"` |
| `assets` | array de string |  | `null` |
| `max_gb` | number |  | `3.0` |
| `overwrite` | boolean |  | `false` |

**Devuelve:** `item_id`, `output_dir`, `bands` (banda → ruta), `downloaded`, `total_mb`, `mtl_path` (Landsat). Enlace: `${steps.<id>.bands.B04}`

### `download_assets`

Descarga bandas de una escena STAC a GeoTIFF local, recortadas al `bbox` (WGS84).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `assets` | object | sí |  |
| `output_dir` | string | sí |  |
| `bbox` | array de number |  | `null` |
| `bbox_crs` | string |  | `"EPSG:4326"` |
| `overwrite` | boolean |  | `false` |

**Devuelve:** `output_dir`, `downloaded`, `assets` (banda → `output_path`). Enlace: `${steps.<id>.assets.red.output_path}`

### `clip_raster`

Recorta un raster (archivo o URL COG) por `bbox=[minx,miny,maxx,maxy]` y guarda un GeoTIFF nuevo. `bbox_crs` es el CRS del bbox (default WGS84); se reproyecta solo al CRS del raster. Con URLs COG solo se descarga la ventana pedida (rápido y liviano).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `bbox` | array de number | sí |  |
| `bbox_crs` | string |  | `"EPSG:4326"` |

**Devuelve:** `output_path`, `shape`, `input_path`. Enlace: `${steps.<id>.output_path}`

### `merge_rasters`

Une (mosaico) varios rasters de la MISMA banda/índice en un GeoTIFF: típico cuando el área de interés cruza dos escenas/tiles de Sentinel-2. Los que estén en otro CRS se reproyectan al del primero. Donde se solapan gana el primero. Hazlo antes de calcular…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_paths` | array de string | sí |  |
| `output_path` | string | sí |  |

**Devuelve:** `output_path`, `crs`, `shape`, `inputs`

### `apply_cloud_mask`

Enmascara nubes/sombras de una banda o índice con la capa de calidad de la escena.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `band_path` | string | sí |  |
| `scl_path` | string | sí |  |
| `output_path` | string | sí |  |
| `mask_classes` | array de integer |  | `null` |
| `mask_type` | string |  | `"auto"` |

**Devuelve:** `output_path`, `masked_pct`, `masked_pixels`, `mask_type`

## LiDAR

`server`: `lidar`

### `las_info`

Inspecciona un archivo LAS/LAZ y devuelve sus metadatos principales.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |

**Devuelve:** `point_count`, `epsg`, `bbox`, `las_version`, `classification_histogram`

### `classify_noise`

Clasifica como ruido (clase 7) los puntos aislados (outliers estadísticos). Usa PDAL si está; si no, scipy.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `mean_k` | integer |  | `8` |
| `multiplier` | number |  | `3.0` |

**Devuelve:** `output_path` (LAS/LAZ), `noise_points`, `noise_pct`. Enlace: `${steps.<id>.output_path}`

### `classify_ground`

Clasifica puntos de suelo (clase 2 ASPRS) eligiendo automáticamente el mejor motor disponible.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `cell_size` | number |  | `1.0` |
| `height_threshold` | number |  | `0.5` |
| `engine` | string |  | `"auto"` |
| `pdal_method` | string |  | `"smrf"` |
| `pdal_slope` | number |  | `0.15` |
| `pdal_window` | number |  | `18.0` |
| `pdal_threshold` | number |  | `0.5` |
| `pdal_scalar` | number |  | `1.25` |
| `allow_geographic` | boolean |  | `false` |

**Devuelve:** `output_path`, `ground_points`, `ground_pct`

### `classify_vegetation`

Clasifica vegetación baja (3), media (4) y alta (5) por altura sobre el suelo. Requiere suelo (clase 2): ejecuta antes classify_ground. `low`/`high` son los umbrales en metros.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `low` | number |  | `0.5` |
| `high` | number |  | `2.0` |
| `cell_size` | number |  | `1.0` |

**Devuelve:** `output_path`, `low_vegetation`, `medium_vegetation`, `high_vegetation`

### `classify_ml`

Clasifica la nube con machine learning SIN calibrar umbrales: suelo (2), vegetación baja/media/alta (3/4/5), edificios (6) y ruido (7/18). `model="auto"` (default) aprende de la propia nube (auto-entrenamiento con puntos seguros); o el nombre de un modelo…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `model` | string |  | `"auto"` |
| `min_building_height` | number |  | `2.5` |
| `save_model` | string |  | `""` |
| `only_unclassified` | boolean |  | `false` |

**Devuelve:** `output_path`, `class_counts`, `class_names`

### `filter_points`

Elimina/filtra puntos no deseados de una nube LAS/LAZ y guarda el resultado.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `keep_classifications` | array de integer |  | `null` |
| `remove_classifications` | array de integer |  | `null` |
| `min_z` | number |  | `null` |
| `max_z` | number |  | `null` |
| `statistical_outlier_removal` | boolean |  | `false` |
| `sor_k` | integer |  | `8` |
| `sor_std_ratio` | number |  | `2.0` |

**Devuelve:** `output_path`, `kept_points`, `removed_points`, `removed_pct`

### `clip_points`

Recorta una nube LAS/LAZ por rectángulo `bbox=[minx, miny, maxx, maxy]` (en el CRS de la nube) y escribe un LAS nuevo (nunca sobrescribe el original).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `bbox` | array de number | sí |  |

**Devuelve:** `output_path`, `kept_points`, `kept_pct`

### `generate_dem`

Genera un GeoTIFF (DTM o DSM) a partir de una nube de puntos LAS/LAZ.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `resolution` | number |  | `1.0` |
| `surface` | string |  | `"dtm"` |

**Devuelve:** `output_path` (GeoTIFF), `resolution`, `elevation_min`, `elevation_max`, `epsg`, `surface`

### `canopy_height_model`

Genera el modelo de altura del dosel (CHM = DSM - DTM) como GeoTIFF sobre una grilla común, más estadísticas: altura máxima/media y % de cobertura vegetal (celdas >= `vegetation_threshold` m). Requiere una nube con suelo clasificado (corre classify_ground…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `input_path` | string | sí |  |
| `output_path` | string | sí |  |
| `resolution` | number |  | `1.0` |
| `max_height` | number |  | `120.0` |
| `vegetation_threshold` | number |  | `2.0` |

**Devuelve:** `output_path` (GeoTIFF), `height_max`, `height_mean`, `vegetation_cover_pct`

### `point_density`

Calcula la densidad de puntos (puntos/m²) en una grilla sobre la nube LiDAR.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `path` | string | sí |  |
| `cell_size` | number |  | `1.0` |
| `allow_geographic` | boolean |  | `false` |

**Devuelve:** `density_points_per_m2`, `total_points`, `cell_size`

## PostGIS

`server`: `postgis`. Trabaja sobre la conexión activa que registró el usuario.

### `execute_read_query`

Permite al agente ejecutar cualquier consulta SQL de LECTURA (SELECT, WITH/CTE). Una sola sentencia; se rechazan DML/DDL dentro del WITH, SELECT INTO y funciones de archivos/red/sistema.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `query` | string | sí |  |
| `limit` | integer |  | `50` |

**Devuelve:** Una **lista** de filas (queda en `items`). Enlace: `${steps.<id>.items.0.<columna>}`

### `execute_write_query`

Permite al agente ejecutar UNA sentencia de ESCRITURA o DDL (INSERT, UPDATE, DELETE, CREATE TABLE, ALTER TABLE, DROP TABLE).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `query` | string | sí |  |
| `confirm_destructive` | boolean |  | `false` |

**Devuelve:** Texto con el resultado (queda en `text`)

### `spatial_buffer_search`

Registros a menos de `radius_meters` de un punto, con su distancia en metros. Sirve para CUALQUIER CRS de la capa (4326, UTM 32618/32718, 3857...). El punto va en `input_srid` (por defecto lon/lat WGS84; para coordenadas UTM pasa x=este, y=norte e…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `lon` | number | sí |  |
| `lat` | number | sí |  |
| `radius_meters` | number | sí |  |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |
| `limit` | integer |  | `100` |
| `input_srid` | integer |  | `4326` |
| `include_geometry` | boolean |  | `false` |

**Devuelve:** `crs_capa`, `resultados` (lista de filas)

### `find_nearest_neighbors`

Los K registros mas cercanos a un punto (operador GiST <-> cuando la capa esta en metros), con su distancia en metros. Sirve para CUALQUIER CRS de la capa; el punto va en `input_srid` (por defecto lon/lat WGS84).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `lon` | number | sí |  |
| `lat` | number | sí |  |
| `k` | integer |  | `5` |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |
| `input_srid` | integer |  | `4326` |
| `include_geometry` | boolean |  | `false` |

**Devuelve:** `crs_capa`, `resultados` (lista de filas con su distancia)

### `spatial_join`

Cruce espacial (ST_Intersects, ST_Contains, ST_Within, ST_Touches, ST_Crosses). Las tablas pueden estar en esquemas distintos (`schema` para la primera, `join_schema` para la segunda; vacio = el mismo). Si las dos capas tienen distinto CRS reproyecta la…

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `target_table` | string | sí |  |
| `join_table` | string | sí |  |
| `relationship` | string |  | `"ST_Intersects"` |
| `target_geom` | string |  | `"geom"` |
| `join_geom` | string |  | `"geom"` |
| `limit` | integer |  | `50` |
| `schema` | string |  | `"public"` |
| `include_geometry` | boolean |  | `false` |
| `join_schema` | string |  | `""` |

**Devuelve:** Una **lista** de filas (queda en `items`)

### `cluster_points_dbscan`

Agrupa geometrias con DBSCAN (ST_ClusterDBSCAN). `eps_meters` va en METROS reales: si la capa ya esta en un CRS en metros (UTM) se usa tal cual; si esta en grados se mide en la zona UTM de la capa (no en 3857, que distorsiona).

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `eps_meters` | number | sí |  |
| `min_points` | integer |  | `3` |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |

**Devuelve:** `crs_medicion`, `clusters` (lista)

### `validate_and_fix_geometries`

Cuenta las geometrias invalidas. REPARARLAS (UPDATE ... ST_MakeValid sobre el dato original) exige confirm_destructive=true, solo tras la confirmacion explicita del usuario: reparar puede cambiar forma y area.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |
| `confirm_destructive` | boolean |  | `false` |

**Devuelve:** Texto con el resultado (queda en `text`)

### `reproject_geometry_column`

Reproyecta la columna de geometria IN SITU (ALTER TABLE, irreversible): exige confirm_destructive=true tras la confirmacion explicita del usuario. Para no tocar el original, usa ST_Transform en una consulta o tabla nueva.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `target_srid` | integer | sí |  |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |
| `confirm_destructive` | boolean |  | `false` |

**Devuelve:** Texto con el resultado (queda en `text`)

### `create_spatial_index`

Crea un índice espacial GiST en PostGIS. Esencial para acelerar consultas de proximidad/cruce.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |

**Devuelve:** Texto con el resultado (queda en `text`)

### `get_layer_extent`

Calcula la caja delimitadora (Bounding Box / BBOX) en formato WKT.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `geom_column` | string |  | `"geom"` |
| `schema` | string |  | `"public"` |

**Devuelve:** Caja envolvente en WKT (texto)

### `get_geojson_layer`

Genera una FeatureCollection GeoJSON completa desde la base de datos.

| Parámetro | Tipo | Obligatorio | Por defecto |
|---|---|---|---|
| `table_name` | string | sí |  |
| `geom_column` | string |  | `"geom"` |
| `limit` | integer |  | `100` |
| `schema` | string |  | `"public"` |

**Devuelve:** La capa en GeoJSON (texto)

## Bases de datos locales, biblioteca y workflows (gateway)

`server`: `__local__`. Herramientas propias de AtlasGeo; en una receta no hace falta poner `server`.

### `spatial_db_query`

Ejecuta una consulta de LECTURA sobre una BD espacial (SpatiaLite/GeoPackage) por NOMBRE registrado o RUTA directa. Habilita funciones ST_* si mod_spatialite está disponible. Para geometrías usa ST_AsGeoJSON(geom) o ST_AsText(geom). Solo SELECT/WITH/PRAGMA…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `db` | string | sí |  | Nombre registrado o ruta a la BD. |
| `sql` | string | sí |  | Consulta de LECTURA (SELECT/WITH/PRAGMA). Para geometrias usa ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible. |
| `params` | array de string |  |  | Parámetros posicionales de la consulta (todas como texto). |
| `limit` | integer |  | `20` | Número máximo de filas devueltas (aplicado en SQL, no trae la tabla entera a memoria). |
| `attach` | object |  |  | Para JOIN entre varias BDs en una sola consulta: mapa {alias: nombre_registrado_o_ruta}. Cada BD queda disponible como '<alias>.<tabla>' dentro del SQL. Ej: attach={'ref': 'catastro'} y luego 'SELECT… |

**Devuelve:** `columns`, `rows` (lista de filas), `truncated`, `db`. Enlace: `${steps.<id>.rows.0.0}` (fila 0, columna 0)

### `spatial_db_write`

ESCRIBE en una BD espacial (SpatiaLite/GeoPackage) por NOMBRE registrado o RUTA: crea tablas e indices, inserta y actualiza. Antes de escribir dile al usuario que vas a cambiar. BORRAR o sobrescribir (DROP, DELETE, TRUNCATE, REPLACE, UPDATE sin WHERE) se…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `db` | string | sí |  | Nombre registrado o ruta a la BD (SpatiaLite/GeoPackage). |
| `sql` | string | sí |  | Sentencias de ESCRITURA/DDL: INSERT, UPDATE ... WHERE, CREATE TABLE/INDEX, ALTER TABLE ... ADD y las funciones de SpatiaLite (AddGeometryColumn, CreateSpatialIndex...). Hasta 20 sentencias separadas… |
| `confirm_destructive` | boolean |  | `false` | SOLO despues de preguntar al usuario y recibir su confirmacion explicita. Lo exigen DROP, DELETE (con o sin WHERE), TRUNCATE, REPLACE, ALTER ... DROP y UPDATE sin WHERE. |
| `confirm_global_write` | boolean |  | `false` | Necesario para ESCRIBIR en una BD GLOBAL (registrada, fuera de los workspaces activos). SOLO si el usuario pidio modificar esa base y lo confirmo tras decirle cual y que cambiaras. En BDs de un… |

**Devuelve:** `db`, `sentencias`, `filas_afectadas`

### `spatial_db_extent`

Calcula el bounding box (extent) de una capa de una BD espacial: WKT y [minx, miny, maxx, maxy]. Útil para conocer el área de un dataset antes de cruzarlo con otro, definir un zoom/mapa, o validar que una carga de datos cayó en el lugar esperado.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `db` | string | sí |  | Nombre registrado o ruta a la BD. |
| `table` | string | sí |  | Tabla/capa a inspeccionar. |
| `geom_column` | string |  | `"geom"` | Columna de geometria (default 'geom'). |

**Devuelve:** `table`, `bbox`, `wkt`, `geometry_column`

### `db_create`

Crea una base de datos espacial **nueva** en `outputs/` del workspace (el de la ejecución o el que elijas), sin abrir ningún programa: GeoPackage, SpatiaLite o Geodatabase de archivo (`.gdb`). La registra para verla en las listas de bases (la `.gdb`, al guardarle su primera capa). Si ya existe, la reutiliza.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `format` | string | sí |  | `gpkg`, `spatialite` o `gdb`. |
| `name` | string | sí |  | Nombre de la base (archivo en `outputs/`). |
| `target_workspace` | string |  |  | Workspace donde se crea (por defecto, el de la ejecución o la sesión). |

**Devuelve:** `path`, `db`, `format`

### `db_save_layers`

Guarda capas vectoriales (archivos o resultados de otras cajas) como **tablas** de una base del workspace (`.gpkg`, `.sqlite` o `.gdb`; la crea si no existe). Solo escribe en bases dentro del workspace: las globales son de solo lectura. Reemplazar una tabla que ya existe pide confirmación (en una receta, «reemplazar las salidas que ya existan» al ejecutar).

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `db` | string | sí |  | Base de destino: nombre registrado o ruta (p. ej. `${steps.<db_create>.path}`). |
| `layers` | array | sí |  | Capas: `[{"path": "capa.gpkg", "name": "tabla"}]`. |
| `confirm_destructive` | boolean |  | `false` | Reemplazar tablas existentes (solo con confirmación del usuario). |

**Devuelve:** `path`, `db`, `layers`

### `db_extract_layer`

Extrae un **subconjunto** de una tabla de una base registrada (local SpatiaLite/GeoPackage o PostGIS/Supabase) a un GeoPackage en `outputs/` del workspace, reproyectado a su UTM. Filtra por atributo y/o por un área (las entidades que intersectan un AOI). La base no se modifica. En el editor de workflows es la caja para **cargar datos de una base**.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `source` | string | sí |  | `spatial_db` (base local) o `postgis` (PostGIS/Supabase). |
| `db` | string |  |  | Base local registrada (con `source=spatial_db`). |
| `conn` | string |  |  | Conexión PostGIS/Supabase registrada (con `source=postgis`). |
| `schema` | string |  | `"public"` | Esquema (solo PostGIS). |
| `table` | string | sí |  | Tabla o capa con geometría. |
| `where` | string |  |  | Filtro por atributo, p. ej. `NOMBDIST = 'OXAPAMPA'`. |
| `intersects` | string |  |  | Ruta de una capa (AOI): solo las entidades que la intersectan. |
| `output_name` | string |  |  | Nombre del GeoPackage (por defecto, el de la tabla). |

**Devuelve:** `path`, `features`, `epsg`, `table`

### `spatial_db_create_index`

Crea un índice sobre una tabla de una BD espacial (por NOMBRE registrado o RUTA). spatial=false: índice B-Tree normal para WHERE/JOIN/ORDER BY (columnas alfanuméricas). spatial=true: índice espacial R-Tree sobre una columna de geometría -- IMPRESCINDIBLE…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `db` | string | sí |  | Nombre registrado o ruta a la BD. |
| `table` | string | sí |  | Tabla a indexar. |
| `column` | string | sí |  | Columna a indexar. |
| `confirm_global_write` | boolean |  | `false` | Necesario para ESCRIBIR en una BD GLOBAL (registrada, fuera de los workspaces activos). SOLO si el usuario pidio modificar esa base y lo confirmo. Se respalda automaticamente antes. |
| `spatial` | boolean |  | `false` | Si true, crea un indice espacial R-Tree (critico para ST_Intersects/ST_Contains/etc. en tablas grandes) sobre 'column' como columna de geometria. Si false, crea un indice B-Tree normal (para… |

**Devuelve:** `index`, `table`, `column`, `type`, `already_existed`

### `geometry_preflight`

VERIFICACION PREVIA (solo lectura) antes de intersectar/unir/disolver/buffer: valida las geometrias del SUBCONJUNTO que vas a usar ('where'; la tabla entera solo si el usuario lo pide con tabla_completa=true) y comprueba si hay indice espacial. Devuelve…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `conn` | string |  |  | Conexion PostGIS/Supabase registrada. Indica 'conn' O 'db', no ambos. |
| `db` | string |  |  | BD SpatiaLite/GeoPackage (nombre registrado o ruta). Indica 'db' O 'conn', no ambos. |
| `table` | string | sí |  | Tabla/capa que se va a usar en el analisis. |
| `schema` | string |  | `"public"` | Esquema (solo PostGIS). |
| `geom_column` | string |  | `"geom"` | Columna de geometria. |
| `where` | string |  |  | Condicion SQL (solo lo que va despues de WHERE, sin ';') que acota el SUBCONJUNTO a usar. Se valida solo esa parte. Obligatoria en tablas grandes salvo tabla_completa=true. |
| `tabla_completa` | boolean |  | `false` | Validar la tabla entera. SOLO si el usuario pidio validar toda la tabla. |

**Devuelve:** `estado` (`ok` / `revisar` / `falta_filtro`), `subconjunto` (inválidas), `indices`, `recomendaciones`

### `postgis_conn_query`

Ejecuta una consulta de LECTURA (SELECT/WITH) sobre una conexión PostGIS registrada por NOMBRE. Habilita funciones ST_* (ST_Intersects, ST_Buffer, ST_AsGeoJSON). Solo SELECT/WITH (nunca escribe).

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `conn` | string | sí |  | Nombre de la conexión PostGIS registrada (atlasgeo add-postgis). |
| `sql` | string | sí |  | Consulta de LECTURA (SELECT/WITH). Para geometrias usa ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible. |
| `params` | array de string |  |  | Parámetros posicionales de la consulta (todas como texto). |
| `limit` | integer |  | `20` | Número máximo de filas devueltas. |

**Devuelve:** Filas de la consulta

### `db_migrate`

Migra una BD espacial REGISTRADA (SpatiaLite/GeoPackage o PostGIS) a una conexion PostGIS de destino (p. ej. un proyecto Supabase configurado en la WebUI) o, en sentido inverso, a un archivo .gpkg (target = ruta .gpkg de una BD registrada o dentro de un…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `source` | string | sí |  | BD de ORIGEN por NOMBRE registrado: una BD espacial (spatial_db_list: SpatiaLite/GeoPackage) o una conexion PostGIS (postgis_conn_list). |
| `target` | string | sí |  | DESTINO. Una conexion PostGIS por NOMBRE (p. ej. el proyecto Supabase que el usuario registro en la WebUI) O la RUTA de un archivo .gpkg de una BD registrada o dentro de un workspace (exporta de… |
| `tables` | array de string |  |  | Tablas a migrar. Si se omite, todas las del origen. |
| `where` | object |  |  | Migrar solo PARTE de las filas: {tabla: condicion SQL del origen}, p. ej. {"predios": "distrito = 'Yanacancha' AND area > 500"}. Una sola condicion, sin ';'. Las tablas sin entrada se copian… |
| `columns` | object |  |  | Migrar solo ALGUNAS columnas: {tabla: [columnas]} (incluye la de geometria si la quieres). Las tablas sin entrada se copian con todas sus columnas. |
| `schema` | string |  |  | Esquema destino. Por defecto atlasgeo_<origen> (nuevo, no pisa nada). |
| `source_schema` | string |  | `"public"` | Esquema de origen (solo si el origen es PostGIS). |
| `if_exists` | `fail` \| `append` \| `replace` |  | `"fail"` | Si la tabla ya existe en destino: fail (default), append o replace (requiere confirm_replace). |
| `dry_run` | boolean |  | `true` | true (default): solo el plan (tablas, filas, SRID, avisos) sin escribir. false: ejecuta. Muestra el plan al usuario y pide confirmacion antes de poner false. |
| `confirm_replace` | boolean |  | `false` | Solo con if_exists=replace y confirmacion explicita del usuario: borra esa tabla destino. |
| `confirm_global_write` | boolean |  | `false` | Solo si el destino es un GeoPackage GLOBAL (registrado, fuera de los workspaces) y el usuario pidio escribir en el: se respalda antes. En un workspace o en PostGIS no hace falta. |
| `enable_rls` | boolean |  | `true` | Activa Row Level Security en las tablas nuevas (recomendado en Supabase). |
| `detalle_columnas` | boolean |  | `false` | true devuelve cada columna como objeto (origen/destino/tipo). Por defecto el informe es compacto para gastar pocos tokens. |
| `limit_rows` | integer |  |  | Solo para pruebas: copia como maximo N filas por tabla. |
| `install_postgis` | boolean |  | `false` | Instala la extension PostGIS en el destino si falta (es un REQUISITO). Solo con confirmacion explicita del usuario; sin esto, la migracion se detiene si PostGIS no esta instalado. |

**Devuelve:** Reporte de la migración (plan o resultado)

### `biblioteca_find`

Busca archivos en la Biblioteca global por texto, tipo (rasters, elevacion, vectores, workflows, metashape...) y/o AOI (bbox WGS84 [minlon, minlat, maxlon, maxlat]): devuelve rutas absolutas con CRS, extension y resolucion. Usalo ANTES de descargar datos que…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `texto` | string |  |  | Palabras del nombre o ruta del archivo (todas deben aparecer), p. ej. 'sentinel 2026'. |
| `tipo` | string |  |  | Categoria (rasters, nubes_puntos, imagenes, grupos_fotos, scripts, documentos, otros) o subtipo (elevacion, imagen, raster, nube_puntos, foto_gps = foto con GPS en el EXIF, grupo_fotos = carpeta de… |
| `bbox` | array de number |  |  | AOI [minlon, minlat, maxlon, maxlat] en WGS84 (eje X, eje Y): solo archivos que lo intersectan. |
| `carpeta` | string |  |  | Buscar solo en esa carpeta de la Biblioteca. |
| `limit` | integer |  | `50` |  |

**Devuelve:** `total`, `resultados` (lista; cada uno con `path`). Enlace: `${steps.<id>.resultados.0.path}`

### `resolve_resource`

Encuentra un archivo por su nombre: primero en el workspace en foco y despues en la Biblioteca global (lo del workspace gana si hay uno con el mismo nombre).

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `nombre` | string | sí |  | Nombre (o parte) del archivo buscado, p. ej. 'dem_oxapampa'. |

**Devuelve:** `encontrado_en` (`workspace` / `biblioteca`), `resultados` (cada uno con `path`). Enlace: `${steps.<id>.resultados.0.path}`

### `run_generated_script`

REUTILIZA un script ya validado por su id, SIN reenviar el código (ahorra tokens): se carga de generated_scripts o de los cerebros (aprendizaje/base), pasa la inspección de seguridad y corre en el sandbox. Encuentra el id con list_generated_scripts(query=...).

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `script_id` | string | sí |  | Id del script guardado (ver list_generated_scripts). |
| `server` | `qgis` \| `arcgispro` \| `metashape` \| `rustgis` \| `spatialite` \| `postgis` \| `executor` |  |  | Opcional: servidor donde se guardó. |
| `args` | array de string |  |  | Argumentos de línea de comandos del script. |
| `timeout` | number |  |  | Segundos máximos (default del sandbox, máx. 300). |
| `env` | object |  |  | Variables de entorno extra (sin secretos). |

**Devuelve:** Salida del script validado

### `workflow_run`

Ejecuta un workflow del usuario TAL CUAL (sin cambiar sus parametros) con el adaptador de su programa. Metashape: job fase por fase que guarda tras cada paso y deja el reporte junto al proyecto (tras un error, retoma con from_step; despues llama…

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `name` | string | sí |  | Alias del workflow. |
| `project` | string |  |  | Metashape: proyecto (.psx). Sin el, el abierto en la ventana. |
| `from_step` | integer |  | `1` | Metashape y recetas de AtlasGeo: retomar desde este paso (el que fallo), sin repetir los anteriores (la receta reutiliza sus resultados). |
| `target` | `auto` \| `live` \| `headless` |  | `"auto"` |  |
| `parameters` | object |  |  | QGIS/ArcGIS/ENVI y recetas de AtlasGeo: valores de las entradas ({nombre: valor}; rutas de entrada y de salida). workflow_info lista las entradas. |
| `confirm_overwrite` | boolean |  | `false` | Recetas de AtlasGeo: permite que sus pasos reemplacen salidas que ya existen. SOLO si el usuario lo confirmo tras decirle cuales. |
| `tool` | string |  |  | ArcGIS: herramienta de la caja .atbx a ejecutar (si tiene varias). |
| `output_dir` | string |  |  | ENVI: carpeta de salidas (default: junto a la entrada). |
| `validate_only` | boolean |  | `false` |  |
| `force` | boolean |  | `false` | Lanzar aunque la validacion encuentre problemas. |
| `fixed_calibration` | boolean |  | `false` | Metashape: fija la calibracion del EXIF antes de AlignPhotos (vuelos solo nadir sin GCP, donde la autocalibracion aplasta el DEM). Usala si AlignPhotos fallo por deriva de la focal. |

**Devuelve:** La respuesta del programa del workflow: Metashape, un job que la receta espera (`job.products`); un modelo de QGIS, `output`; uno de ENVI, `outputs`

## RustGIS

`server`: `rustgis`. Sus herramientas reciben las capas **por nombre**, no por ruta: primero se carga el archivo con `rustgis_run_command` (`layer.addData`). Los parámetros de las más de 900 herramientas de GeoLibre se consultan en el chat con `rustgis_describe_tool` (dependen de la versión instalada).

### `rustgis_run_command`

Ejecuta un comando de RustGIS por id con sus parametros JSON (ids y parametros: rustgis_search_commands). Ej.: layer.addData carga un archivo; share.exportLayer guarda una capa vectorial a archivo.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `command` | string | sí |  | Id del comando, p. ej. layer.addData |
| `params` | object |  |  | Parametros del comando |

**Devuelve:** Según el comando. `layer.addData`: `layersAdded` (nombre de la capa cargada) y `result`. `share.exportLayer`: guarda la capa en el archivo indicado. Enlace: `${steps.<id>.layersAdded.0}`

### `rustgis_run_tool`

Ejecuta una herramienta de geoproceso. Su salida se agrega al mapa como capa nueva; el nombre viene en layersAdded.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `tool` | string | sí |  | Id de la herramienta |
| `params` | object |  |  | Parametros de la herramienta por nombre; las capas van POR NOMBRE |

**Devuelve:** `layersAdded` (nombre de la capa creada), `notices`, `result`. Enlace: `${steps.<id>.layersAdded.0}`

### `rustgis_read_features`

Lee filas de atributos de una capa vectorial, opcionalmente filtradas con un where.

| Parámetro | Tipo | Obligatorio | Por defecto | Descripción |
|---|---|---|---|---|
| `layer` | string | sí |  | Nombre o id de la capa |
| `where` | string |  |  | Clausula where; vacio = todas |
| `fields` | array |  |  | Solo estos campos |
| `limit` | integer |  |  | Maximo de filas (20 por defecto, max. 200) |
| `order_by` | string |  |  | Ordenar por este campo |
| `descending` | boolean |  |  |  |
| `selected` | boolean |  |  | Solo las filas seleccionadas |

**Devuelve:** Cuántas filas cumplen el `where` y las filas (cada una con `_row`, `_lon`, `_lat` y sus campos)
