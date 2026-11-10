---
name: teledeteccion-optica-preproceso-indices
description: >
  Usar para preparar imágenes ópticas (Sentinel-2, Landsat, HLS, MODIS) antes de calcular índices: elegir nivel de producto,
  convertir a reflectancia con la escala y el offset correctos de cada sensor y catálogo, enmascarar nubes y sombras con la capa
  de calidad (SCL, QA_PIXEL, Fmask), homogeneizar bandas y calcular índices espectrales sin sesgos. Activar cuando el usuario
  mencione: reflectancia, escala, offset, scale factor, DN, L1C, L2A, Collection 2, HLS, MODIS, temperatura superficial, máscara
  de nubes, SCL, QA_PIXEL, Fmask, NDVI, EVI, SAVI, NDWI, NDMI, NBR, NDRE, índice espectral, bandas Sentinel-2, bandas Landsat,
  series multifecha, valores fuera de rango.
version: 2.1
actualizado: 2026-11-09
revisar_antes: 2027-05-09
confianza: alta
areas: [teledeteccion, indices-espectrales]
---

# Teledetección óptica: preproceso e índices

## Cuándo usar
- **Antes de cualquier índice o clasificación**: un error de escala u offset desplaza todos los valores y arruina umbrales y series temporales.
- Al combinar fechas, sensores (Sentinel-2 + Landsat) o productos distintos (L1C y L2A).
- Al escribir la expresión de un índice en la calculadora ráster de cualquier software: la expresión debe incluir la conversión a reflectancia.
- Al interpretar qué mide un índice y qué no.
- Para correcciones atmosféricas o topográficas propias (cuando no existe producto L2) ver `teledeteccion-correccion-atmosferica-topografica`.

## Antes de empezar
Debes conocer, **leyéndolo de los metadatos o del nombre del archivo, no suponiéndolo**:
1. **Sensor y nivel**: Sentinel-2 L1C (reflectancia en el techo de la atmósfera) o **L2A** (superficie); Landsat Collection 2 Level-1 o **Level-2** (reflectancia de superficie); HLS L30/S30; producto MODIS.
2. **Línea base (baseline)** de procesamiento en Sentinel-2 (afecta al offset).
3. **Catálogo de origen**: el mismo producto puede llegar con o sin el offset ya aplicado según el catálogo (ver "Comprobar el offset").
4. **Escala, offset y valor sin dato** que declara el producto: en los catálogos STAC están en `raster:bands` del asset (en AtlasGeo, `asset_info` de `search_stac`).
5. **Fecha, área de interés y objetivo** (vegetación, agua, quemas, cambio).
6. **CRS y resolución** de las bandas.

Si el usuario solo dice "imagen Sentinel-2" y no sabe el nivel, **mira el nombre del producto** (`MSIL1C` o `MSIL2A`) o los metadatos; en Landsat busca `L2SP` (nivel 2) en el nombre [F1][F3]. Si no puedes determinarlo, pregunta o trabaja con L2A/L2SP, que es lo recomendado para índices.

## Flujo recomendado
1. **Elegir el nivel**: preferir productos de superficie (**L2A, Collection 2 Level-2, HLS**) para índices y comparaciones multitemporales. Un producto de nivel 1 se corrige primero (`teledeteccion-correccion-atmosferica-topografica`).
2. **Convertir a reflectancia** con la escala y el offset del producto (tabla); léelos del metadato y **comprueba el offset** con los píxeles oscuros antes de aplicarlo.
3. **Enmascarar** nubes, sombras, nieve y píxeles sin dato con la capa de calidad del producto (SCL en Sentinel-2, QA_PIXEL en Landsat, Fmask en HLS) o con un puntaje continuo de calidad (Cloud Score+) [F1][F4][F13][F14].
4. **Homogeneizar la rejilla**: mismo CRS, extensión y tamaño de píxel (bilineal para reflectancia, vecino más cercano para la capa de calidad); recorta al área de interés primero para ahorrar tiempo.
5. **Seleccionar bandas por sensor** con la tabla de equivalencias (los números de banda cambian entre Landsat 5/7 y 8/9, y entre Sentinel-2 y HLS).
6. **Calcular el índice** con su fórmula sobre la reflectancia; mantener flotantes y NoData.
7. **Validar** (estadística, visual, temporal y de campo) y **documentar** producto, catálogo, fecha, línea base, escala y offset aplicados, máscara y umbrales.

## Parámetros y criterios
**Conversión a reflectancia o a temperatura**

| Producto | Fórmula | Sin dato | Fuente |
|---|---|---|---|
| Sentinel-2 L2A (línea base ≥ 04.00, desde 25-01-2022) | reflectancia = (DN + RADIO_ADD_OFFSET) / 10000, con RADIO_ADD_OFFSET = −1000 | 0 | [F1][F2] |
| Sentinel-2 L2A (línea base < 04.00) | reflectancia = DN / 10000 (sin offset) | 0 | [F1] |
| Landsat Collection 2 nivel 2, reflectancia (SR_B*) | SR = DN × 0.0000275 − 0.2 (rango válido de DN 1–65455) | 0 | [F3][F12] |
| Landsat Collection 2 nivel 2, temperatura (ST_B10) | T (K) = DN × 0.00341802 + 149.0 | 0 | [F12] |
| HLS v2.0 L30 y S30, reflectancia | reflectancia = DN × 0.0001 (int16, sin offset) | −9999 | [F14] |
| HLS v2.0 L30, bandas térmicas B10 y B11 | temperatura (°C) = DN × 0.01 | −9999 | [F14] |
| MODIS MOD13Q1 v061, NDVI y EVI | índice = DN × 0.0001 (rango válido de DN −2000 a 10000) | −3000 | [F15] |
| MODIS MOD13Q1 v061, reflectancia roja y NIR | reflectancia = DN × 0.0001 (rango válido de DN 0 a 10000) | −1000 | [F15] |

**Comprobar el offset (Sentinel-2 desde la línea base 04.00)**
- La documentación del catálogo Earth Search indica que el offset se aplicó a algunos ítems al convertirlos a COG, y que se decide mirando el `offset` de `raster:bands` del asset [F16].
- En la práctica, los ítems de Earth Search con `earthsearch:boa_offset_applied: true` traen los DN **ya corregidos** aunque `raster:bands` siga declarando `offset = −0.1`. Si lo restas otra vez, el offset se aplica dos veces y los índices se inflan (criterio práctico, verificado con escenas de 2022, 2024 y 2026). En AtlasGeo, `asset_info` ya devuelve `offset = 0` en ese caso.
- En Planetary Computer, los DN de las líneas base ≥ 04.00 conservan el +1000: sí hay que aplicar el offset (criterio práctico, verificado con datos).
- **Prueba decisiva**: mira los DN de agua profunda o de sombras. Si están cerca de 0–200, el offset ya está aplicado; si están alrededor de 1000 o más, hay que restarlo (criterio práctico, basado en el offset de −1000 [F2]).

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

**QA_PIXEL de Landsat 8/9 Collection 2 (bits, del 0 = menos significativo)** [F13]

| Bit | Significado (1 = sí) | ¿Enmascarar? |
|---|---|---|
| 0 | Relleno (sin dato) [F13] | Sí (criterio práctico) |
| 1 | Nube dilatada [F13] | Sí (criterio práctico) |
| 2 | Cirro de alta confianza [F13] | Sí (criterio práctico) |
| 3 | Nube de alta confianza [F13] | Sí (criterio práctico) |
| 4 | Sombra de nube de alta confianza [F13] | Sí (criterio práctico) |
| 5 | Nieve de alta confianza [F13] | Según objetivo (criterio práctico) |
| 6 | Despejado (sin nube ni nube dilatada) [F13] | No: es el píxel válido |
| 7 | Agua [F13] | Según objetivo (criterio práctico) |
| 8–9, 10–11, 12–13, 14–15 | Confianza de nube, sombra, nieve/hielo y cirro (00 sin dato, 01 baja, 10 media o reservado, 11 alta) [F13] | Úsalos solo si necesitas una máscara más estricta |

**Fmask de HLS v2.0 (bits, del 0 = menos significativo)** [F14]

| Bit | Significado (1 = sí) | ¿Enmascarar? |
|---|---|---|
| 0 | Cirro: reservado, **sin uso en HLS v2.0**; el cirro se incluye en "nube" [F14] | No aplica |
| 1 | Nube [F14] | Sí (criterio práctico) |
| 2 | Adyacente a nube o sombra (dilatación de 5 píxeles) [F14] | Sí (criterio práctico) |
| 3 | Sombra de nube [F14] | Sí (criterio práctico) |
| 4 | Nieve o hielo [F14] | Según objetivo (criterio práctico) |
| 5 | Agua [F14] | Según objetivo (criterio práctico) |
| 6–7 | Nivel de aerosol: 00 climatología, 01 medio, 10 bajo, 11 alto [F14] | Opcional: descartar 11 si el aerosol alto afecta al objetivo (criterio práctico) |

En QA_PIXEL y Fmask un píxel puede tener **varios bits activos a la vez**: compruébalos con operaciones bit a bit, no comparando el valor entero con una lista [F13][F14].

**Máscara continua**: Cloud Score+ da un puntaje de 0 (ocluido) a 1 (claro); se recomienda un umbral de 0.60, con un rango útil de 0.50 a 0.65 (valores más altos quitan cirros finos, neblina y sombras de cirro) [F4].

**Bandas por sensor**

| Concepto | Sentinel-2 (MSI) | Landsat 8/9 (OLI) | Landsat 5/7 (TM/ETM+) |
|---|---|---|---|
| Azul | B2, 490 nm, 10 m [F5] | B2, 0.45–0.51 µm, 30 m [F6] | B1 [F6] |
| Verde | B3, 560 nm, 10 m [F5] | B3, 0.53–0.59 µm, 30 m [F6] | B2 [F6] |
| Rojo | B4, 665 nm, 10 m [F5] | B4, 0.64–0.67 µm, 30 m [F6] | B3 [F6] |
| Borde rojo (red-edge) | B5, B6, B7, 20 m [F5] | — | — |
| Infrarrojo cercano (NIR) | B8, 842 nm, 10 m; B8A, 865 nm, 20 m [F5] | B5, 0.85–0.88 µm, 30 m [F6] | B4 [F6] |
| SWIR 1 | B11, 1610 nm, 20 m [F5] | B6, 1.57–1.65 µm, 30 m [F6] | B5 [F6] |
| SWIR 2 | B12, 2190 nm, 20 m [F5] | B7, 2.11–2.29 µm, 30 m [F6] | B7 [F6] |

En HLS todas las bandas están a 30 m; el NIR es B05 en L30, y en S30 hay B08 (NIR ancho) y B8A (NIR estrecho) [F14].

**Índices más usados** (los casos de uso detallados están en `teledeteccion-vegetacion`, `teledeteccion-agua` y `teledeteccion-severidad-incendios`). Las bandas deben estar en reflectancia, de 0 a 1 (criterio práctico).

| Índice | Fórmula | Uso | Fuente |
|---|---|---|---|
| NDVI | (NIR − Rojo) / (NIR + Rojo) | Vigor/cobertura vegetal | [F7] |
| SAVI | (1 + L) × (NIR − Rojo) / (NIR + Rojo + L), con L = 0.5 | Vegetación con suelo expuesto | [F17] |
| EVI | 2.5 × (NIR − Rojo) / (NIR + 6 × Rojo − 7.5 × Azul + 1) | Vegetación densa, menos saturación y efecto de suelo | [F8] |
| NDMI | (NIR − SWIR1) / (NIR + SWIR1) | Humedad de la vegetación | [F18][F19] |
| NDRE | (NIR − Borde rojo) / (NIR + Borde rojo) | Clorofila; satura menos que el NDVI en vegetación densa | [F20] |
| NDWI (McFeeters) | (Verde − NIR) / (Verde + NIR) | Cuerpos de agua abiertos | [F9] |
| MNDWI (Xu) | (Verde − SWIR1) / (Verde + SWIR1) | Agua, suprime mejor lo construido | [F10] |
| NBR | (NIR − SWIR2) / (NIR + SWIR2) | Áreas quemadas | [F11] |

Los índices de diferencia normalizada (NDVI, NDMI, NDRE, NDWI, MNDWI, NBR) no cambian con la escala, pero sí con el offset. EVI y SAVI llevan constantes pensadas para reflectancia 0–1: con DN sin escalar el resultado es incorrecto **sin dar error** (criterio práctico).

## Reglas duras
- **Nunca** apliques la escala de un sensor a otro: Sentinel-2, Landsat, HLS y MODIS tienen factores distintos [F1][F3][F14][F15].
- **Nunca** apliques el offset de Sentinel-2 sin comprobar antes si el catálogo ya lo aplicó (ver "Comprobar el offset").
- **Nunca** compares fechas con líneas base distintas sin armonizar el offset [F2].
- **Nunca** calcules un índice sobre píxeles de nube, sombra o sin dato: enmascara primero.
- **Nunca** compares en una diferencia entre fechas una capa escalada (por ejemplo, NDVI de MODIS ×10000) con otra en 0–1: lleva ambas a la misma escala.
- **Nunca** reutilices un umbral de otra región o estación sin recalibrarlo con datos locales.
- Si no puedes confirmar el nivel, la escala o el offset del producto, **dilo** y no continúes con índices cuantitativos.

## Errores frecuentes
- **No restar el offset de la línea base 04.00**: la reflectancia queda 0.1 más alta y los índices se sesgan, sobre todo en zonas oscuras [F1][F2].
- **Restar el offset dos veces** con un catálogo que ya lo aplicó: el NDVI medio sube de forma irreal y aparecen muchos píxeles sin dato en zonas oscuras (criterio práctico, visto en datos reales).
- **Mezclar L1C y L2A** o líneas base distintas en una serie temporal sin armonizar.
- **Aplicar la fórmula de Landsat a Sentinel-2** (o al revés) [F1][F3].
- **Usar el bit 0 de Fmask como cirro** en HLS v2.0: está reservado y no se usa [F14].
- **Comparar el valor entero de QA_PIXEL o Fmask** con una lista de códigos: varios bits pueden estar activos a la vez [F13][F14].
- **Umbral único de NDVI para todo un país**: depende de la estación, el suelo y la cobertura.
- **NDWI de McFeeters en ciudad**: lo construido puede confundirse con agua; MNDWI lo suprime mejor [F10].
- **Máscara solo de nube sin sombras**: las sombras (clases 2 y 3 de SCL, bit 4 de QA_PIXEL, bit 3 de Fmask) bajan el NDVI y generan falsos cambios [F1][F13][F14].
- Usar el número de banda de Landsat 8 en datos de Landsat 5/7 (el NIR es B5 en OLI y B4 en TM/ETM+) [F6].
- Mezclar bandas de 10 m y 20 m sin llevarlas a la misma rejilla: el software puede rechazar la operación o desplazar los píxeles.

## Validación
1. **Estadística**: histograma de la reflectancia (rango plausible 0–1 en bandas ópticas) y de cada índice (normalizados entre −1 y 1). Una mediana de reflectancia en miles indica que falta la escala (criterio práctico).
2. **Visual**: color verdadero y falso color de la misma fecha, con la máscara superpuesta.
3. **Temporal**: la serie no debe tener saltos coincidentes con un cambio de línea base o de catálogo.
4. **Campo**: al menos un punto de verdad terreno o imagen de alta resolución por clase relevante.

## Qué reportar al usuario
Producto, catálogo y fecha, nivel y línea base, escala y offset aplicados (y cómo se comprobó el offset), máscara aplicada (y qué porcentaje de píxeles se descartó), índices calculados con su rango, limitaciones (nubosidad, estacionalidad) y rutas de salida.

## Herramientas
AtlasGeo obtiene y prepara las imágenes: `search_stac` (búsqueda; `asset_info` trae escala, offset y sin dato por banda), `download_assets` y `clip_raster` (descarga recortada a la misma rejilla), `download_scene` (escena completa con metadatos, para productos de nivel 1), `apply_cloud_mask` (SCL, QA_PIXEL o Fmask, detectado automáticamente) y `merge_rasters` (unir tiles vecinos). Los índices y las diferencias entre fechas se calculan con la calculadora ráster del software disponible (`raster-algebra-reclasificacion-zonales`, `gis-seleccion-de-software-y-motor`); usa `find_tool_for_task` para encontrar la herramienta y escribe la conversión a reflectancia dentro de la expresión. Para áreas grandes o series de tiempo, `teledeteccion-procesamiento-en-la-nube`.

## Fuentes
- [F1] ESA / Copernicus (vigente). SentiWiki — Sentinel-2 processing: producto L2A, SCL, cuantificación y offset de la línea base 04.00. https://sentiwiki.copernicus.eu/web/s2-processing — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] ESA STEP Forum (2021). Introducción del offset radiométrico adicional en productos PB04.00 (RADIO_ADD_OFFSET = −1000, fecha 25-01-2022). https://forum.step.esa.int/t/info-introduction-of-additional-radiometric-offset-in-pb04-00-products/35431 — verificado: 2026-10-10 — tipo: guia
- [F3] USGS (vigente). Landsat Collection 2 Surface Reflectance: SR = DN × 0.0000275 − 0.2. https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-reflectance — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Google Earth Engine (vigente). Cloud Score+ S2_HARMONIZED: puntaje de calidad continuo y umbrales recomendados. https://developers.google.com/earth-engine/datasets/catalog/GOOGLE_CLOUD_SCORE_PLUS_V1_S2_HARMONIZED — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] ESA (vigente). Sentinel-2 MSI: bandas espectrales, longitudes de onda centrales y resoluciones. https://docs.disasterscharter.org/missions/opt/sentinel-2/ — verificado: 2026-10-10 — tipo: guia
- [F6] USGS (vigente). Bandas de Landsat y sus longitudes de onda. https://www.usgs.gov/faqs/what-are-band-designations-landsat-satellites — verificado: 2026-10-10 — tipo: doc-oficial
- [F7] Rouse, J. W., Haas, R. H., Schell, J. A. y Deering, D. W. (1974). Monitoring vegetation systems in the Great Plains with ERTS. NASA, 3rd ERTS-1 Symposium, pp. 309–317. https://ntrs.nasa.gov/citations/19740022614 — verificado: 2026-10-10 — tipo: paper
- [F8] Huete, A., Didan, K., Miura, T., Rodriguez, E. P. et al. (2002). Overview of the radiometric and biophysical performance of the MODIS vegetation indices. Remote Sensing of Environment 83:195–213. https://doi.org/10.1016/S0034-4257(02)00096-2 — verificado: 2026-11-09 — tipo: paper
- [F9] McFeeters, S. K. (1996). The use of the Normalized Difference Water Index (NDWI) in the delineation of open water features. Int. J. Remote Sensing 17:1425–1432. https://doi.org/10.1080/01431169608948714 — verificado: 2026-11-09 — tipo: paper
- [F10] Xu, H. (2006). Modification of normalised difference water index (NDWI) to enhance open water features in remotely sensed imagery. Int. J. Remote Sensing 27:3025–3033. https://doi.org/10.1080/01431160600589179 — verificado: 2026-11-09 — tipo: paper
- [F11] Key, C. H. y Benson, N. C. (2006). Landscape Assessment (LA). En: FIREMON: Fire Effects Monitoring and Inventory System. USDA Forest Service, RMRS. https://www.nrfirescience.org/resource/18930 — verificado: 2026-10-10 — tipo: libro
- [F12] USGS (vigente). Landsat Collection 2 Level-2 Science Products: escala, offset, valor de relleno y rango válido de la reflectancia (SR) y la temperatura de superficie (ST). https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products — verificado: 2026-11-09 — tipo: doc-oficial
- [F13] USGS (vigente). Landsat Collection 2 Quality Assessment Bands: definición de los bits de QA_PIXEL para Landsat 8/9. https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands — verificado: 2026-11-09 — tipo: doc-oficial
- [F14] Ju, J., Neigh, C., Sridhar, M., Claverie, M., Skakun, S. et al. (2026). Harmonized Landsat and Sentinel-2 (HLS) Product User Guide, versión 2.0 (abril de 2026): tablas de bandas (escala 0.0001, sin dato −9999) y tabla 9 (bits de Fmask). NASA GSFC / LP DAAC. https://lpdaac.usgs.gov/documents/1698/HLS_User_Guide_V2.pdf — verificado: 2026-11-09 — tipo: doc-oficial
- [F15] NASA Earthdata / LP DAAC (2026). MODIS/Terra Vegetation Indices 16-Day L3 Global 250m SIN Grid V061 (MOD13Q1): tipo de dato, valor de relleno, rango válido y escala de cada capa. https://www.earthdata.nasa.gov/data/catalog/lpcloud-mod13q1-061 (DOI 10.5067/MODIS/MOD13Q1.061) — verificado: 2026-11-09 — tipo: doc-oficial
- [F16] Element 84 (vigente). Earth Search — colección sentinel-2-l2a, sección "Gain/Offset in Items after Jan 25, 2022". https://github.com/Element84/earth-search/blob/main/docs/collections/sentinel-2-l2a.md — verificado: 2026-11-09 — tipo: doc-oficial
- [F17] Huete, A. R. (1988). A soil-adjusted vegetation index (SAVI). Remote Sensing of Environment 25:295–309. https://doi.org/10.1016/0034-4257(88)90106-X — verificado: 2026-11-09 — tipo: paper
- [F18] Gao, B.-C. (1996). NDWI — A normalized difference water index for remote sensing of vegetation liquid water from space. Remote Sensing of Environment 58:257–266. https://doi.org/10.1016/S0034-4257(96)00067-3 — verificado: 2026-11-09 — tipo: paper
- [F19] Wilson, E. H. y Sader, S. A. (2002). Detection of forest harvest type using multiple dates of Landsat TM imagery. Remote Sensing of Environment 80:385–396. https://doi.org/10.1016/S0034-4257(01)00318-2 — verificado: 2026-11-09 — tipo: paper
- [F20] Gitelson, A. y Merzlyak, M. N. (1994). Spectral reflectance changes associated with autumn senescence of Aesculus hippocastanum L. and Acer platanoides L. leaves. Journal of Plant Physiology 143:286–292. https://doi.org/10.1016/S0176-1617(11)81633-0 — verificado: 2026-11-09 — tipo: paper
