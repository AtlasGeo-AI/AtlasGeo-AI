---
name: gis-lidar-terreno-dosel
description: >
  Usar este skill para procesar nubes de puntos LiDAR (.las/.laz): clasificar suelo,
  generar DTM/DSM, altura del dosel (CHM), cobertura vegetal, densidad, limpieza y recorte.
  Activar cuando el usuario mencione: LiDAR, LAS, LAZ, nube de puntos, MDT, MDS, DTM, DSM,
  CHM, altura de árboles, dosel, biomasa, terreno, ruido. Usa las tools del MCP `lidar`.
---

# LiDAR: terreno y dosel

## Flujo estándar (en este orden)

1. **Inspeccionar** — `las_info(path)`: puntos, clases, bbox, EPSG. Si no hay EPSG, avisa al usuario.
2. **Calidad** — `point_density(path, cell_size)`: detecta huecos antes de generar modelos.
3. **Limpiar** (si hay ruido) — `filter_points(input, output, remove_classifications=[7,18],
   statistical_outlier_removal=true)`. Nunca sobrescribe el original.
4. **Suelo** — `classify_ground(input, output)`. Sin esto no hay DTM ni CHM correctos.
5. **Modelos**
   - `generate_dem(input, output, resolution, surface="dtm")` para terreno; `"dsm"` para superficie.
   - `canopy_height_model(input, output, resolution)` → CHM + altura máxima/media + % de cobertura vegetal.
6. **Recortar** área de interés — `clip_points(input, output, bbox=[minx,miny,maxx,maxy])` (en el CRS de la nube).
7. **Cerrar** — `generate_job_report` (reporte automático con productos y linaje).

## Parámetros útiles

| Objetivo | Resolución sugerida |
|---|---|
| Terreno regional (densidad < 4 pts/m²) | 2–5 m |
| Terreno detallado (4–20 pts/m²) | 1 m |
| Dosel/árboles individuales (> 20 pts/m²) | 0.5 m |

## Reglas

- Trabaja siempre dentro de un workspace: los productos quedan junto al original y se catalogan solos.
- Si `classify_ground` usó la heurística (`method` ≠ PDAL) dilo: no es SMRF/PMF completo.
- Un CHM con mucho 0 en zonas boscosas suele indicar suelo mal clasificado, no ausencia de árboles.
- CRS: las alturas están en las unidades del CRS de la nube; si es geográfico (grados) avisa antes de calcular áreas.
