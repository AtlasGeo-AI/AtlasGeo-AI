---
name: teledeteccion-series-temporales-cambios
description: >
  Usar para detectar y cuantificar cambios con imágenes de varias fechas: diferenciación, comparación posclasificación,
  tendencias y quiebres en series temporales (LandTrendr, CCDC, BFAST), deforestación, expansión urbana, pérdida o ganancia de
  cobertura. Activar cuando el usuario mencione: cambios, deforestación, antes y después, multitemporal, serie temporal,
  tendencia, quiebre, perturbación, expansión urbana, pérdida de bosque, diferencia entre fechas, detección de cambios.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, cambios, series-temporales]
---

# Detección de cambios y series temporales

## Cuándo usar
- Comparar dos fechas (pre/post evento) o analizar muchas fechas (series).
- Estimar **áreas** de pérdida/ganancia de cobertura con incertidumbre.
- Descubrir tendencias, estacionalidad y momentos de perturbación.

## Antes de empezar
Define: **qué cambio** (cobertura, vigor, agua, urbanización), **periodo y frecuencia**, **sensor(es)**, **resolución mínima** del cambio (unidad mínima cartografiable) y **datos de referencia** disponibles
para validar. Pregunta por la **estación**: comparar fechas de épocas distintas produce cambios fenológicos, no reales. Si el usuario no define periodo, propón dos fechas de **la misma época del año**.

## Flujo recomendado
1. **Preparar las imágenes**: reflectancia de superficie, enmascarar nubes/sombras, **coregistrar** (error subpíxel) y alinear la rejilla [F1].
2. **Armonizar** sensores y líneas base (offset de Sentinel-2, normalización entre sensores) (`teledeteccion-correccion-atmosferica-topografica`).
3. **Elegir el enfoque**:
   - Dos fechas, cambio continuo → **diferencia** o razón de un índice; cambio de clases → **comparación posclasificación**.
   - Muchas fechas → **análisis de serie** (trayectoria): tendencia (Theil-Sen/Mann-Kendall), quiebres (BFAST, LandTrendr, CCDC) [F2][F3][F4].
4. **Definir umbrales** con un método objetivo (p. ej. Otsu sobre el histograma de la diferencia o desviaciones estándar) y comprobarlos con ejemplos conocidos.
5. **Postprocesar**: eliminar píxeles aislados (filtro de mayoría/área mínima) para reducir "sal y pimienta".
6. **Estimar áreas con muestreo**: no cuentes píxeles; usa muestra de referencia estratificada y estima áreas con intervalo de confianza [F5].
7. **Validar** y reportar exactitud (matriz de errores, exactitud del usuario y del productor).

## Parámetros y criterios
| Enfoque | Cuándo | Cautela |
|---|---|---|
| Diferencia de índice | Cambio de vigor/humedad entre dos fechas | Sensible a fenología y atmósfera [F1] |
| Posclasificación | Cambio entre clases | Los errores de ambas clasificaciones se acumulan; la exactitud del cambio es menor que la de cada mapa [F1] |
| Tendencia monótona | Series largas, cambio gradual | No detecta cambios abruptos |
| LandTrendr | Perturbación/recuperación anual en Landsat | Requiere compuestos anuales limpios [F3] |
| CCDC | Series densas, cambio de cobertura continuo | Requiere muchas observaciones por año [F4] |
| BFAST | Quiebres en tendencia y estacionalidad | Parametrizar el modelo estacional [F2] |

## Reglas duras
- **No** compares fechas de estaciones distintas sin modelar la fenología.
- **No** midas el área de cambio contando píxeles y reportándola como exacta: usa estimación basada en muestra [F5].
- **No** declares "cambio" en zonas con nubes/sombras no enmascaradas ni con error de registro mayor a medio píxel (criterio práctico).
- Una serie con pocas observaciones por año **no** se analiza con modelos que las requieren; avisa.

## Errores frecuentes
- Confundir cambio estacional con cambio real.
- Mezclar sensores sin normalizar (diferencias de banda).
- Umbral único para todo el territorio.
- Falsos cambios en bordes por desplazamiento entre imágenes.
- Reportar el área de cambio sin incertidumbre.

## Validación
- Muestra de referencia independiente (imágenes de alta resolución, campo) con tamaño y diseño documentados (`gis-muestreo-espacial`).
- Matriz de errores del cambio y áreas ajustadas con su intervalo de confianza [F5].
- Revisión visual de transiciones evidentes (cortes, quemas, construcciones).

## Qué reportar al usuario
Periodo y fechas, método y umbrales, área de cambio **con intervalo**, exactitud, limitaciones (nubes, estacionalidad), y ruta de los mapas de magnitud y de año de cambio.

## Herramientas
La diferencia entre dos fechas (mismo índice, misma rejilla y mismas unidades) se calcula con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`); para series y quiebres, algoritmos específicos en el motor disponible (`find_tool_for_task`). Si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Zhu, Z. (2017). Change detection using Landsat time series: A review of frequencies, preprocessing, algorithms, and applications. ISPRS Journal of Photogrammetry and Remote Sensing 130:370–384. https://doi.org/10.1016/j.isprsjprs.2017.06.013 — verificado: 2026-10-10 — tipo: paper
- [F2] Verbesselt, J., Hyndman, R., Newnham, G. y Culvenor, D. (2010). Detecting trend and seasonal changes in satellite image time series. Remote Sensing of Environment 114(1):106–115. https://doi.org/10.1016/j.rse.2009.08.014 — verificado: 2026-10-10 — tipo: paper
- [F3] Kennedy, R. E., Yang, Z. y Cohen, W. B. (2010). Detecting trends in forest disturbance and recovery using yearly Landsat time series: 1. LandTrendr. Remote Sensing of Environment 114(12):2897–2910. https://doi.org/10.1016/j.rse.2010.07.008 — verificado: 2026-10-10 — tipo: paper
- [F4] Zhu, Z. y Woodcock, C. E. (2014). Continuous change detection and classification of land cover using all available Landsat data. Remote Sensing of Environment 144:152–171. https://doi.org/10.1016/j.rse.2014.01.011 — verificado: 2026-10-10 — tipo: paper
- [F5] Olofsson, P. et al. (2014). Good practices for estimating area and assessing accuracy of land change. Remote Sensing of Environment 148:42–57. https://doi.org/10.1016/j.rse.2014.02.015 — verificado: 2026-10-10 — tipo: paper
