---
name: gis-flujo-sentinel2-stac
description: >
  Usar este skill para obtener y analizar imágenes Sentinel-2 desde catálogos STAC:
  buscar escenas, descargar bandas recortadas al área de interés, enmascarar nubes,
  calcular índices (NDVI, NDWI, NBR, EVI...) y detectar cambios entre fechas. Activar
  cuando el usuario mencione: Sentinel-2, Sentinel, STAC, escenas, imágenes satelitales,
  deforestación, cambios multitemporales, quemas, agua, índices espectrales. Usa el MCP
  `remote_sensing`; NO programes descargas ni cálculos de bandas.
---

# Sentinel-2 con STAC (sin programar)

## Flujo

1. **Buscar** — `search_stac(bbox, date_start, date_end, max_cloud_cover=15)`. `bbox` en WGS84
   `[minx, miny, maxx, maxy]` (lon/lat). Elige la escena con menos nubes y fecha adecuada.
2. **Descargar solo el área de interés** —
   `download_assets(assets={"red": ..., "nir": ..., "scl": ...}, output_dir, bbox)`.
   Los `assets` salen de la salida de `search_stac`. Usa **el mismo bbox** para todas las
   bandas y para todas las fechas: así comparten grilla.
3. **Enmascarar nubes** — `apply_cloud_mask(band_path, scl_path, output_path)` por cada banda.
4. **Índice** — `compute_spectral_index(index, bands, output_path, scale=0.0001, offset=-0.1)`

| Índice | Bandas requeridas | Para qué |
|---|---|---|
| ndvi, savi | nir, red | vigor de vegetación |
| evi | nir, red, blue | vegetación densa (usa reflectancia real: scale/offset) |
| ndwi, mndwi | green + nir / swir | agua |
| nbr | nir, swir | severidad de quemas |
| ndre | nir, rededge | clorofila / estrés |

5. **Cambios entre fechas** — calcula el mismo índice en dos fechas (mismo bbox, misma época
   del año) y usa `change_detection(before, after, threshold=0.1)`: % de pérdida/ganancia y hectáreas.
6. **Cerrar** — `generate_job_report`.

## Reglas

- Sentinel-2 L2A posterior a 2022 trae un desplazamiento de +1000 en los DN: para EVI/SAVI usa
  `scale=0.0001, offset=-0.1`. Para NDVI/NDWI el efecto es pequeño pero conviene aplicarlo igual.
- Compara siempre fechas de la misma estación; una diferencia estacional no es un cambio real.
- El SCL viene a 20 m: `apply_cloud_mask` lo remuestrea solo a la banda.
- Si necesitas reproyectar o mosaicar, usa QGIS (`gdal:warpreproject`, `gdal:merge`) — no escribas código.
