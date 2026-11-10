---
name: teledeteccion-vegetacion
description: >
  Usar para evaluar vegetación y su estado con índices espectrales: NDVI, EVI, SAVI/MSAVI, NDRE, NDMI; elegir el índice según
  la densidad de vegetación y el suelo, interpretar valores y detectar estrés, y comparar fechas. Activar cuando el usuario
  mencione: NDVI, EVI, SAVI, salud de la vegetación, vigor, estrés, cobertura vegetal, cultivos, pastos, bosque, clorofila,
  humedad de la vegetación, sequía, fenología, índice de vegetación.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, vegetacion, agricultura]
---

# Vegetación: índices y salud vegetal

## Cuándo usar
- Medir vigor, cobertura o estrés de vegetación natural o cultivada con imágenes multiespectrales.
- Comparar fechas (estacionalidad, sequía, recuperación).
- Para cultivos con clasificación del tipo, usa `ml-espacial-clasificacion-exactitud`; para quemas, `teledeteccion-severidad-incendios`.

## Antes de empezar
Necesitas: **imagen en reflectancia de superficie** y enmascarada (ver `teledeteccion-optica-preproceso-indices`), **bandas Rojo, NIR** (y Azul, SWIR o borde rojo según el índice), **fecha y estación**, **tipo de vegetación**
(densa, rala, cultivo) y **objetivo** (cobertura, vigor, estrés hídrico, clorofila). Si el usuario pide "salud de la vegetación" sin más, **pregunta qué decisión toma** y propón NDVI + un segundo índice según la densidad.

## Flujo recomendado
1. **Verificar nivel y escala** del producto; enmascarar nubes y sombras.
2. **Elegir el índice** con la tabla: la densidad de vegetación y el brillo de suelo mandan.
3. **Calcular** con la fórmula y las bandas del sensor correcto (no mezclar numeración entre sensores).
4. **Agregar**: media o mediana por parcela/zona, **sin** incluir píxeles enmascarados.
5. **Comparar** solo fechas de la **misma estación** o contra una línea base climatológica del mismo periodo.
6. **Interpretar** con valores de referencia locales; los umbrales genéricos son solo orientativos.
7. **Validar** con campo, imagen de alta resolución o mediciones de biomasa/humedad.

## Parámetros y criterios
| Índice | Fórmula | Usar cuando | Fuente |
|---|---|---|---|
| NDVI | (NIR − Rojo) / (NIR + Rojo) | Vigor/cobertura general; se **satura** con vegetación muy densa | [F1] |
| EVI | 2.5 × (NIR − Rojo) / (NIR + 6 × Rojo − 7.5 × Azul + 1) | Vegetación densa, reduce saturación y efecto atmosférico | [F2] |
| SAVI | (NIR − Rojo) / (NIR + Rojo + L) × (1 + L), con L = 0.5 típico | Vegetación rala sobre suelo visible; L menor cuanto más densa es la vegetación | [F3] |
| MSAVI2 | Versión que estima L automáticamente | Cobertura variable sin definir L | [F4] |
| NDRE | (NIR − BordeRojo) / (NIR + BordeRojo) | Clorofila/estrés temprano en cultivos; requiere banda de borde rojo (Sentinel-2) | [F5] |
| NDMI | (NIR − SWIR1) / (NIR + SWIR1) | Contenido de agua de la vegetación | [F6] |

**Valores orientativos de NDVI** (varían con sensor, suelo y bioma; calibrar localmente): menor que 0.1 sin vegetación o agua; 0.2–0.4 vegetación escasa o pastos; 0.4–0.6 cultivos o arbustos; mayor que 0.6 vegetación densa (criterio práctico).

## Reglas duras
- **No** uses un umbral de NDVI "universal"; calibra con datos locales y de la misma estación.
- **No** compares NDVI de dos sensores sin armonizar; las bandas y respuestas difieren (`teledeteccion-correccion-atmosferica-topografica`).
- **No** interpretes un NDVI bajo como "estrés" sin descartar nubes, suelo, agua, estación y fenología.
- Si la vegetación es muy densa, **no confíes en NDVI** para diferenciar niveles de biomasa: usa EVI u otra variable [F2].

## Errores frecuentes
- NDVI saturado en bosque denso (poca variación) interpretado como "vigor uniforme".
- Efecto del suelo sobre cultivos jóvenes (SAVI/MSAVI lo reduce) [F3][F4].
- Aplicar la fórmula de EVI con valores sin escalar o con el offset omitido.
- Promedio de zona incluyendo píxeles de agua o nube.
- Comparar un periodo seco con uno húmedo sin contexto.

## Validación
- Histograma sin valores fuera de −1 a 1; sin picos en 0 por NoData mal tratado.
- Contraste con una imagen en color verdadero; casos conocidos (cultivo, bosque, suelo) con valores esperados.
- Relación con mediciones de campo (biomasa, clorofila, humedad) en una muestra.

## Qué reportar al usuario
Índice(s) elegidos y por qué, fecha y sensor, estadísticas por zona (media, mediana, rango), comparación temporal con su contexto estacional, limitaciones y mapa(s).

## Herramientas
Índices `ndvi`, `savi`, `evi`, `ndre` y `ndmi` con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`); `apply_cloud_mask` antes de calcular; las diferencias entre fechas, con la misma herramienta.

## Fuentes
- [F1] Rouse, J. W., Haas, R. H., Schell, J. A. y Deering, D. W. (1974). Monitoring vegetation systems in the Great Plains with ERTS. NASA, 3rd ERTS-1 Symposium, pp. 309–317. https://ntrs.nasa.gov/citations/19740022614 — verificado: 2026-10-10 — tipo: paper
- [F2] Huete, A. et al. (2002). Overview of the radiometric and biophysical performance of the MODIS vegetation indices. Remote Sensing of Environment 83:195–213. https://experts.arizona.edu/en/publications/overview-of-the-radiometric-and-biophysical-performance-of-the-mo/ — verificado: 2026-10-10 — tipo: paper
- [F3] Huete, A. R. (1988). A soil-adjusted vegetation index (SAVI). Remote Sensing of Environment 25(3):295–309. https://doi.org/10.1016/0034-4257(88)90106-X — verificado: 2026-10-10 — tipo: paper
- [F4] Qi, J., Chehbouni, A., Huete, A. R., Kerr, Y. H. y Sorooshian, S. (1994). A modified soil adjusted vegetation index. Remote Sensing of Environment 48(2):119–126. https://doi.org/10.1016/0034-4257(94)90134-1 — verificado: 2026-10-10 — tipo: paper
- [F5] ESA / Copernicus (vigente). Sentinel-2 MSI: bandas del borde rojo (B5, B6, B7) y aplicaciones en vegetación. https://sentiwiki.copernicus.eu/web/s2-mission — verificado: 2026-10-10 — tipo: doc-oficial
- [F6] Gao, B.-C. (1996). NDWI—A normalized difference water index for remote sensing of vegetation liquid water from space. Remote Sensing of Environment 58(3):257–266. https://doi.org/10.1016/S0034-4257(96)00067-3 — verificado: 2026-10-10 — tipo: paper
