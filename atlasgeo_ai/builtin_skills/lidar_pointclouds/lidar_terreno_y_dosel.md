---
name: lidar-terreno-dosel
description: >
  Usar para producir modelos desde una nube de puntos LiDAR clasificada: MDT (terreno), MDS (superficie), modelo de altura del
  dosel (CHM), cobertura vegetal, densidad y recortes, eligiendo resolución según la densidad de puntos y comprobando que los
  productos sean fiables. Activar cuando el usuario mencione: MDT, MDS, DTM, DSM, CHM, altura de árboles, dosel, copas,
  biomasa, cobertura vegetal, densidad de puntos, resolución del modelo, recortar nube, modelo de elevación desde LiDAR.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [lidar, terreno, forestal]
---

# LiDAR: modelos de terreno y dosel

## Cuándo usar
- Generar MDT, MDS y CHM desde una nube LAS/LAZ.
- Estimar altura y cobertura de vegetación a partir de la nube.
- Antes, la nube debe tener **suelo clasificado y ruido tratado**: `lidar-filtrado-suelo-calidad`. Para nubes sin clasificar, `lidar-clasificacion-ml`.

## Antes de empezar
Necesitas: **la nube** con CRS horizontal y vertical, **su densidad** (puntos por m² y huecos), **producto** deseado (MDT, MDS, CHM, curvas) y **uso** (ingeniería, hidrología, forestal). Si el usuario pide una resolución,
**contrasta con la densidad real**: no se puede pedir una celda más fina que el espaciado de puntos sin inventar datos. Si el CRS horizontal es geográfico, **reproyecta** antes (`gis-crs-datums-proyecciones`). Pregunta
qué **unidad vertical** y qué **referencia** (elipsoidal u ortométrica) tiene.

## Flujo recomendado
1. **Inspeccionar** la nube: puntos, clases, rango Z, CRS y densidad (`las_info`, `point_density`).
2. **Limpiar ruido** si hay (outliers bajos/altos) y comprobar suelo clasificado; si el suelo no está, clasificarlo antes (`classify_ground`).
3. **Elegir la resolución** de producto de acuerdo con la densidad de puntos de **suelo** (para MDT) o de **todos** (para MDS) [F1][F2].
4. **MDT**: interpolar solo puntos de suelo; revisar huecos bajo vegetación densa y edificios [F2].
5. **MDS**: usar el máximo (o el percentil alto) por celda sobre todos los puntos (techos, copas).
6. **CHM** = MDS − MDT; para dosel, preferir **CHM sin huecos** (rellenar huecos de forma controlada) y limitar alturas máximas físicamente plausibles [F3].
7. **Cobertura vegetal**: proporción de celdas con CHM por encima de un umbral de altura definido por el usuario.
8. **Recortar** al área de interés con margen para evitar efectos de borde; **verificar** los productos con hillshade y perfiles.

## Parámetros y criterios
| Objetivo | Resolución sugerida |
|---|---|
| Terreno regional (densidad menor a 4 pts/m²) | 2–5 m (criterio práctico) |
| Terreno detallado (4–20 pts/m²) | 1 m (criterio práctico) |
| Dosel/árboles individuales (más de 20 pts/m²) | 0.5 m (criterio práctico) |
| Regla de coherencia | La celda debe contener varios puntos de suelo; celdas más finas que el espaciado medio solo interpolan [F2] |
| Umbral de vegetación en CHM | Lo define el objetivo (p. ej. 2 m en la herramienta de AtlasGeo por defecto); declarar el usado (criterio práctico) |

Los CHM desde interpolación simple del máximo contienen **huecos ("pits")** dentro de las copas; existen algoritmos para generarlos libres de huecos [F3]. La detección de árboles individuales se apoya en máximos locales del CHM suavizado [F4].

## Reglas duras
- **Nunca** pidas un MDT sin suelo clasificado; el MDT con todos los retornos es un MDS.
- **Nunca** reportes alturas sin decir si el CHM es MDS−MDT y con qué resolución.
- **Nunca** uses una resolución más fina que la densidad lo permite.
- **No** interpretes un CHM de 0 en un bosque como "sin árboles": suele ser **suelo mal clasificado**.
- **Nunca** sobrescribas la nube; los productos van a una carpeta nueva.

## Errores frecuentes
- CHM con muchos huecos negativos o ceros por MDT por encima del MDS (suelo mal clasificado).
- Edificios dentro del MDT (mesetas) por ventana de filtro pequeña.
- Agua con retornos escasos: huecos y valores erráticos.
- Mezclar celdas de CRS en grados con alturas en metros.
- Bordes de recorte con efecto de borde (menor densidad).

## Validación
- Hillshade del MDT sin mesetas ni hoyos; perfiles transversales coherentes.
- Alturas del CHM comparadas con mediciones de campo de una muestra (RMSE y sesgo).
- MDT contra puntos de control independientes (`lidar-filtrado-suelo-calidad`).
- Cobertura y altura máxima/media plausibles para el bioma.

## Qué reportar al usuario
Densidad de la nube, método de interpolación, resolución y por qué, estadísticas del CHM (altura máxima y media, % cobertura con el umbral usado), comparación con campo si existe, limitaciones y rutas de salida.

## Herramientas
Herramientas de AtlasGeo (LiDAR): `las_info`, `point_density`, `filter_points`, `classify_ground`, `generate_dem(input, output, resolution, surface="dtm"|"dsm")`, `canopy_height_model(input, output, resolution, vegetation_threshold)`, `clip_points(input, output, bbox)`.
El flujo es siempre dentro de un workspace; si dejó una lección, guárdala con `log_execution` (`memory_note`). Si `classify_ground` usó la heurística en vez de un filtro completo, dilo.

## Fuentes
- [F1] USGS (2025). Lidar Base Specification 2025 rev. A: densidad nominal y niveles de calidad. https://www.usgs.gov/ngp-standards-and-specifications/lidar-base-specification-tables — verificado: 2026-10-10 — tipo: estandar
- [F2] Liu, X. (2008). Airborne LiDAR for DEM generation: some critical issues. Progress in Physical Geography 32(1):31–49. https://doi.org/10.1177/0309133308089496 — verificado: 2026-10-10 — tipo: paper
- [F3] Khosravipour, A., Skidmore, A. K., Isenburg, M., Wang, T. y Hussin, Y. A. (2014). Generating pit-free canopy height models from airborne lidar. Photogrammetric Engineering & Remote Sensing 80(9):863–872. https://doi.org/10.14358/PERS.80.9.863 — verificado: 2026-10-10 — tipo: paper
- [F4] Roussel, J.-R. et al. (2020). lidR: An R package for analysis of Airborne Laser Scanning (ALS) data. Remote Sensing of Environment 251:112061. https://doi.org/10.1016/j.rse.2020.112061 — verificado: 2026-10-10 — tipo: paper
