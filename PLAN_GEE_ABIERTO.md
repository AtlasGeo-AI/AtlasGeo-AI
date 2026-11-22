# Plan: GEE abierto a todo el catálogo

Objetivo: que AtlasGeo tenga el poder completo de Google Earth Engine, sin limitarse a una lista fija de sensores.
GEE se trabaja escribiendo código: el centro es `gee_run_code` con funciones de ayuda genéricas, y las recetas
guardadas (`script_id` + `params`) evitan que el LLM vuelva a escribir lo que ya funcionó.

## Decisiones

- **Se elimina `PRESETS`** (`tools/gee_recipes.py`). Toda colección se resuelve desde el catálogo de GEE (STAC
  público): id, bandas, longitud de onda, escala, offset, banda de calidad y fechas. Una copia en caché evita
  consultarlo en cada llamada.
- **Se elimina `gee_composite`** (`engine/op_composite.py`). Componer pasa a ser una receta de `gee_run_code`.
- **Se elimina `gee_script`**: generaba código a partir de los parámetros de composite. `gee_run_code` ya guarda el
  código que ejecuta y `gee_list_recipes` / `gee_push_script` lo listan y lo llevan al Code Editor.
- **Índices por longitud de onda**, no por nombre de banda: el rojo, el NIR o el SWIR de cualquier sensor óptico se
  eligen con la longitud de onda que declara el catálogo. Las fórmulas siguen en una única fuente (`INDICES`).
- **Exportar es una sola tool** para imágenes y tablas, con todos los destinos y formatos que GEE admite.

## Tools finales

| Tool | Estado | Cambio |
|---|---|---|
| `gee_status` | existe | ninguno |
| `gee_catalog` | nueva | busca colecciones por texto y devuelve su ficha |
| `gee_search` | existe | acepta cualquier id de colección |
| `gee_run_code` | existe | helpers precargados (ver Fase 1) |
| `gee_mask_clouds` | nueva | máscara de nubes de cualquier sensor óptico, como tool y como helper |
| `gee_export` | nueva | imagen o tabla, directo / Drive / Cloud Storage / asset, todos los formatos |
| `gee_task_status` | existe | ninguno |
| `gee_download_export` | existe | baja cualquier formato de Drive, no solo `.tif` |
| `gee_preview` | existe | previsualiza la imagen que deja un script (`script_id` + `params`) |
| `gee_validate_output` | existe | valida también vectores (geometrías, CRS, recuento, recorte al AOI) |
| `gee_timeseries` | existe | cualquier colección, banda o índice |
| assets, recetas, Code Editor | existen | ninguno |
| `gee_composite`, `gee_script` | se eliminan | |

## Formatos de `gee_export`

| Objeto | Destino | Formatos |
|---|---|---|
| Imagen | directo al workspace (48 MiB) | GeoTIFF, GeoTIFF en ZIP por banda, NPY |
| Imagen | Drive / Cloud Storage | GeoTIFF / COG, TFRecord |
| Imagen | asset | asset |
| Tabla | directo al workspace | CSV, GeoJSON, KML, KMZ; SHP y GPKG convertidos en local |
| Tabla | Drive / Cloud Storage | CSV, GeoJSON, KML, KMZ, SHP, TFRecord |
| Tabla | asset | asset |
| Colección de imágenes | Drive | video MP4 (opcional) |

El destino `auto` descarga directo si cabe y, si no, exporta a Drive. Ningún destino sobrescribe un archivo o asset
existente sin confirmación.

## Fases

1. **Catálogo y helpers genéricos**
   - `gee_catalog` y la ficha de colección en caché (`~/.atlasgeo/`).
   - Helpers precargados en `gee_run_code` (Python y JS): `mask_clouds(img)` (SCL de Sentinel-2, QA_PIXEL de
     Landsat 4-9, QA de MODIS y regla genérica por bits de calidad), `to_reflectance(img)`, `index(img, nombre)` y
     `export(obj, ...)`.
   - `gee_search` y `gee_timeseries` leen la ficha del catálogo en vez de `PRESETS`.
   - Tests unitarios con el catálogo simulado.
2. **Exportar**
   - `gee_export` con la tabla de formatos de arriba.
   - `gee_download_export` para cualquier formato y `gee_validate_output` para vectores.
3. **Quitar composite, script y PRESETS**
   - Borrar `op_composite.py`, `op_script.py` y lo que quede sin uso en `imagery.py`.
   - `gee_preview` sobre `script_id` + `params`.
   - Gateway: `router.py`, `local_tools.py`, `server.py`, `capabilities.py` (enrutar "componer / índice en GEE" a
     `gee_run_code` + receta).
   - Workflows: `recipe_data.py` (`CRS_ARGS`), `tool_outputs.py`, `workflow_editor.js`. Las recetas `.atlas.json`
     que usen `gee_composite` se marcan como inválidas con un mensaje que indica la receta de reemplazo.
   - Skill `procesamiento_en_la_nube_gee.md`, agente `atlas-teledeteccion`, `COMANDOS.md`, `HERRAMIENTAS.md`,
     `README.md` y tests.
4. **Recetas de fábrica** de `gee_run_code`, parametrizadas por colección, fechas, AOI e índice: compuesto de índice,
   compuesto RGB, máscara de agua y serie anual. Quedan en el catálogo de workflows como cajas de GEE.

## Pendientes por decidir

- Si `gee_mask_clouds` como tool devuelve una imagen exportable o solo se usa dentro de los scripts.
- Si se mantiene el video MP4 en la primera versión.
