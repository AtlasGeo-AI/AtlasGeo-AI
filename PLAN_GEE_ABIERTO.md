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

1. **Catálogo y helpers genéricos** — hecho
   - `gee_catalog` (`tools/gee_catalog.py` + `engine/op_catalog.py`): índice de las 1184 colecciones del STAC
     público y fichas en `~/.atlasgeo/gee_catalog/` (30 días). La primera búsqueda tarda cerca de un minuto.
   - De la ficha se derivan, sin tablas por sensor: roles espectrales por longitud de onda (o por nombre corto de
     banda si el catálogo no la trae, p. ej. HLS), escala/offset, la regla de máscara de nubes (bits o clases de
     nube, sombra y cirro; la nieve no) y la propiedad de % de nubes. Con el catálogo real: 156 colecciones
     ópticas admiten índices y 90 tienen máscara. Para Sentinel-2 y Landsat la regla coincide con la verificada.
   - `engine/dataset.py`: colección filtrada, máscara, reflectancia, roles e índices para cualquier id (también
     assets propios, con ficha mínima).
   - Helpers `gee.*` en `gee_run_code` (Python y JS): `collection`, `mask_clouds`, `to_reflectance`,
     `add_roles`, `index`, `card`. En JS las fichas viajan por entorno (ids escritos como texto o en PARAMS).
     El helper `export` queda para la fase 2.
   - `gee_search` y `gee_timeseries` reciben `collection` (id) en vez de `sensor`.
   - Tests con el catálogo simulado (`tests/stac_fixtures.py`, `tests/conftest.py`).
   - Mejoras de la máscara (helper, sin tool aparte): `method` = auto | qa | cloudscore. Cloud Score+ para
     Sentinel-2, por defecto en L1C porque el catálogo declara QA60 vacía en 2022-2024. Aviso en `warnings`
     cuando una colección óptica no tiene máscara. `cloud_mask_summary` en la ficha dice qué se enmascara.
2. **Exportar** — hecho
   - `engine/exporter.py`: una sola exportación para `gee_export` y `gee.export` (Python y JS). Imagen: tif,
     cog, tif_zip, npy, tfrecord. Tabla: geojson, csv, kml, kmz, shp, gpkg (solo local), tfrecord. Destinos
     local, Drive, Cloud Storage y asset; `auto` pasa a Drive si GEE rechaza la descarga por tamaño. No
     sobrescribe archivos (overwrite con confirmación) ni assets.
   - `gee_export(source=<id> | script_id + variable EXPORT + params)`: la caja reutilizable de los workflows.
   - `download_image`/`download_table` de los scripts guardados delegan en el exportador.
   - `gee_download_export` baja cualquier formato de Drive y rechaza tareas de asset o Cloud Storage;
     `gee_validate_output` valida también vectores (elementos, CRS, geometrías inválidas, % fuera del AOI).
   - Tests: `test_gee_export.py` (ee simulado) y `test_gee_js_helpers.py` (el runner real en Node con un
     módulo de Earth Engine simulado).
3. **Quitar composite, script y PRESETS** — hecho
   - Borrados `op_composite.py`, `op_script.py` e `imagery.py`; de `gee_recipes.py` salen `PRESETS`, el generador de
     código JS/Python (`to_js`, `to_py`) y las recetas de composite. `dataset.geometry` reemplaza a `imagery._geom`.
   - `engine/sources.py`: el origen común de `gee_export` y `gee_preview` (`source` = id, o `script_id` + `variable`).
   - `gee_preview(source | script_id, params, bands, vis)`: RGB automático si hay bandas de rol, paleta en índices,
     estiramiento p2-p98 y estadísticas del AOI.
   - Gateway y workflows: `find_tool_for_task` enruta "componer / índice en GEE" a `gee_run_code`; `CRS_ARGS` pasa a
     `gee_export`; una receta `.atlas.json` con `gee_composite` o `gee_script` se marca con su reemplazo
     (`recipes.REMOVED_TOOLS`).
   - Se pierde la composición automática de tiles de la misma fecha cuando una escena no cubría el AOI (era parte de
     composite); en un script se hace con un `.mosaic()` de las escenas de ese día.
   - Skill v2.0 (sincronizada al cerebro BASE), `COMANDOS.md`, `HERRAMIENTAS.md`, `README.md` y tests.
4. **Recetas de fábrica** — hecho
   - `builtin_mcps/gee/recipes/` (Python, versionadas, solo lectura): `gee_index_composite`, `gee_rgb_composite`
     (color verdadero o falso color), `gee_water_mask` (MNDWI, o NDWI sin SWIR; ráster o polígonos con `area_ha`) y
     `gee_annual_series` (una banda por año, con temporada opcional). Cualquier colección óptica; dejan el resultado
     en `EXPORT`. Sus parámetros van en la cabecera `PARAMS:` (JSON).
   - `load_saved_code` las encuentra por `script_id` si el usuario no tiene un script propio con ese nombre; no se
     editan y no las bloquea la preferencia de lenguaje. `gee_list_recipes(query, name)` las lista con sus `params`
     (en scripts del usuario los deduce de las lecturas de `PARAMS`).
   - Editor de workflows: en las cajas `gee_export` y `gee_preview`, `script_id` es una lista (recetas de fábrica y
     mis scripts) y `params` un formulario, con el mismo mecanismo que los algoritmos de QGIS/ENVI/RustGIS.

## Pendientes por decidir

- Si `gee_mask_clouds` como tool devuelve una imagen exportable o solo se usa dentro de los scripts (por ahora
  existe solo como helper `gee.mask_clouds`). Decidido: queda como helper.
- Si se mantiene el video MP4 en la primera versión.
