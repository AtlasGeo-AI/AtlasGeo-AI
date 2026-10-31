---
name: teledeteccion-procesamiento-en-la-nube
description: >
  Usar para calcular en la nube de Google (Earth Engine) composites sin nubes, índices y series de tiempo sobre áreas
  grandes o periodos largos, descargando solo el resultado y no las escenas. Activar cuando el usuario mencione: Earth
  Engine, GEE, procesar en la nube, área grande, muchos años de imágenes, serie de tiempo de NDVI, mosaico sin nubes,
  mediana anual, mi laptop es lenta, no quiero descargar escenas.
version: 1.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
menciona_software: true
areas: [teledeteccion, nube]
---

# Procesamiento en la nube (Google Earth Engine)

## Cuándo usar
- El área o el periodo hacen inviable descargar y procesar escenas en el equipo (cientos de escenas, años de datos).
- Se necesita un **mosaico sin nubes** (mediana del periodo), un **índice** o una **serie de tiempo** de un área.
- Para un área pequeña y una sola fecha, el flujo de catálogo + descarga recortada (`teledeteccion-seleccion-y-descarga`) es más simple.

## Antes de empezar
1. Llama a `gee_status`. Si no está listo, **no intentes procesar**: explica al usuario el `next_step`.
2. **Iniciar sesión con Google es una acción del usuario**: la primera vez se abre la página de Google en el navegador [F3] (botón «Conectar con Google» en la
   pestaña GEE de la WebUI, o `atlasgeo gee login`). Nunca pidas ni guardes su contraseña.
3. Hace falta el **ID de un proyecto de Google Cloud** propio o con permisos, registrado en Earth Engine con uso no comercial [F3] (`atlasgeo gee project <id>`).
4. Define: **área** (rectángulo lon/lat, o el **polígono** de un archivo del usuario con un filtro por nombre), **periodo**,
   **sensor** (o un asset propio del usuario en GEE), **índice o bandas**, **escala** y tolerancia a nubes.

## Flujo recomendado
1. `gee_search` para contar y revisar escenas del periodo (consulta ligera; no descarga). Con un área pequeña usa
   `cloud_scope='aoi'`: filtra por las nubes **sobre el área** (`aoi_cloud`) y no por las de la escena entera, que descarta imágenes
   limpias sobre el área.
2. Si hay pocas escenas, ampliar el periodo antes de subir la tolerancia de nubes.
3. **Antes de descargar**, `gee_preview`: el usuario ve el resultado sobre un mapa en la pestaña de la WebUI, con sus estadísticas
   y el código equivalente. Si no le convence, ajustar periodo, nubes o índice y repetir; no descargar a ciegas.
4. Elegir según el objetivo:
   - Imagen representativa del periodo → `gee_composite` (mediana) con máscara de nubes.
   - Tendencia o estacionalidad → `gee_timeseries` (tabla fecha-valor, sin imágenes).
   Para UNA imagen (`best_scene` o `scene_ids`): si no cubre todo el área, la herramienta suma sola los tiles de la **misma fecha**
   que lo completan; revisa `coverage` en la respuesta (cubierto, tiles agregados y `warning` si falta área).
5. Si el resultado no cabe en la descarga directa (48 MiB), la herramienta indica qué `scale` usar (o `as_uint8=true` para un RGB en
   8 bits, 4 veces menos peso); para áreas grandes usa `to_drive=true`, luego `gee_task_status` y `gee_download_export(task_id)` para
   bajarlo al workspace. `crs='workspace'` entrega el GeoTIFF en el EPSG UTM del workspace (para medir áreas y distancias).
   El exterior del área y las nubes salen como **nodata** (-9999 en float, 0 en 8 bits), no como 0.
6. Comprobar el GeoTIFF con `gee_validate_output(path, region=<AOI>)` (recorte, huecos, nodata, CRS) y cargarlo en el programa de trabajo del usuario (QGIS, ArcGIS Pro o ENVI) para revisarlo antes de seguir.
7. Cada análisis queda guardado como **receta** (parámetros, región y código JavaScript y Python): otro día se reutiliza con
   `gee_list_recipes` en vez de programarlo de nuevo. Registrar sensor, periodo, escenas usadas, reductor y escala (trazabilidad).

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Reductor del composite | Mediana por defecto: resiste nubes y sombras residuales (criterio práctico) |
| Escala | La resolución nativa del sensor; subirla solo para que el resultado quepa o para áreas muy grandes (criterio práctico) |
| Nubes máximas | 30 % por defecto; bajar si hay muchas escenas, subir si hay pocas (criterio práctico) |
| Descarga directa | Tope de unos 32 MB por petición y 10 000 píxeles por lado [F1] |
| Cuota no comercial | Nivel Community: 150 horas de cómputo al mes por proyecto; al agotarse sigue funcionando con menor paralelismo [F2] |

## Reglas duras
- **No** proceses sin comprobar `gee_status`; **no** inventes un ID de proyecto.
- **No** subas datos privados del usuario a la nube sin avisarle: el procesamiento en la nube envía las geometrías de consulta a Google.
- **No** repartas el trabajo en varios proyectos para esquivar la cuota: los términos del servicio lo prohíben [F2].
- **No** mezcles sensores en una serie sin armonizar bandas y escala.
- Los índices solo aplican a sensores ópticos; el radar usa sus bandas (VV, VH).

## Errores frecuentes
- Pedir un bbox grande a resolución nativa y descargar en directo: supera el tope; subir `scale` o exportar a Drive.
- Olvidar que MODIS tiene 250 m: no sirve para parcelas pequeñas.
- Comparar composites de periodos con estaciones distintas.
- Lon/lat invertidos en el bbox.

## Validación
- El composite tiene datos en todo el área (revisar huecos por nubes persistentes).
- El rango del índice es plausible (NDVI entre -1 y 1).
- El número de escenas usadas es suficiente y está registrado.

## Qué reportar al usuario
Sensor y colección, periodo, número de escenas combinadas, reductor, escala, ruta del resultado (o tarea de Drive) y límites
(huecos por nubes, resolución).

## Herramientas
AtlasGeo: `gee_status` (estado y sensores), `gee_search(bbox, date_start, date_end, sensor, max_cloud_cover)`,
`gee_composite(bbox, date_start, date_end, sensor, index, bands, reducer, scale, to_drive)`,
`gee_preview(...)` (mapa y estadísticas sin descargar), `gee_timeseries(...)`, `gee_script(...)` (solo el código),
`gee_list_recipes(name)`, `gee_task_status(task_id)`, `gee_download_export(task_id)` (baja una exportación de Drive al workspace) y
`gee_validate_output(path, region)` (comprueba un GeoTIFF generado). Casi todas aceptan `bbox` o `region` (ruta de un archivo de polígonos) con
`region_filter` (texto del polígono, p. ej. el distrito). `sensor` también acepta `asset:<id de un asset propio>` (sin índices).
Un archivo de ráster local del usuario no se puede subir a GEE sin un bucket de Cloud Storage; sí se puede usar un asset ya subido
a su cuenta, o un polígono local como región.
Sensores: `sentinel2`, `landsat8`, `landsat9`, `modis-vi`, `sentinel1`. Índices: ndvi, ndwi, mndwi, ndmi, nbr, savi, evi.

## Fuentes
- [F1] Google (vigente). ee.Image.getDownloadURL: límites de tamaño de petición y de rejilla. https://developers.google.com/earth-engine/apidocs/ee-image-getdownloadurl — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Google (vigente). Earth Engine noncommercial tiers: cuotas mensuales por nivel y términos. https://developers.google.com/earth-engine/guides/noncommercial_tiers — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Google (vigente). Earth Engine: autenticación e inicialización con un proyecto de Cloud. https://developers.google.com/earth-engine/guides/auth — verificado: 2026-10-10 — tipo: doc-oficial
