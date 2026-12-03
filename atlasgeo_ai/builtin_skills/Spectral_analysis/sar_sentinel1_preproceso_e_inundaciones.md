---
name: sar-sentinel1-preproceso-inundaciones
description: >
  Usar para trabajar con radar Sentinel-1 (SAR GRD): cadena de preprocesamiento (órbita, ruido, calibración, speckle, corrección
  de terreno), conversión a dB y mapeo de inundaciones por umbral de retrodispersión. Activar cuando el usuario mencione: SAR,
  radar, Sentinel-1, GRD, retrodispersión, sigma0, VV, VH, speckle, inundación, agua con nubes, detección de agua con radar.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, radar, inundaciones]
---

# SAR Sentinel-1: preproceso y mapeo de inundaciones

## Cuándo usar
- Zonas con nubosidad persistente: el radar atraviesa nubes y funciona de día y de noche.
- Detección rápida de agua superficial o inundaciones comparando imágenes **antes y después**.
- Cuando una imagen SAR "se ve rara": casi siempre falta algún paso del preproceso.
- Para agua con imágenes ópticas sin nubes, usa `teledeteccion-agua`.

## Antes de empezar
Necesitas: **escena(s) GRD de Sentinel-1** (modo IW habitual) **antes y después** del evento, **misma órbita relativa y dirección** (ascendente o descendente), **polarización** (VV, VH o ambas), **área**,
**MDT** para la corrección de terreno y **fechas del evento**. Si el usuario no tiene la imagen "antes", **propón una de la misma órbita** de una época seca equivalente. Si no sabe qué polarización usar,
usa **VV** para agua abierta (es la más usada) y explica por qué [F2].

## Flujo recomendado
1. **Elegir producto**: GRD de Sentinel-1 en modo IW, polarización VV (y VH si se necesita) y misma órbita relativa antes/después [F3].
2. **Aplicar órbita precisa** (actualiza los metadatos de posición del satélite) [F1].
3. **Eliminar ruido de borde y ruido térmico** [F1].
4. **Calibrar radiométricamente** a retrodispersión (sigma0) con los parámetros del metadato [F1].
5. **Filtrar speckle** (grano propio de la iluminación coherente) [F1][F2].
6. **Corregir el terreno** (ortorrectificación con modelo de elevación) para que la imagen quede en coordenadas de mapa [F1][F2].
7. **Convertir a dB** (10·log10 de la intensidad) para trabajar con una escala manejable [F1].
8. **Umbralizar** el agua (valores bajos de retrodispersión) en la imagen "después", comparar con la de "antes" y **enmascarar** agua permanente, sombra de radar y zonas de pendiente fuerte.
9. **Validar** con imagen óptica coetánea o con campo.

## Parámetros y criterios
**Producto Sentinel-1** [F3]

| Característica | Valor |
|---|---|
| Modo principal sobre tierra | IW (Interferometric Wide Swath), franja de 250 km [F3] |
| Resolución del GRD en IW | Espaciado de píxel de 10 m [F3] |
| Polarizaciones habituales | VV+VH (doble) o VV (simple) [F3] |
| Repetición | 12 días con un satélite; 6 días con dos [F3] |
| Nubes | La banda C no se ve impedida por la nubosidad y funciona de día y de noche [F3][F4] |

**Cadena de preproceso (orden)** [F1]

| Paso | Qué hace |
|---|---|
| Órbita precisa | Actualiza la órbita con el archivo restituido o preciso [F1] |
| Ruido de borde | Quita ruido de baja intensidad y datos inválidos en los bordes de la escena [F1] |
| Ruido térmico | Quita ruido aditivo en las sub-franjas y reduce discontinuidades entre ellas [F1] |
| Calibración radiométrica | Calcula la retrodispersión con los parámetros del metadato [F1] |
| Filtro de speckle | Corrige el speckle de la iluminación coherente [F1] |
| Corrección de terreno | Ortorrectifica con algoritmo Range-Doppler [F1] |

**Ejemplo documentado de mapeo de agua** (práctica recomendada de UN-SPIDER) [F2]

| Elemento | Valor del ejemplo |
|---|---|
| Polarización | VV [F2] |
| Filtro de speckle | Lee con ventana de 7 × 7 [F2] |
| Corrección de terreno | Range-Doppler Terrain Correction [F2] |
| Umbral de agua | σ⁰_VV < 2.22E-2 en lineal [F2] |

El umbral de ese ejemplo es específico de su escena y sensor: debe recalibrarse con un histograma bimodal de la zona y verificarse con imagen óptica o campo antes de reutilizarlo (criterio práctico).

## Reglas duras
- **No** copies un umbral de otra escena: calíbralo con el histograma local [F2].
- **No** saltes la corrección de terreno: la imagen queda deformada en relieve y no coincide con la cartografía [F1][F2].
- **No** interpretes toda zona oscura como agua: asfalto liso, arena seca y sombras de radar dan retrodispersión baja (criterio práctico).
- **No** compares órbitas distintas (ascendente/descendente) como si fueran equivalentes.
- **Registra** polarización, órbita, filtros, unidades (lineal o dB) y umbral.

## Errores frecuentes
- Umbral lineal aplicado sobre una imagen en dB (o al revés).
- No enmascarar el agua permanente: se reporta como inundación.
- Viento sobre agua abierta que la hace brillante y la pierde.
- Inundación bajo vegetación densa o urbana (retrodispersión doble rebote): subdetección.
- Falta de la imagen "antes" de la misma órbita.

## Validación
1. Imagen óptica coetánea (si hay) o puntos de campo para confirmar el agua mapeada.
2. Histograma del área: separación clara entre agua y no agua; si no, el umbral no es fiable.
3. Revisión visual en zonas de relieve y urbanas, donde hay más falsos positivos.
4. Registrar parámetros en el job.

## Qué reportar al usuario
Escenas (fecha, órbita, polarización), preproceso aplicado, umbral y método, área inundada (con unidad y CRS de cálculo), zonas poco fiables (urbano, relieve, vegetación) y limitaciones.

## Herramientas
AtlasGeo: `search_stac` y `download_assets` para obtener las escenas (para el producto original con sus metadatos, `download_scene`); `clip_raster` para el recorte; los cambios entre fechas, como diferencia o razón con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`). El preproceso SAR lo ejecuta una herramienta nativa especializada (`find_tool_for_task`); reporta los parámetros usados; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Esri (vigente). Analysis ready Sentinel-1 GRD data generation: cadena de preproceso (órbita, ruido de borde, ruido térmico, calibración, speckle, corrección de terreno). https://pro.arcgis.com/en/pro-app/3.3/help/analysis/image-analyst/analysis-ready-sentinel-1-grd-data-generation.htm — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] UN-SPIDER (vigente). Recommended Practice: Flood mapping and damage assessment using Sentinel-1 SAR data — paso a paso (VV, filtro Lee 7×7, umbral). https://un-spider.org/advisory-support/recommended-practices/recommended-practice-flood-mapping/step-by-step — verificado: 2026-10-10 — tipo: guia
- [F3] ESA (vigente). Sentinel-1 SAR User Guide — productos GRD, modos y polarizaciones. https://sentiwiki.copernicus.eu/web/s1-mission — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Torres, R. et al. (2012). GMES Sentinel-1 mission. Remote Sensing of Environment 120:9–24. https://doi.org/10.1016/j.rse.2011.05.028 — verificado: 2026-10-10 — tipo: paper
