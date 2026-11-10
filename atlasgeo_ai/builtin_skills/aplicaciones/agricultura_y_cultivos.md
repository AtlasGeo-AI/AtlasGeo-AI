---
name: aplicaciones-agricultura-cultivos
description: >
  Usar para aplicaciones agrícolas con teledetección: mapeo de tipos de cultivo y parcelas, fenología y calendario, vigor y
  estrés (agua, nutrientes), seguimiento de campañas y estimación de superficie sembrada. Activar cuando el usuario mencione:
  cultivos, parcelas, agricultura, mapa de cultivos, rendimiento, campaña, siembra, cosecha, riego, estrés hídrico,
  agricultura de precisión, fenología, superficie sembrada.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [aplicaciones, agricultura, teledeteccion]
---

# Agricultura y cultivos con teledetección

## Cuándo usar
- Mapear qué cultivo hay en cada parcela o en una región, y cuánta superficie ocupa.
- Seguir el estado del cultivo durante la campaña (vigor, estrés, humedad).
- Esta skill **orquesta** otras: series temporales, clasificación, índices y evaluación.

## Antes de empezar
Pregunta: **cultivos de interés y calendario agrícola local** (siembra, cosecha, ciclos por año), **tamaño de parcela** típico (determina si 10 m o 30 m sirven), **datos de campo** disponibles (parcelas con cultivo conocido y fecha),
**periodo** y **área**. Sin calendario ni datos de campo, **no prometas** un mapa de tipos de cultivo fiable: propón primero recoger muestras. Si el usuario solo quiere "ver cómo está el cultivo", basta un índice por parcela y fecha
(`teledeteccion-vegetacion`).

## Flujo recomendado
1. **Definir el objetivo**: tipo de cultivo, superficie, vigor, estrés o rendimiento relativo.
2. **Delimitar parcelas**: con límites existentes (catastro, declaraciones) o por segmentación de imágenes (`ml-espacial-segmentacion-obia`).
3. **Reunir una serie temporal** de la campaña con imágenes ópticas y, si hay nubosidad persistente, radar (`teledeteccion-seleccion-y-descarga`).
4. **Calcular variables fenológicas**: índices por fecha, fecha de pico, duración y amplitud [F1].
5. **Clasificar cultivos** con características **multitemporales** (un solo momento suele confundir cultivos parecidos) y muestras de campo (`ml-espacial-clasificacion-exactitud`) [F2][F3].
6. **Evaluar** con parcelas de referencia independientes por zona; reportar exactitud por cultivo.
7. **Estimar superficie** con muestra y estimador ajustado, no solo contando píxeles [F4].
8. **Interpretar vigor y estrés** comparando con parcelas similares y con el mismo estado fenológico; para agua, usar índice de humedad y temperatura (`teledeteccion-vegetacion`, `teledeteccion-temperatura-superficial`).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Serie temporal | Observaciones a lo largo de todo el ciclo; el momento de máximo vigor y la forma de la curva distinguen cultivos [F1][F2] |
| Resolución | La parcela debe contener varios píxeles puros; en parcelas muy pequeñas, mezcla espectral [F1] |
| Clasificación | Características multitemporales superan a las de una sola fecha en separación de cultivos [F2][F3] |
| Estimación de área | Con muestra de referencia y estimador, con intervalo [F4] |

## Reglas duras
- **Nunca** compares vigor entre parcelas en distinta etapa fenológica como si fuesen iguales.
- **Nunca** presentes un mapa de cultivos sin exactitud por cultivo.
- **Nunca** supongas el calendario agrícola; usa el local.
- **No** extrapoles un modelo de una campaña/zona a otra sin reevaluar.
- **Pide confirmación** de cualquier recomendación agronómica: el índice es una señal, no un diagnóstico.

## Errores frecuentes
- Parcelas pequeñas con mezcla de caminos y linderos.
- Nubes en el pico del ciclo que impiden ver la fecha de máximo.
- Cultivos con calendarios solapados clasificados como el mismo.
- Estrés hídrico confundido con senescencia natural.
- Confundir pastizal con cultivo.

## Validación
- Parcelas de referencia con visita de campo o imagen de alta resolución.
- Curvas fenológicas por cultivo coherentes con el calendario.
- Matriz de errores por cultivo con intervalos; superficie ajustada.

## Qué reportar al usuario
Cultivos y calendario usados, imágenes, método, exactitud por cultivo, superficie con incertidumbre, mapa de vigor/estrés si aplica, y limitaciones.

## Herramientas
AtlasGeo: `search_stac` y `download_assets` para obtener las escenas y `apply_cloud_mask` para nubes; los índices (ndvi, evi, ndre, ndmi) y las diferencias entre fechas con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`); clasificación y evaluación en las skills citadas.

## Fuentes
- [F1] Weiss, M., Jacob, F. y Duveiller, G. (2020). Remote sensing for agricultural applications: A meta-review. Remote Sensing of Environment 236:111402. https://doi.org/10.1016/j.rse.2019.111402 — verificado: 2026-10-10 — tipo: paper
- [F2] Inglada, J. et al. (2015). Assessment of an operational system for crop type map production using high temporal and spatial resolution satellite optical imagery. Remote Sensing 7(9):12356–12379. https://doi.org/10.3390/rs70912356 — verificado: 2026-10-10 — tipo: paper
- [F3] Belgiu, M. y Csillik, O. (2018). Sentinel-2 cropland mapping using pixel-based and object-based time-weighted dynamic time warping analysis. Remote Sensing of Environment 204:509–523. https://doi.org/10.1016/j.rse.2017.10.005 — verificado: 2026-10-10 — tipo: paper
- [F4] Olofsson, P. et al. (2014). Good practices for estimating area and assessing accuracy of land change. Remote Sensing of Environment 148:42–57. https://doi.org/10.1016/j.rse.2014.02.015 — verificado: 2026-10-10 — tipo: paper
