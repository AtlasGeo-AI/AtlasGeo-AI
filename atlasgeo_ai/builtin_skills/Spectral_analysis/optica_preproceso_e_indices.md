---
name: teledeteccion-optica-preproceso-indices
description: >
  Usar para preparar imágenes ópticas Sentinel-2 y Landsat antes de calcular índices: elegir nivel de producto, convertir a
  reflectancia con la escala y el offset correctos, enmascarar nubes y sombras, homogeneizar bandas y calcular índices
  espectrales sin sesgos. Activar cuando el usuario mencione: reflectancia, escala, offset, L1C, L2A, Collection 2, máscara de
  nubes, SCL, QA_PIXEL, NDVI, índice espectral, bandas Sentinel-2, bandas Landsat, series multifecha, valores fuera de rango.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [teledeteccion, indices-espectrales]
---

# Teledetección óptica: preproceso e índices

## Cuándo usar
- **Antes de cualquier índice o clasificación**: un error de escala u offset desplaza todos los valores y arruina umbrales y series temporales.
- Al combinar fechas, sensores (Sentinel-2 + Landsat) o productos distintos (L1C y L2A).
- Al interpretar qué mide un índice y qué no.
- Para correcciones atmosféricas o topográficas propias (cuando no existe producto L2) ver `teledeteccion-correccion-atmosferica-topografica`.

## Antes de empezar
Debes conocer, **leyéndolo de los metadatos o del nombre del archivo, no suponiéndolo**:
1. **Sensor y nivel**: Sentinel-2 L1C (reflectancia en el techo de la atmósfera) o **L2A** (superficie); Landsat Collection 2 Level-1 o **Level-2** (reflectancia de superficie).
2. **Línea base (baseline)** de procesamiento en Sentinel-2 (afecta al offset).
3. **Fecha, área de interés y objetivo** (vegetación, agua, quemas, cambio).
4. **CRS y resolución** de las bandas.

Si el usuario solo dice "imagen Sentinel-2" y no sabe el nivel, **mira el nombre del producto** (`MSIL1C` o `MSIL2A`) o los metadatos; en Landsat busca `L2SP` (nivel 2) en el nombre [F1][F3]. Si no puedes determinarlo, pregunta o trabaja con L2A/L2SP, que es lo recomendado para índices.

## Flujo recomendado
1. **Elegir el nivel**: preferir **L2A / Collection 2 Level-2** (reflectancia de superficie) para índices y comparaciones multitemporales.
2. **Convertir a reflectancia** con la escala y el offset del producto (tabla); léelos del metadato, no los infieras solo por la fecha.
3. **Enmascarar** nubes, sombras, nieve y píxeles sin dato con la capa de clasificación del producto (SCL en Sentinel-2, QA_PIXEL en Landsat) o con un puntaje continuo de calidad (Cloud Score+) [F1][F4].
4. **Homogeneizar la rejilla**: mismo CRS, extensión y tamaño de píxel (bilineal para reflectancia); recorte al área de interés primero para ahorrar tiempo.
5. **Seleccionar bandas por sensor** con la tabla de equivalencias (los números de banda cambian entre Landsat 5/7 y 8/9).
6. **Calcular el índice** con su fórmula; mantener flotantes y NoData.
7. **Validar** (estadística, visual, temporal y de campo) y **documentar** producto, fecha, línea base, máscara y umbrales.

## Parámetros y criterios
**Conversión a reflectancia**

| Producto | Fórmula | Fuente |
|---|---|---|
| Sentinel-2 L2A (línea base ≥ 04.00, desde 25-01-2022) | reflectancia = (DN + RADIO_ADD_OFFSET) / 10000, con RADIO_ADD_OFFSET = −1000 | [F1][F2] |
| Sentinel-2 L2A (línea base < 04.00) | reflectancia = DN / 10000 (sin offset) | [F1] |
| Landsat Collección 2 nivel 2 (reflectancia) | SR = DN × 0.0000275 − 0.2 | [F3] |

**Capa de clasificación de escena (SCL) de Sentinel-2 L2A** [F1]

| Valor | Clase | ¿Enmascarar? |
|---|---|---|
| 0 | Sin dato [F1] | Sí (criterio práctico) |
| 1 | Saturado o defectuoso [F1] | Sí (criterio práctico) |
| 2 | Sombras proyectadas [F1] | Sí (criterio práctico) |
| 3 | Sombras de nube [F1] | Sí (criterio práctico) |
| 4 | Vegetación [F1] | No (criterio práctico) |
| 5 | No vegetado [F1] | No (criterio práctico) |
| 6 | Agua [F1] | Depende del objetivo (criterio práctico) |
| 7 | Sin clasificar [F1] | Revisar, normalmente sí (criterio práctico) |
| 8 | Nube de probabilidad media [F1] | Sí (criterio práctico) |
| 9 | Nube de probabilidad alta [F1] | Sí (criterio práctico) |
| 10 | Cirro fino [F1] | Sí (criterio práctico) |
| 11 | Nieve o hielo [F1] | Según objetivo (criterio práctico) |

**Máscara continua**: Cloud Score+ da un puntaje de 0 (ocluido) a 1 (claro); se recomienda un umbral de 0.60, con un rango útil de 0.50 a 0.65 (valores más altos quitan cirros finos, neblina y sombras de cirro) [F4].

**Bandas por sensor**

| Concepto | Sentinel-2 (MSI) | Landsat 8/9 (OLI) | Landsat 5/7 (TM/ETM+) |
|---|---|---|---|
| Azul | B2, 490 nm, 10 m [F5] | B2, 0.45–0.51 µm, 30 m [F6] | B1 [F6] |
| Verde | B3, 560 nm, 10 m [F5] | B3, 0.53–0.59 µm, 30 m [F6] | B2 [F6] |
| Rojo | B4, 665 nm, 10 m [F5] | B4, 0.64–0.67 µm, 30 m [F6] | B3 [F6] |
| Infrarrojo cercano (NIR) | B8, 842 nm, 10 m; B8A, 865 nm, 20 m [F5] | B5, 0.85–0.88 µm, 30 m [F6] | B4 [F6] |
| SWIR 1 | B11, 1610 nm, 20 m [F5] | B6, 1.57–1.65 µm, 30 m [F6] | B5 [F6] |
| SWIR 2 | B12, 2190 nm, 20 m [F5] | B7, 2.11–2.29 µm, 30 m [F6] | B7 [F6] |

**Índices más usados** (los casos de uso detallados están en `teledeteccion-vegetacion`, `teledeteccion-agua` y `teledeteccion-severidad-incendios`)

| Índice | Fórmula | Uso | Fuente |
|---|---|---|---|
| NDVI | (NIR − Rojo) / (NIR + Rojo) | Vigor/cobertura vegetal | [F7] |
| EVI | 2.5 × (NIR − Rojo) / (NIR + 6 × Rojo − 7.5 × Azul + 1) | Vegetación densa, menos saturación y efecto de suelo | [F8] |
| NDWI (McFeeters) | (Verde − NIR) / (Verde + NIR) | Cuerpos de agua abiertos | [F9] |
| MNDWI (Xu) | (Verde − SWIR1) / (Verde + SWIR1) | Agua, suprime mejor lo construido | [F10] |
| NBR | (NIR − SWIR2) / (NIR + SWIR2) | Áreas quemadas | [F11] |

## Reglas duras
- **Nunca** apliques la escala de un sensor a otro: Sentinel-2 y Landsat tienen factores distintos [F1][F3].
- **Nunca** compares fechas con líneas base distintas sin armonizar el offset [F2].
- **Nunca** calcules un índice sobre píxeles de nube o sombra: enmascara primero.
- **Nunca** reutilices un umbral de otra región o estación sin recalibrarlo con datos locales.
- Si no puedes confirmar el nivel del producto, **dilo** y no continúes con índices cuantitativos.

## Errores frecuentes
- **No restar el offset de la línea base 04.00**: la reflectancia queda 0.1 más alta y los índices se sesgan, sobre todo en zonas oscuras [F1][F2].
- **Mezclar L1C y L2A** o líneas base distintas en una serie temporal sin armonizar.
- **Aplicar la fórmula de Landsat a Sentinel-2** (o al revés) [F1][F3].
- **Umbral único de NDVI para todo un país**: depende de la estación, el suelo y la cobertura.
- **NDWI de McFeeters en ciudad**: lo construido puede confundirse con agua; MNDWI lo suprime mejor [F10].
- **Máscara solo de nube sin sombras**: las sombras (clases 2 y 3) bajan el NDVI y generan falsos cambios [F1].
- Usar el número de banda de Landsat 8 en datos de Landsat 5/7 (el NIR es B5 en OLI y B4 en TM/ETM+) [F6].

## Validación
1. **Estadística**: histograma de la reflectancia (rango plausible 0–1 en bandas ópticas) y de cada índice (normalizados entre −1 y 1).
2. **Visual**: color verdadero y falso color de la misma fecha, con la máscara superpuesta.
3. **Temporal**: la serie no debe tener saltos coincidentes con un cambio de línea base.
4. **Campo**: al menos un punto de verdad terreno o imagen de alta resolución por clase relevante.

## Qué reportar al usuario
Producto y fecha, nivel y línea base, fórmula de conversión usada, máscara aplicada (y qué porcentaje de píxeles se descartó), índices calculados con su rango, limitaciones (nubosidad, estacionalidad) y rutas de salida.

## Herramientas
AtlasGeo incluye herramientas de teledetección: `search_stac` (búsqueda), `download_assets` y `clip_raster` (descarga recortada), `apply_cloud_mask`, `compute_spectral_index` (índices ndvi, savi, evi, ndwi, mndwi, ndmi, nbr, ndre, con `scale` y `offset`: para Sentinel-2 L2A posterior a 2022 usa `scale=0.0001, offset=-0.1`) y
`change_detection`. Para tareas de análisis de imagen más avanzadas, busca la tarea nativa del motor disponible con `find_tool_for_task`.

## Fuentes
- [F1] ESA / Copernicus (vigente). SentiWiki — Sentinel-2 processing: producto L2A, SCL, cuantificación y offset de la línea base 04.00. https://sentiwiki.copernicus.eu/web/s2-processing — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] ESA STEP Forum (2021). Introducción del offset radiométrico adicional en productos PB04.00 (RADIO_ADD_OFFSET = −1000, fecha 25-01-2022). https://forum.step.esa.int/t/info-introduction-of-additional-radiometric-offset-in-pb04-00-products/35431 — verificado: 2026-10-10 — tipo: guia
- [F3] USGS (vigente). Landsat Collection 2 Surface Reflectance: SR = DN × 0.0000275 − 0.2. https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-reflectance — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Google Earth Engine (vigente). Cloud Score+ S2_HARMONIZED: puntaje de calidad continuo y umbrales recomendados. https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] ESA (vigente). Sentinel-2 MSI: bandas espectrales, longitudes de onda centrales y resoluciones. https://docs.disasterscharter.org/missions/opt/sentinel-2/ — verificado: 2026-10-10 — tipo: guia
- [F6] USGS (vigente). Bandas de Landsat y sus longitudes de onda. https://www.usgs.gov/faqs/what-are-band-designations-landsat-satellites — verificado: 2026-10-10 — tipo: doc-oficial
- [F7] Rouse, J. W., Haas, R. H., Schell, J. A. y Deering, D. W. (1974). Monitoring vegetation systems in the Great Plains with ERTS. NASA, 3rd ERTS-1 Symposium, pp. 309–317. https://ntrs.nasa.gov/citations/19740022614 — verificado: 2026-10-10 — tipo: paper
- [F8] Huete, A. et al. (2002). Overview of the radiometric and biophysical performance of the MODIS vegetation indices. Remote Sensing of Environment 83:195–213. https://experts.arizona.edu/en/publications/overview-of-the-radiometric-and-biophysical-performance-of-the-mo/ — verificado: 2026-10-10 — tipo: paper
- [F9] McFeeters, S. K. (1996). The use of the Normalized Difference Water Index (NDWI) in the delineation of open water features. Int. J. Remote Sensing 17:1425–1432. https://rjes.wdcb.ru/v20/2020ES000686/refsdir-686/McFe96.html — verificado: 2026-10-10 — tipo: paper
- [F10] Xu, H. (2006). Modification of normalised difference water index (NDWI) to enhance open water features in remotely sensed imagery. Int. J. Remote Sensing 27:3025–3033. https://www.ingentaconnect.com/content/tandf/tres/2006/00000027/00000014/art00014 — verificado: 2026-10-10 — tipo: paper
- [F11] Key, C. H. y Benson, N. C. (2006). Landscape Assessment (LA). En: FIREMON: Fire Effects Monitoring and Inventory System. USDA Forest Service, RMRS. https://www.nrfirescience.org/resource/18930 — verificado: 2026-10-10 — tipo: libro
