---
name: teledeteccion-severidad-incendios
description: >
  Usar para mapear áreas quemadas y su severidad con imágenes ópticas antes/después: NBR, dNBR, RdNBR y RBR, clases de
  severidad y calibración con trabajo de campo (CBI). Activar cuando el usuario mencione: incendio, quema, área quemada,
  cicatriz, NBR, dNBR, RdNBR, severidad de incendio, perímetro de incendio, pérdida de vegetación por fuego, recuperación
  posincendio.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, incendios, vegetacion]
---

# Severidad de incendios (NBR, dNBR, RdNBR)

## Cuándo usar
- Delimitar el perímetro quemado y clasificar la severidad con dos imágenes (previa y posterior al incendio).
- Cuantificar área por clase de severidad y seguir la recuperación.
- Para detección de focos de calor activos, usa productos de alertas térmicas; esta skill es para el daño ya ocurrido.

## Antes de empezar
Necesitas: **imagen previa** (pre-incendio) y **posterior** (post-incendio) del **mismo sensor y de la misma estación**, ambas **en reflectancia de superficie y sin nubes, humo ni sombras** (`teledeteccion-optica-preproceso-indices`),
**fecha del incendio** (aproximada), **área** y, si existe, **mediciones de campo** para calibrar. Pregunta por las fechas del evento; **no elijas las imágenes sin ese dato**. Si no hay datos de campo, declara que los umbrales son genéricos.

## Flujo recomendado
1. **Elegir el par de imágenes**: pre lo más cercana posible antes del fuego y post lo más cercana después (evaluación inicial) o un año después en la misma estación (evaluación extendida) [F1].
2. **Convertir a reflectancia** y enmascarar nubes, humo y sombras en **ambas** imágenes.
3. **Calcular NBR** = (NIR − SWIR2) / (NIR + SWIR2) en cada fecha; en Sentinel-2 usa NIR (B8A o B8) y B12; en Landsat 8/9, B5 y B7 [F1].
4. **Calcular dNBR** = NBR_pre − NBR_post (positivo = quemado); si hay un área no quemada de referencia, restar su media para corregir efectos fenológicos (**offset**) [F1].
5. **Elegir el índice**: dNBR (absoluto), **RdNBR** (relativo; mejor cuando la cobertura previa es heterogénea) o **RBR** (relativo robusto) [F2][F3].
6. **Clasificar** con los umbrales de referencia (tabla) y ajustarlos con datos de campo si existen.
7. **Vectorizar** y calcular áreas por clase en un CRS proyectado; limpiar objetos pequeños.
8. **Validar** con campo, imágenes de alta resolución o perímetros oficiales.

## Parámetros y criterios
**Clases de severidad por dNBR** (valores del dNBR × 1000, Key y Benson 2006) [F1]

| dNBR × 1000 | Clase |
|---|---|
| menor que −250 | Rebrote alto [F1] |
| −250 a −101 | Rebrote bajo [F1] |
| −100 a 99 | No quemado [F1] |
| 100 a 269 | Severidad baja [F1] |
| 270 a 439 | Severidad moderada-baja [F1] |
| 440 a 659 | Severidad moderada-alta [F1] |
| 660 o más | Severidad alta [F1] |

Los umbrales son referencias generales: **cámbialos por región y tipo de cobertura con datos de campo** (criterio práctico); en ecosistemas mediterráneos, NBR y NDVI se han comparado con severidad de campo [F4].

**Variantes relativas**: RdNBR = dNBR / √|NBR_pre| (con ajuste por escala) [F2]; RBR = dNBR / (NBR_pre + 1.001) [F3].

## Reglas duras
- **No** uses imágenes de estaciones distintas ni con humo/nube: producen severidad falsa.
- **No** apliques los umbrales de otra región sin comprobar con campo; di que son genéricos.
- **No** restes en orden inverso: NBR previo menos posterior.
- **No** calcules áreas en grados.
- Si el sensor tiene bandas distintas, **verifica la numeración de bandas** del sensor concreto.

## Errores frecuentes
- Parches de "alta severidad" que son nube, sombra o agua en la imagen posterior.
- Cicatriz mezclada con cambio fenológico (cosecha, senescencia) por fechas no comparables.
- Sentinel-2 L2A con offset omitido, sesgando el NBR.
- Imágenes pre y post con distinta resolución (mezclar Landsat 30 m y Sentinel-2 20 m) sin remuestrear.
- Perímetros recortados por límites de escena.

## Validación
- Contraste visual con composición en falso color (SWIR2-NIR-Rojo): lo quemado se ve oscuro/rojizo.
- Puntos de campo o parcelas CBI: relación con el dNBR/RdNBR [F1].
- Perímetro comparado con el oficial o con imagen de alta resolución.
- Áreas totales y por clase revisadas por coherencia.

## Qué reportar al usuario
Imágenes y fechas usadas, índice y umbrales, área quemada y por clase (con unidad), limitaciones (fechas, nubes, calibración), mapa y archivos.

## Herramientas
NBR y dNBR con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`), tras `apply_cloud_mask` en ambas fechas; reclasificación y áreas con la misma skill.

## Fuentes
- [F1] Key, C. H. y Benson, N. C. (2006). Landscape Assessment (LA). En: FIREMON: Fire Effects Monitoring and Inventory System. USDA Forest Service, RMRS. https://www.nrfirescience.org/resource/18930 — verificado: 2026-10-10 — tipo: libro
- [F2] Miller, J. D. y Thode, A. E. (2007). Quantifying burn severity in a heterogeneous landscape with a relative version of the delta Normalized Burn Ratio (dNBR). Remote Sensing of Environment 109(1):66–80. https://doi.org/10.1016/j.rse.2006.12.006 — verificado: 2026-10-10 — tipo: paper
- [F3] Parks, S. A., Dillon, G. K. y Miller, C. (2014). A new metric for quantifying burn severity: the Relativized Burn Ratio. Remote Sensing 6(3):1827–1844. https://doi.org/10.3390/rs6031827 — verificado: 2026-10-10 — tipo: paper
- [F4] Escuin, S., Navarro, R. y Fernández, P. (2008). Fire severity assessment by using NBR and NDVI derived from Landsat TM/ETM images. International Journal of Remote Sensing 29(4):1053–1073. https://doi.org/10.1080/01431160701281072 — verificado: 2026-10-10 — tipo: paper
