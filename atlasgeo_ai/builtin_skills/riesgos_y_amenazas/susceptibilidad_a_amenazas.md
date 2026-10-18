---
name: riesgos-susceptibilidad-amenazas
description: >
  Usar para mapear susceptibilidad a amenazas naturales (deslizamientos, movimientos en masa, inundaciones, erosión) con
  factores condicionantes, métodos heurísticos, estadísticos o de aprendizaje automático, y validar con inventarios de eventos.
  Activar cuando el usuario mencione: susceptibilidad, amenaza, peligro, deslizamiento, movimiento en masa, inundación, zonas de
  riesgo, factores condicionantes, inventario de deslizamientos, mapa de peligro, vulnerabilidad, riesgo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [riesgos, terreno, hidrologia]
---

# Susceptibilidad a amenazas naturales

## Cuándo usar
- Zonificar **dónde** es más probable que ocurra un fenómeno (deslizamientos, inundaciones, erosión) a partir del terreno y otros factores.
- Priorizar áreas para estudios de detalle, obras o ordenamiento.
- **No** es un estudio de **peligro** (que añade cuándo/cuánto) ni de **riesgo** (que añade exposición y vulnerabilidad): declara qué se entrega [F1].

## Antes de empezar
Aclara: **fenómeno** y su **escala**, **inventario de eventos** (ubicación, fecha, tipo; calidad y completitud), **factores condicionantes disponibles** (pendiente, litología, cobertura, distancia a ríos/vías/fallas,
precipitación, TWI) y **unidad de mapeo** (píxel, ladera). Si el usuario **no tiene inventario**, un método **heurístico/multicriterio** puede dar una zonificación preliminar (`gis-analisis-multicriterio`), pero **no** se podrá validar ni
llamarla "probabilidad". Si el usuario pide "riesgo", **explica la diferencia** y aclara qué datos de exposición y vulnerabilidad faltan.

## Flujo recomendado
1. **Definir el producto**: susceptibilidad relativa (clases) o probabilidad espacial; y su escala de aplicación.
2. **Preparar el inventario**: depurar duplicados, separar por tipo/activación, dividir en entrenamiento y validación (por zonas o por tiempo) [F2].
3. **Preparar los factores**: misma rejilla y CRS, escalas coherentes; revisar la colinealidad y la relevancia física (`terreno-caracterizacion-superficie`, `hidrologia-dem-acondicionamiento-cuencas`).
4. **Elegir el método**: heurístico (índices ponderados), bivariado (razón de frecuencia, pesos de evidencia), multivariado (regresión logística, árboles/random forest) [F2][F3].
5. **Seleccionar los puntos de ausencia** (zonas sin eventos) con un criterio explícito: aleatorios fuera de zonas con eventos y con equilibrio respecto a las presencias [F2].
6. **Entrenar y evaluar** con datos independientes: curvas de éxito y de predicción, AUC, y mapa de residuos [F2][F4].
7. **Clasificar** en clases con criterio explícito (cuantiles o acumulado de área) y revisar la plausibilidad física.
8. **Reportar** limitaciones, incertidumbre y el alcance (no es peligro ni riesgo).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Inventario | Con fecha y tipo; un inventario incompleto o sesgado hacia caminos sesga el modelo [F2][F5] |
| Validación | Partición independiente (zona o tiempo); no reportar solo el ajuste en datos de entrenamiento [F2][F4] |
| Métrica | AUC y curvas de éxito/predicción; complementar con evaluación espacial de residuos [F2] |
| Clases | Definir cortes de manera explícita; reportar el porcentaje de área y de eventos por clase [F4] |

## Reglas duras
- **Nunca** llames "riesgo" a un mapa de susceptibilidad; usa el término correcto [F1].
- **Nunca** presentes la probabilidad de un modelo sin inventario validado como probabilidad real.
- **Nunca** valides con los mismos eventos con que entrenaste.
- **No** apliques un modelo a una región con factores o contexto geológico distintos sin reevaluar.
- **Declara** la calidad del inventario y los factores que faltan (lluvia detonante, sismos).

## Errores frecuentes
- Inventario sesgado hacia lugares accesibles.
- Factores derivados del mismo MDT sobrecontados (pendiente, curvatura, TWI) sin análisis de colinealidad.
- Puntos de ausencia que caen cerca de eventos (contaminación).
- Clasificar susceptibilidad con cortes arbitrarios que inflan "zona alta".
- Ignorar el tiempo: eventos de épocas distintas con diferente cobertura.

## Validación
- Curvas de éxito y predicción y AUC en datos independientes.
- Porcentaje de eventos de validación en cada clase de susceptibilidad (la clase alta debe concentrar eventos en una pequeña fracción del área).
- Revisión por un especialista del contexto geológico/hidrológico y de la plausibilidad física.

## Qué reportar al usuario
Fenómeno, unidad y escala, inventario (cuántos eventos, calidad), factores, método, métricas en datos independientes, mapa de clases con porcentajes, limitaciones y qué no es (peligro/riesgo).

## Herramientas
Derivadas del terreno (`terreno-caracterizacion-superficie`), hidrología (`hidrologia-dem-acondicionamiento-cuencas`), modelado (`ml-espacial-regresion-prediccion`) y multicriterio (`gis-analisis-multicriterio`); muestreo con `gis-muestreo-espacial`.

## Fuentes
- [F1] Fell, R., Corominas, J., Bonnard, C., Cascini, L., Leroi, E. y Savage, W. Z. (2008). Guidelines for landslide susceptibility, hazard and risk zoning for land use planning. Engineering Geology 102(3–4):85–98. https://doi.org/10.1016/j.enggeo.2008.03.022 — verificado: 2026-10-10 — tipo: paper
- [F2] Reichenbach, P., Rossi, M., Malamud, B. D., Mihir, M. y Guzzetti, F. (2018). A review of statistically-based landslide susceptibility models. Earth-Science Reviews 180:60–91. https://doi.org/10.1016/j.earscirev.2018.03.001 — verificado: 2026-10-10 — tipo: paper
- [F3] Malczewski, J. (2006). GIS-based multicriteria decision analysis: a survey of the literature. International Journal of Geographical Information Science 20(7):703–726. https://doi.org/10.1080/13658810600661508 — verificado: 2026-10-10 — tipo: paper
- [F4] Chung, C.-J. F. y Fabbri, A. G. (2003). Validation of spatial prediction models for landslide hazard mapping. Natural Hazards 30:451–472. https://doi.org/10.1023/B:NHAZ.0000007172.62651.2b — verificado: 2026-10-10 — tipo: paper
- [F5] Guzzetti, F. et al. (2012). Landslide inventory maps: New tools for an old problem. Earth-Science Reviews 112(1–2):42–66. https://doi.org/10.1016/j.earscirev.2012.02.001 — verificado: 2026-10-10 — tipo: paper
