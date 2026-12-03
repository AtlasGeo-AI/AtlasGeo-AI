---
name: lidar-clasificacion-ml
description: >
  Usar para clasificar una nube de puntos LiDAR con aprendizaje automático: suelo, vegetación baja/media/alta, edificios y ruido,
  entrenando con nubes ya clasificadas o con auto-entrenamiento, y aplicando el modelo a otras hojas. Activar cuando el usuario
  mencione: clasificación ML, entrenar modelo LiDAR, clasificar edificios, vegetación, nube sin clasificar, modelos
  reutilizables, hojas LiDAR, nube oficial clasificada, clases ASPRS, F1 de clasificación.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [lidar, ml-espacial, calidad]
---

# LiDAR: clasificación con aprendizaje automático

## Cuándo usar
- La nube **no está clasificada** o la clasificación disponible no es fiable (suelo, vegetación, edificios).
- Hay **nubes de referencia ya clasificadas** (oficiales de la zona) para entrenar un modelo reutilizable en hojas vecinas.
- El filtrado clásico (SMRF/PMF/CSF) deja errores en zonas mixtas (edificios, vegetación densa); para suelo con filtros clásicos, `lidar-filtrado-suelo-calidad`.

## Antes de empezar
Necesitas: **la nube a clasificar**, **clases deseadas** (estándar ASPRS: 2 suelo, 3–5 vegetación, 6 edificios, 7 y 18 ruido), **si hay nubes de entrenamiento** con etiquetas confiables de la misma zona y sensor, y
**cómo se evaluará** (puntos de control, muestra manual). Si **no hay** nubes de referencia, usa el **auto-entrenamiento** (aprende de puntos seguros de la propia nube) y **dilo**: su calidad es menor que con etiquetas reales. Pregunta
por la densidad y la fecha: modelos entrenados en otra densidad o sensor pueden fallar.

## Flujo recomendado
1. **Inspeccionar** la nube y las de entrenamiento: densidad, retornos, CRS, clases presentes.
2. **Limpiar ruido** grosero previo si es necesario.
3. **Elegir la estrategia**: auto-entrenamiento en la propia nube, o modelo entrenado con nubes etiquetadas (acumulativo: puede ir aprendiendo de más hojas).
4. **Entrenar** con nubes bien clasificadas y representativas del terreno y cobertura; **registrar** el modelo con nombre y las nubes usadas.
5. **Aplicar** el modelo a la nube y a las hojas contiguas; revisar la consistencia en los bordes de hoja.
6. **Evaluar** con puntos de referencia independientes: por clase (precisión, exhaustividad, F1) y revisión visual por perfiles [F1][F2].
7. **Corregir** zonas conflictivas (agua, puentes, edificios con vegetación) con reglas o reentrenamiento.
8. **Generar productos** (`lidar-terreno-dosel`) solo después de validar la clasificación.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Códigos de clase ASPRS | 2 = suelo; 3, 4, 5 = vegetación baja, media, alta; 6 = edificios; 7 = ruido bajo; 9 = agua; 18 = ruido alto [F3] |
| Altura mínima de edificio | Parámetro de entrada de la clasificación (2.5 m en la herramienta de AtlasGeo por defecto); ajustar a la zona (criterio práctico) |
| Variables habituales | Altura sobre el suelo, retornos (número y orden), intensidad, rugosidad y planaridad local, curvatura [F1][F2] |
| Evaluación | Matriz de confusión por clase; F1 por clase; reportar clases raras aparte [F1] |
| Generalización | Un modelo debe evaluarse en una hoja o zona **no usada** para entrenar |

## Reglas duras
- **Nunca** evalúes con las mismas nubes de entrenamiento.
- **Nunca** apliques un modelo a otra zona/sensor/densidad sin evaluar en una muestra de esa zona.
- **No** declares exactitud de clasificación sin referencia independiente.
- **No** sobrescribas la nube original; la salida es un archivo nuevo.
- Si usaste auto-entrenamiento, **indícalo** en el reporte.

## Errores frecuentes
- Etiquetas de entrenamiento con errores propios (clasificación oficial imperfecta) que el modelo aprende.
- Clases desbalanceadas: el modelo ignora las raras (edificios pequeños).
- Cambio de densidad/sensor entre hojas.
- Confundir puentes, cables o agua con otras clases.
- Costuras de clasificación en los bordes de hojas.

## Validación
- Muestra de puntos de referencia por clase (manual o de campo) con matriz de confusión.
- Perfiles transversales en zonas críticas.
- MDT derivado sin mesetas ni hoyos (`lidar-filtrado-suelo-calidad`).
- Comparación con un clasificador clásico en una zona de control.

## Qué reportar al usuario
Estrategia (auto-entrenamiento o modelo nombrado), datos de entrenamiento, conteo por clase, métricas por clase en datos independientes, zonas problemáticas y modelo guardado para reutilizar.

## Herramientas
AtlasGeo (LiDAR): `classify_ml(input, output, model="auto"|nombre, min_building_height, save_model)` clasifica; `train_lidar_model(training_paths, name, add)` entrena y acumula modelos; `list_lidar_models()` los lista. Requiere scikit-learn.
`las_preview` ayuda a revisar. Reporta el modelo y sus métricas; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Weinmann, M., Jutzi, B., Hinz, S. y Mallet, C. (2015). Semantic point cloud interpretation based on optimal neighborhoods, relevant features and efficient classifiers. ISPRS Journal of Photogrammetry and Remote Sensing 105:286–304. https://doi.org/10.1016/j.isprsjprs.2015.01.016 — verificado: 2026-10-10 — tipo: paper
- [F2] scikit-learn (vigente). Métodos de conjunto (random forest, gradient boosting) y métricas de clasificación. https://scikit-learn.org/stable/modules/ensemble.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] OGC / ASPRS (vigente). Formato LAS: códigos de clasificación estándar. https://www.ogc.org/standards/las/ — verificado: 2026-10-10 — tipo: estandar
