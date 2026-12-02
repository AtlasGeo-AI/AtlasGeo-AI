---
name: teledeteccion-procesamiento-en-la-nube
description: >
  Usar para calcular en la nube de Google (Earth Engine) composites sin nubes, índices, clasificaciones y series de
  tiempo sobre áreas grandes o periodos largos, con cualquier colección del catálogo, exportando solo el resultado.
  Activar cuando el usuario mencione: Earth Engine, GEE, procesar en la nube, área grande, muchos años de imágenes,
  serie de tiempo de NDVI, mosaico sin nubes, mediana anual, mi laptop es lenta, no quiero descargar escenas.
version: 2.0
actualizado: 2026-11-22
revisar_antes: 2027-05-22
confianza: media
menciona_software: true
areas: [teledeteccion, nube]
---

# Procesamiento en la nube (Google Earth Engine)

## Cuándo usar
- El área o el periodo hacen inviable descargar y procesar escenas en el equipo (cientos de escenas, años de datos).
- Se necesita un **mosaico sin nubes**, un **índice**, una **clasificación** o una **serie de tiempo** de un área.
- Para un área pequeña y una sola fecha, el flujo de catálogo + descarga recortada (`teledeteccion-seleccion-y-descarga`) es más simple.

## Antes de empezar
1. Llama a `gee_status`. Si no está listo, **no intentes procesar**: explica al usuario el `next_step`.
2. **Iniciar sesión con Google es una acción del usuario**: la primera vez se abre la página de Google en el navegador [F3] (botón «Conectar con Google» en la
   pestaña GEE de la WebUI, o `atlasgeo gee login`). Nunca pidas ni guardes su contraseña.
3. Hace falta el **ID de un proyecto de Google Cloud** propio o con permisos, registrado en Earth Engine con uso no comercial [F3] (`atlasgeo gee project <id>`).
4. Define: **área** (rectángulo lon/lat, o el **polígono** de un archivo del usuario con un filtro por nombre), **periodo**,
   **colección**, **índice o bandas**, **escala** y tolerancia a nubes.

## Flujo recomendado
1. **Colección:** `gee_catalog(query=...)` (palabras en inglés) busca en todo el catálogo; `gee_catalog(collection=<id>)` da la ficha:
   bandas con longitud de onda, escala y offset, roles espectrales (red, nir, swir...) y `cloud_mask_summary` (qué se enmascara y con
   qué método). Revisa la ficha antes de escribir código: no adivines ids ni nombres de banda.
2. **Escenas:** `gee_search(collection=<id>, ...)` cuenta y lista las escenas del periodo (no descarga). Con un área pequeña usa
   `cloud_scope='aoi'`: filtra por las nubes **sobre el área** y no por las de la escena entera. Si hay pocas, amplía el periodo antes de
   subir la tolerancia de nubes.
3. **Reutiliza antes de programar:** `find_tool_for_task('<la tarea>')` responde directo si ya hay un análisis que la resuelve en los
   repositorios del usuario, en los que sigue (de colegas) o en lo que subió a mano (AtlasGeo los rastrea solo): úsalo tal cual con su
   `script_id`; si no hay, da la ruta de las tools para importarlas. Luego `gee_list_recipes(query=...)`. Hay recetas de fábrica para cualquier colección óptica:
   `gee_index_composite` (compuesto de un índice), `gee_rgb_composite` (color verdadero o falso color), `gee_water_mask` (agua en
   ráster o polígonos con su área) y `gee_annual_series` (una banda por año). `gee_list_recipes(name=...)` da sus `params`; se usan
   con `gee_run_code(script_id=..., params={...})` y se previsualizan con `gee_preview(script_id=...)`. Un script de los repositorios del
   usuario (`gee_list_code_editor_scripts`; el usuario dice cuál: `<repo>/<carpeta>/<nombre>`) se vuelve a correr igual, cambiando
   solo zona, fechas, nubes o umbrales.
4. **Si no existe, escribe UN script** con `gee_run_code`, parametrizado desde el principio (lee `PARAMS`). En JavaScript, completo con
   `ee` explícito para que el mismo script corra abierto en el Code Editor, e importando las tools del repositorio de tools de
   AtlasGeo-AI en vez de reescribirlas (rutas en `gee_status().lib`, agrupadas en `preproceso/`, `escenas/`, `mosaicos/` y las que
   agregue el usuario): `nubes.<sensor>.preparar` (máscara, reflectancia y bandas por nombre), `buscar.escenas` (nubes de la
   escena y, si no alcanza, sobre el área) y `cobertura.mosaico` (una sola fecha: la escena con menos nubes sobre el área, rellenada
   solo con tiles del mismo día; huecos menores al 15 % quedan con la nube de la base y los demás sin dato; fechas anteriores solo si el
   usuario lo pide; reporta `fecha_base`, `cobertura_pct` y `composicion_pct`; `cobertura.mediana` solo si la fecha no importa). En
   Python puedes usar los helpers `gee.*`:
   `gee.collection(id, date_start, date_end, max_cloud=...)` (filtra por el AOI, enmascara nubes y agrega las bandas de rol en
   reflectancia), `gee.index(img, 'ndvi')`, `gee.mask_clouds(img, id, method)` y `gee.export(...)`. Estándar: `var aoi = AOI;` para el
   área, lo que cambia entre corridas en el diccionario `PARAMS` (también la resolución de los productos, `PARAMS.scale` en metros, que
   decide el usuario; pásala a la lib con `{scale: PARAMS.scale}`) y el resultado final en la variable `EXPORT` (uno, o
   `{nombre: resultado}`). Encabezado: primera línea `// <qué hace>` y segunda `// tags: <palabras clave>` (así el script se
   encuentra después; si faltan, AtlasGeo las deduce del código). El código no se guarda en local: el JavaScript que corre bien se sube solo a donde diga el usuario
   (`script_name` = `<repo>/<carpeta>/<nombre>`; si no lo dijo, pregúntale), con AOI y PARAMS de esa corrida para abrirlo y correrlo
   allá. Un análisis nunca va al repositorio de tools: ahí solo van tools reutilizables.
5. **Antes de exportar**, `gee_preview(script_id=...)` (o `source=<id>` para una imagen del catálogo): el usuario ve el resultado sobre un
   mapa con sus estadísticas. Si no le convence, ajustar periodo, nubes o índice y repetir; no exportar a ciegas.
6. **Exporta** en la misma corrida de `gee_run_code`, con su sección Exportar: `export_destination`, `export_format`, `export_scale` y
   `export_crs='workspace'` exportan lo que quedó en `EXPORT` (Python o JavaScript; varios resultados en un diccionario
   `EXPORT = {'ndvi': ndvi, 'agua': agua}`, un archivo por clave): imagen (tif, cog...) o tabla (geojson, shp, csv,
   gpkg...) al workspace, a Drive, a Cloud Storage o como asset. `gee_export(source=<id>)` es solo para bajar un dato del catálogo o un
   asset tal cual (sin script). Con destino `auto`, si no cabe en la descarga directa sigue por Drive;
   luego `gee_task_status` y `gee_download_export(task_id)` para bajarlo al workspace. El exterior del área y las nubes salen como
   **nodata** (-9999), no como 0.
7. Para una **tendencia o estacionalidad** basta `gee_timeseries(collection=<id>, index=...)` (tabla fecha-valor, sin imágenes).
8. Comprueba el resultado con `gee_validate_output(path, region=<AOI>)` (raster: recorte, huecos, nodata, CRS; vector: geometrías
   inválidas, elementos fuera del área) y cárgalo en el programa de trabajo del usuario para revisarlo antes de seguir.
9. Registra colección, periodo, escenas usadas, reductor, escala y el `script_id` (trazabilidad).

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Reductor del composite | Mediana por defecto: resiste nubes y sombras residuales (criterio práctico) |
| Máscara de nubes | La banda de calidad de la colección (`qa`); en Sentinel-2, Cloud Score+ (`cloudscore`) cuando la banda de calidad está incompleta (criterio práctico) |
| Escala | La resolución nativa de la colección; subirla solo para que el resultado quepa o para áreas muy grandes (criterio práctico) |
| Nubes máximas | 30 % por defecto; bajar si hay muchas escenas, subir si hay pocas (criterio práctico) |
| Descarga directa | Tope de unos 32 MB por petición y 10 000 píxeles por lado [F1]; por encima, exportar a Drive |
| Cuota no comercial | Nivel Community: 150 horas de cómputo al mes por proyecto; al agotarse sigue funcionando con menor paralelismo [F2] |

## Reglas duras
- **No** proceses sin comprobar `gee_status`; **no** inventes un ID de proyecto.
- **No** subas datos privados del usuario a la nube sin avisarle: el procesamiento en la nube envía las geometrías de consulta a Google.
- **No** repartas el trabajo en varios proyectos para esquivar la cuota: los términos del servicio lo prohíben [F2].
- **No** mezcles colecciones en una serie sin armonizar bandas y escala.
- **No** descargues pasos intermedios: todo el proceso va dentro de GEE y se exporta solo el producto final.
- Si `warnings` dice que la colección no tiene máscara de nubes, avisa al usuario: el resultado puede traer nubes.

## Errores frecuentes
- Pedir un área grande a resolución nativa con destino `local`: supera el tope; subir `scale` o usar `auto`/`drive`.
- Confundir `gee` (helpers de AtlasGeo) con `ee` (la API de Earth Engine): `gee.Image` no existe, es `ee.Image`.
- Olvidar que MODIS tiene 250 m: no sirve para parcelas pequeñas.
- Comparar composites de periodos con estaciones distintas.
- Lon/lat invertidos en el bbox.

## Validación
- El composite tiene datos en todo el área (revisar huecos por nubes persistentes).
- El rango del índice es plausible (NDVI entre -1 y 1).
- El número de escenas usadas es suficiente y está registrado.

## Qué reportar al usuario
Colección, periodo, número de escenas combinadas, reductor, máscara usada, escala, ruta del resultado (o tarea de Drive) y límites
(huecos por nubes, resolución, avisos de máscara).

## Herramientas
AtlasGeo: `gee_status`, `gee_catalog(query | collection)`, `gee_search(collection, bbox|region, date_start, date_end,
max_cloud_cover, cloud_scope)`, `gee_run_code(code | script_id, params, region, export_destination, export_format, export_scale,
export_crs)` con los helpers `gee.*`, `gee_preview(source | script_id, params, region, bands, vis)`, `gee_export(source, destination,
format, scale, crs)`, `gee_timeseries(collection, index | band, ...)`, `gee_list_recipes(name)`, `gee_task_status(task_id)`,
`gee_download_export(task_id)` y `gee_validate_output(path, region)`. Casi todas aceptan `bbox` o `region` (ruta de un archivo de
polígonos) con `region_filter` (texto del polígono, p. ej. el distrito). Un asset propio del usuario se usa igual que una colección
del catálogo, por su id. Un ráster local no se puede subir a GEE sin un bucket de Cloud Storage; un polígono local sí sirve como región.
Índices: ndvi, ndwi, mndwi, ndmi, nbr, savi, evi (en cualquier colección óptica).

## Fuentes
- [F1] Google (vigente). ee.Image.getDownloadURL: límites de tamaño de petición y de rejilla. https://developers.google.com/earth-engine/apidocs/ee-image-getdownloadurl — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Google (vigente). Earth Engine noncommercial tiers: cuotas mensuales por nivel y términos. https://developers.google.com/earth-engine/guides/noncommercial_tiers — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Google (vigente). Earth Engine: autenticación e inicialización con un proyecto de Cloud. https://developers.google.com/earth-engine/guides/auth — verificado: 2026-10-10 — tipo: doc-oficial
