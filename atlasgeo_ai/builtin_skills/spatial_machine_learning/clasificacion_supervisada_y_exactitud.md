---
name: ml-espacial-clasificacion-exactitud
description: >
  Usar para producir un mapa temático con clasificación supervisada (random forest, SVM, máxima verosimilitud, redes) y,
  sobre todo, para evaluar su exactitud sin engañarse: muestras de entrenamiento y de referencia, validación espacial, matriz de
  confusión, estimación de áreas y área de aplicabilidad. Activar cuando el usuario mencione: clasificación supervisada, mapa
  de cobertura, uso del suelo, random forest, muestras de entrenamiento, exactitud, matriz de confusión, kappa, validación
  cruzada, sobreajuste, estimar áreas, mapa de cultivos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [ml-espacial, teledeteccion, calidad]
---

# Clasificación supervisada y evaluación de exactitud

## Cuándo usar
- Producir un mapa temático (cobertura, uso, cultivos, cambio) con un modelo entrenado a partir de muestras etiquetadas.
- **Reportar** cuán bueno es el mapa: el error más común es validar con datos que el modelo ya "vio" o que están junto a ellos.
- Decidir si un modelo entrenado en una zona puede aplicarse en otra.
- Sin muestras etiquetadas: `ml-espacial-clasificacion-no-supervisada`. Con objetos en lugar de píxeles: `ml-espacial-segmentacion-obia`. Variable continua: `ml-espacial-regresion-prediccion`.

## Antes de empezar
Debes tener o definir con el usuario: **leyenda** (clases mutuamente excluyentes y completas, con definición operativa), **unidad mínima cartografiable**, **imagen(es)** preprocesadas (`teledeteccion-optica-preproceso-indices`),
**muestras de entrenamiento** y **muestra de referencia independiente** (`gis-muestreo-espacial`), y **zona y fecha** a las que se aplicará el modelo. Si el usuario no tiene leyenda, propón una **simple** (pocas clases,
distinguibles) y valida con él; si no tiene muestras, **no inventes etiquetas**: propón cómo obtenerlas (campo, interpretación visual de imágenes de alta resolución, productos existentes con su exactitud).

## Flujo recomendado
1. **Fijar la leyenda** y la unidad mínima cartografiable; evitar clases heterogéneas sin criterio.
2. **Diseñar el muestreo de referencia con probabilidad conocida** (aleatorio o estratificado), **separado** del entrenamiento [F1][F2].
3. **Construir predictores** coherentes (reflectancia corregida, índices, textura, topografía, series temporales) y comprobar que existen en toda el área [F3].
4. **Entrenar** el clasificador; empezar con un modelo robusto (p. ej. random forest) y ajustar hiperparámetros con **validación espacial**, no aleatoria [F3][F4][F5].
5. **Tratar el desbalance**: clases raras con pocas muestras; usar pesos o más muestras, no solo exactitud global.
6. **Evaluar** con la muestra de referencia independiente: matriz de errores y exactitudes global, del usuario y del productor por clase [F1].
7. **Estimar áreas** por clase a partir de la matriz de errores (no contando píxeles del mapa), con intervalos de confianza [F1].
8. **Delimitar el área de aplicabilidad** si se aplica fuera de la zona o época de entrenamiento [F5].
9. **Documentar** diseño, leyenda, predictores, modelo, métricas y mapa de incertidumbre.

## Parámetros y criterios
**Componentes de una evaluación rigurosa** [F1][F2]

| Componente | Qué exige |
|---|---|
| Diseño de muestreo | Muestreo probabilístico con probabilidades de inclusión conocidas [F1] |
| Diseño de respuesta | Protocolo de asignación de la clase de referencia con representación espacial y temporal suficiente [F1] |
| Análisis | Estimadores consistentes con el diseño; matriz de errores estimada y exactitudes global, del usuario y del productor [F1] |
| Documentación | Describir el método para que la evaluación sea reproducible [F2] |

**Métricas** (se calculan de la matriz de errores) [F1][F6]

| Métrica | Qué dice |
|---|---|
| Exactitud global | Proporción de acierto; engaña si hay clases dominantes [F1] |
| Exactitud del usuario | De lo mapeado como X, cuánto es realmente X (error de comisión) [F1] |
| Exactitud del productor | De lo que realmente es X, cuánto se mapeó como X (error de omisión) [F1] |
| Desacuerdo de cantidad y de asignación | Descomposición recomendada en lugar de kappa [F6] |

**Validación de modelos espaciales** [F4][F5]

| Problema | Consecuencia | Solución |
|---|---|---|
| Autocorrelación espacial ignorada en la validación aleatoria | Evaluación demasiado optimista [F4] | Validación por bloques o por zonas separadas espacialmente [F4] |
| Modelo aplicado donde los predictores son distintos a los de entrenamiento | La exactitud estimada no es válida allí [F5] | Calcular el área de aplicabilidad (AOA) [F5] |

Reglas de tamaño de muestra y de proporción entrenamiento/validación: no hay cifra universal; defínelas con el diseño de muestreo y la variabilidad de cada clase (criterio práctico).

## Reglas duras
- **Nunca** evalúes con las mismas muestras de entrenamiento ni con píxeles vecinos de ellas.
- **Nunca** reportes solo la exactitud global; incluye usuario y productor **por clase**.
- **Nunca** calcules áreas contando píxeles del mapa como si fueran exactas [F1].
- **Nunca** inventes muestras de referencia ni etiquetes "a ojo" sin protocolo.
- **No** apliques el modelo en otra región o estación sin comprobar el rango de los predictores [F5].

## Errores frecuentes
- **Validar con píxeles vecinos** de los de entrenamiento: la métrica sale alta y el mapa falla en otra zona [F4].
- **Reportar solo exactitud global**: oculta clases raras con mala exactitud [F1].
- **Muestra de referencia no probabilística** (puntos "cómodos", cerca de caminos) [F1][F2].
- **Mezclar clases heterogéneas** sin criterio.
- **Confundir exactitud del mapa con exactitud del modelo**: en cambio de cobertura, la exactitud del cambio es menor que la de cada mapa.
- **No documentar el diseño**: la evaluación no se puede reproducir ni auditar [F2].

## Validación
1. Matriz de errores con exactitudes calculada con una muestra independiente [F1].
2. Validación espacial documentada, con la diferencia frente a la validación aleatoria [F4].
3. Mapa de incertidumbre o de probabilidad máxima y el área de aplicabilidad si hay extrapolación [F5].
4. Revisión visual contra imagen de alta resolución en zonas de confusión conocidas.

## Qué reportar al usuario
Leyenda, muestras (cuántas, cómo se obtuvieron), predictores, modelo, matriz de errores y exactitudes por clase, áreas por clase **con intervalo**, zonas poco fiables y limitaciones; ruta del mapa y de la capa de incertidumbre.

## Herramientas
Clasificación supervisada en el motor de análisis de imagen disponible (`find_tool_for_task`); para nubes de puntos LiDAR, `train_lidar_model` y `classify_ml`. Muestreo con `gis-muestreo-espacial`. Reporta el diseño y las métricas; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Olofsson, P., Foody, G. M., Herold, M., Stehman, S. V., Woodcock, C. E. y Wulder, M. A. (2014). Good practices for estimating area and assessing accuracy of land change. Remote Sensing of Environment 148:42–57. https://doi.org/10.1016/j.rse.2014.02.015 — verificado: 2026-10-10 — tipo: paper
- [F2] Stehman, S. V. y Foody, G. M. (2019). Key issues in rigorous accuracy assessment of land cover products. Remote Sensing of Environment 231:111199. https://nottingham-repository.worktribe.com/output/2306994 — verificado: 2026-10-10 — tipo: paper
- [F3] Maxwell, A. E., Warner, T. A. y Fang, F. (2018). Implementation of machine-learning classification in remote sensing: an applied review. International Journal of Remote Sensing 39(9):2784–2817. https://doi.org/10.1080/01431161.2018.1433343 — verificado: 2026-10-10 — tipo: paper
- [F4] Ploton, P. et al. (2020). Spatial validation reveals poor predictive performance of large-scale ecological mapping models. Nature Communications 11:4540. https://doi.org/10.1038/s41467-020-18321-y — verificado: 2026-10-10 — tipo: paper
- [F5] Meyer, H. y Pebesma, E. (2021). Predicting into unknown space? Estimating the area of applicability of spatial prediction models. Methods in Ecology and Evolution 12:1620–1633. https://arxiv.org/abs/2005.07939 — verificado: 2026-10-10 — tipo: paper
- [F6] Pontius, R. G. y Millones, M. (2011). Death to Kappa: birth of quantity disagreement and allocation disagreement for accuracy assessment. International Journal of Remote Sensing 32(15):4407–4429. https://doi.org/10.1080/01431161.2011.552923 — verificado: 2026-10-10 — tipo: paper
