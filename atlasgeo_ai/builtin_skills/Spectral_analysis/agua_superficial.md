---
name: teledeteccion-agua
description: >
  Usar para detectar, delimitar y monitorear agua superficial con imágenes ópticas: NDWI, MNDWI, AWEI, umbrales, limpieza
  y comparación entre fechas (lagunas, embalses, ríos, humedales, inundaciones). Activar cuando el usuario mencione: NDWI,
  MNDWI, cuerpos de agua, espejo de agua, lagunas, embalse, humedal, inundación, línea de costa, variación de nivel, sequía,
  glaciar, mapa de agua, máscara de agua.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, agua, hidrologia]
---

# Agua superficial con imágenes ópticas

## Cuándo usar
- Delimitar lagunas, embalses, ríos anchos, humedales o zonas inundadas con Sentinel-2 o Landsat.
- Comparar la extensión de agua entre fechas (sequía, variación estacional, retroceso).
- Con nubosidad persistente o inundaciones activas, usar radar: `sar-sentinel1-preproceso-inundaciones`.

## Antes de empezar
Necesitas: **imagen en reflectancia de superficie, sin nubes ni sombras** (`teledeteccion-optica-preproceso-indices`), bandas **Verde, NIR y SWIR1**, **fecha** y **área**, y **tipo de agua** (limpia, turbia, someras, urbana).
Si el usuario no indica qué índice usar, **empieza con MNDWI** (suprime mejor lo construido) y compara con NDWI/AWEI; no fijes el umbral sin mirar el histograma.

## Flujo recomendado
1. **Verificar escala y máscara** (nubes, sombras de nube; en relieve, sombras de terreno).
2. **Igualar resolución**: MNDWI usa SWIR1 de 20 m (Sentinel-2) y Verde de 10 m; remuestrear de forma coherente.
3. **Calcular el índice** (tabla) y revisar el histograma: debe ser bimodal entre agua y no agua.
4. **Umbralizar** con un método objetivo (Otsu) y validar contra la imagen en color verdadero; el umbral cero es un punto de partida, no una regla.
5. **Limpiar**: eliminar polígonos menores al área mínima definida y rellenar islas internas insignificantes.
6. **Excluir falsos positivos**: sombras de relieve y de nubes, asfalto oscuro, lava, cultivos inundados, hielo y nieve según el caso.
7. **Comparar con referencia**: ocurrencia histórica de agua (Global Surface Water) para contexto y verificación [F4].
8. **Validar** con puntos de campo o imágenes de alta resolución.

## Parámetros y criterios
| Índice | Fórmula | Fortaleza | Cautela | Fuente |
|---|---|---|---|---|
| NDWI (McFeeters) | (Verde − NIR) / (Verde + NIR) | Agua abierta | Confunde lo construido y la vegetación húmeda | [F1] |
| MNDWI (Xu) | (Verde − SWIR1) / (Verde + SWIR1) | Agua en zonas urbanas y con vegetación | Requiere SWIR (resolución menor) | [F2] |
| AWEI | Combinación lineal de bandas para suprimir sombra y áreas oscuras (versiones con y sin sombra) | Zonas con relieve/sombras | Los coeficientes dependen del sensor | [F3] |

**Umbral**: el valor 0 es un punto de partida habitual; en zonas áridas con suelo brillante o con agua turbia puede necesitar un ajuste (criterio práctico). Documenta el que uses y cómo lo elegiste.

## Reglas duras
- **No** apliques un umbral fijo sin examinar el histograma ni comprobarlo contra la imagen.
- **No** calcules el área de agua en grados; usa un CRS proyectado de área adecuada.
- **No** compares extensiones de agua de fechas distintas sin mismo sensor/umbral y sin enmascarar nubes.
- **No** presentes agua temporal como "permanente": indica la fecha y la época.

## Errores frecuentes
- Sombras de montaña y de nubes clasificadas como agua.
- Ríos estrechos perdidos por la resolución (menores que el píxel).
- Umbral que "come" agua turbia o somera.
- Agua con vegetación flotante o con hielo mal clasificada.
- Polígonos con miles de astillas por no filtrar el área mínima.

## Validación
- Superposición del contorno con la imagen en color verdadero y falso color.
- Muestra de puntos agua/no agua de referencia con exactitud reportada.
- Comparación con ocurrencia histórica de agua [F4].
- Área total dentro de lo esperable (comparar con datos oficiales cuando existan).

## Qué reportar al usuario
Índice y umbral con su justificación, fecha y sensor, área de agua (con unidad y CRS de cálculo), cambios entre fechas, falsos positivos tratados, exactitud y capas de salida.

## Herramientas
Índices `ndwi` y `mndwi` con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`), tras `apply_cloud_mask`; vectorización y limpieza con las herramientas de geoproceso (`gis-geoprocesamiento-vectorial`); la comparación entre fechas, como diferencia del mismo índice en la misma rejilla.

## Fuentes
- [F1] McFeeters, S. K. (1996). The use of the Normalized Difference Water Index (NDWI) in the delineation of open water features. Int. J. Remote Sensing 17:1425–1432. https://rjes.wdcb.ru/v20/2020ES000686/refsdir-686/McFe96.html — verificado: 2026-10-10 — tipo: paper
- [F2] Xu, H. (2006). Modification of normalised difference water index (NDWI) to enhance open water features in remotely sensed imagery. Int. J. Remote Sensing 27:3025–3033. https://www.ingentaconnect.com/content/tandf/tres/2006/00000027/00000014/art00014 — verificado: 2026-10-10 — tipo: paper
- [F3] Feyisa, G. L., Meilby, H., Fensholt, R. y Proud, S. R. (2014). Automated Water Extraction Index: A new technique for surface water mapping using Landsat imagery. Remote Sensing of Environment 140:23–35. https://doi.org/10.1016/j.rse.2013.08.029 — verificado: 2026-10-10 — tipo: paper
- [F4] Pekel, J.-F., Cottam, A., Gorelick, N. y Belward, A. S. (2016). High-resolution mapping of global surface water and its long-term changes. Nature 540:418–422. https://doi.org/10.1038/nature20584 — verificado: 2026-10-10 — tipo: paper
