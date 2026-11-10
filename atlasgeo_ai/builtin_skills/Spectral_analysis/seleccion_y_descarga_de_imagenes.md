---
name: teledeteccion-seleccion-y-descarga
description: >
  Usar para elegir sensor y buscar, filtrar y descargar imágenes satelitales (Sentinel-2, Landsat, Sentinel-1) mediante
  catálogos STAC, recortadas al área de interés, con criterios de nubosidad, fecha y estación. Activar cuando el usuario
  mencione: conseguir imágenes, descargar Sentinel, descargar Landsat, STAC, catálogo, qué satélite usar, resolución, frecuencia
  de revisita, escena, cobertura de nubes, imagen más reciente, imágenes gratuitas.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, datos]
---

# Selección y descarga de imágenes satelitales

## Cuándo usar
- El usuario necesita imágenes y no sabe qué sensor, fecha o producto elegir.
- Hay que buscar en un catálogo y descargar **solo el área de interés**.
- Después de descargar, el siguiente paso es `teledeteccion-optica-preproceso-indices` (o `sar-sentinel1-preproceso-inundaciones`).

## Antes de empezar
Necesitas: **área** (bbox o polígono, en longitud/latitud), **fechas o estación**, **qué se quiere detectar** (define la resolución espectral y espacial), **tolerancia a nubes** y
**frecuencia** (una imagen o serie). Si el usuario no sabe qué elegir, guíalo con la tabla; si pide "la más reciente sin nubes", explica que depende de la zona y del periodo y propón una ventana.

## Flujo recomendado
1. **Elegir el sensor** con la tabla según el objetivo y la resolución necesaria.
2. **Buscar en el catálogo** con bbox y fechas y un máximo de nubosidad; si hay pocas escenas, ampliar la ventana temporal antes de relajar la nubosidad.
3. **Revisar las candidatas**: fecha, porcentaje de nubes, línea base o colección, **cobertura real del área de interés** (la nubosidad de la escena completa no equivale a la del área).
4. **Seleccionar** la mejor por área limpia y por estación comparable con otras fechas.
5. **Descargar con recorte** al área de interés y **con el mismo recorte** para todas las bandas y fechas, de modo que compartan rejilla.
6. **Descargar también la capa de calidad/clasificación** de nubes (SCL o QA_PIXEL).
7. **Registrar** los identificadores de escena, fechas y nivel para trazabilidad.

## Parámetros y criterios
| Sensor | Resolución espacial | Revisita | Cuándo elegirlo |
|---|---|---|---|
| Sentinel-2 (MSI) | 10, 20 y 60 m según banda [F1] | Cerca de 5 días con dos satélites (en el ecuador) [F1] | Detalle medio, vegetación, agua, uso del suelo desde 2015 |
| Landsat 8/9 (OLI/TIRS) | 30 m (óptico), 100 m remuestreado a 30 m (térmico) [F2] | 16 días por satélite; unos 8 combinando 8 y 9 [F2] | Series largas (archivo desde 1972), térmico, comparación histórica |
| Sentinel-1 (SAR C) | 10 m en modo IW [F3] | 6–12 días [F3] | Nubosidad persistente, agua e inundaciones |

**Archivo histórico**: Landsat es el registro más largo de observación óptica de la Tierra (series desde la década de 1970) [F2][F4].

## Reglas duras
- **No** prometas "la imagen de hoy": la disponibilidad depende de la revisita y de la nubosidad.
- **No** mezcles productos (L1C y L2A, Collection 1 y 2) en una serie sin armonizar.
- **No** descargues escenas completas si solo hace falta una ventana pequeña (peso y tiempo).
- **No** cambies el bbox entre fechas.
- Respeta las **licencias y los términos** de cada proveedor y cita la fuente.

## Errores frecuentes
- Elegir por el porcentaje de nubes de la escena y no del área de interés.
- Fechas de distintas estaciones al comparar.
- bbox en el orden equivocado (x e y) o en un CRS distinto al esperado por el catálogo (longitud/latitud).
- Descargar solo las bandas ópticas y olvidar la capa de calidad.

## Validación
- Todas las bandas descargadas comparten rejilla y extensión.
- Las escenas elegidas cubren totalmente el área de interés y el porcentaje de nubes en el AOI es aceptable.
- Metadatos (fecha, sensor, nivel) registrados.

## Qué reportar al usuario
Escenas elegidas (fecha, sensor, nubosidad en el AOI), por qué se eligieron, qué quedó fuera, ruta de descarga y siguiente paso.

## Herramientas
AtlasGeo: `search_stac(bbox, date_start, date_end, max_cloud_cover, collection, stac_url)` busca en el catálogo; `download_assets(assets, output_dir, bbox)` baja solo la ventana; `apply_cloud_mask(band_path, scl_path, output_path)`
aplica la máscara (SCL, QA_PIXEL o Fmask); `clip_raster` recorta lo ya descargado; `merge_rasters` une tiles vecinos cuando el área cruza dos escenas (`covers_bbox: false`); `download_scene` baja la escena completa con sus metadatos cuando el producto es de nivel 1 (`needs_calibration`) y hay que calibrarlo. El `bbox` es `[minx, miny, maxx, maxy]` en longitud/latitud.
Catálogos (`stac_url`), ambos abiertos y sin cuenta: `earth-search` (por defecto) y `planetary-computer` (añade MODIS, Landsat nivel 1, Sentinel-3 y Sentinel-5P, HLS y ASTER).
Con `list_stac_collections(stac_url, query)` se ve qué colecciones hay antes de elegir `collection`. Las URL de `planetary-computer` ya vienen firmadas.
En colecciones sin nubes (radar, DEM, MODIS) el filtro `max_cloud_cover` se ignora. Los productos netCDF de Sentinel-3 y Sentinel-5P no son rásteres COG: no se recortan con `download_assets`.

## Fuentes
- [F1] ESA / Copernicus (vigente). Sentinel-2 mission: MSI, bandas, resoluciones y revisita. https://sentiwiki.copernicus.eu/web/s2-mission — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Wulder, M. A. et al. (2019). Current status of Landsat program, science, and applications. Remote Sensing of Environment 225:127–147. https://doi.org/10.1016/j.rse.2019.02.015 — verificado: 2026-10-10 — tipo: paper
- [F3] ESA / Copernicus (vigente). Sentinel-1 mission: modos, resolución y revisita. https://sentiwiki.copernicus.eu/web/s1-mission — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] STAC (vigente). SpatioTemporal Asset Catalog: especificación de catálogos de imágenes. https://stacspec.org/en — verificado: 2026-10-10 — tipo: estandar
