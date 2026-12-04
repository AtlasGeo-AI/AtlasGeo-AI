---
name: ml-espacial-aprendizaje-profundo
description: >
  Usar para decidir y planificar el uso de redes neuronales profundas con imágenes y datos geoespaciales: segmentación semántica,
  detección de objetos, conteo, clasificación de parches, transferencia y modelos preentrenados; requisitos de datos, anotación,
  entrenamiento y evaluación. Activar cuando el usuario mencione: aprendizaje profundo, deep learning, red neuronal, CNN, U-Net,
  detección de objetos, segmentación semántica, modelo preentrenado, edificios, árboles, vehículos, anotaciones, GPU.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [ml-espacial, teledeteccion, deep-learning]
---

# Aprendizaje profundo con imágenes geoespaciales

## Cuándo usar
- Detectar o segmentar objetos con forma compleja en imágenes de alta resolución (edificios, árboles, vehículos, caminos, cultivos).
- La tarea es repetitiva y a gran escala, y hay (o se puede crear) un conjunto de entrenamiento suficiente.
- **Antes** de decidir, verifica si un **método más simple** (clasificación por píxel, OBIA, índices) resuelve el caso: el aprendizaje profundo no es siempre necesario.

## Antes de empezar
Aclara con el usuario: **la tarea exacta** (clasificar parches, segmentar, detectar cajas, contar), **imágenes disponibles** (resolución, bandas, fechas), **cantidad y calidad de anotaciones**, **recursos de cómputo**
(GPU) y **exactitud necesaria**. Si el usuario **no tiene anotaciones**, no prometas resultados: propón anotar una muestra, usar un modelo preentrenado y afinarlo, o un enfoque más simple.

## Flujo recomendado
1. **Definir la tarea y la leyenda**; decidir la unidad (parche, píxel, objeto).
2. **Preparar datos**: normalizar, recortar a teselas de tamaño fijo, georreferenciar, separar en entrenamiento/validación/prueba **por zonas**, no por teselas contiguas.
3. **Anotar** una muestra con protocolo y control de calidad (doble revisión de una fracción) [F1].
4. **Elegir arquitectura y punto de partida**: usar un modelo preentrenado cuando sea posible (transferencia); arquitecturas de segmentación tipo codificador-decodificador (U-Net) para segmentación [F2][F3].
5. **Entrenar** con aumento de datos coherente (rotaciones, volteos), controlar sobreajuste y registrar semillas e hiperparámetros.
6. **Evaluar en una zona/fecha no vistas** con métricas por clase (precisión, exhaustividad, IoU/F1) y revisión visual [F1][F2].
7. **Inferir** con solape entre teselas y fusionar sin costuras; vectorizar y limpiar.
8. **Documentar** el modelo (datos, versión, métricas, limitaciones) y su área de aplicabilidad.

## Parámetros y criterios
| Aspecto | Criterio |
|---|---|
| Partición | Por zona geográfica o por fecha; no aleatoria entre teselas vecinas [F1] |
| Métricas de segmentación | IoU y F1 por clase; no usar solo exactitud global [F1] |
| Transferencia | Un modelo preentrenado reduce la cantidad de datos necesaria, pero el dominio (sensor, resolución) debe ser parecido [F1][F2] |
| Datos necesarios | Depende de la tarea y del modelo; no hay cifra universal (criterio práctico) |

## Reglas duras
- **No** prometas desempeño sin evaluar en datos no vistos de otra zona o fecha.
- **No** apliques un modelo a otro sensor o resolución sin volver a evaluar.
- **No** mezcles teselas del mismo lugar entre entrenamiento y prueba.
- **No** presentes salidas de un modelo como verdad terreno; reporta su exactitud.
- Si no hay GPU o datos, **dilo** y propón una alternativa.
- En una **máquina remota efímera** (se apaga por inactividad o por límite de uso): guarda un punto de control (pesos, optimizador, época) cada pocas épocas y **bájalo** al workspace; al reanudar, cárgalo antes de seguir. Sin eso, un corte pierde todo el entrenamiento (criterio práctico).
- **No** pidas GPU si el usuario no la permitió: entrena en CPU con un modelo y un lote más pequeños, o explica qué ganaría con GPU.

## Errores frecuentes
- Fuga de datos entre entrenamiento y prueba por teselas solapadas.
- Clases muy desbalanceadas sin tratamiento (el modelo predice "fondo").
- Anotaciones inconsistentes entre anotadores.
- Costuras y artefactos en bordes de tesela al inferir.
- Aplicar un modelo entrenado en verano a imágenes de invierno sin reevaluar.

## Validación
- Métricas por clase en conjunto de prueba independiente (zona/fecha distintas) [F1].
- Inspección visual de falsos positivos y negativos típicos.
- Comparación con una línea base simple (método tradicional) para justificar el modelo.

## Qué reportar al usuario
Tarea, datos y anotaciones (cuántos, cómo), modelo y punto de partida, métricas por clase en datos no vistos, limitaciones (sensor, región, estación), recursos usados y ruta del modelo y de los resultados.

## Herramientas
Entrenamiento e inferencia con bibliotecas de aprendizaje profundo en scripts validados (`validate_script`) o en la máquina remota del usuario (`colab_run_code`, con `colab_upload`/`colab_download` para datos y puntos de control); para LiDAR, `train_lidar_model` y `classify_ml`; preparación de teselas con `raster-mosaico-recorte-remuestreo`; evalúa con `ml-espacial-clasificacion-exactitud`.

## Fuentes
- [F1] Ma, L. et al. (2019). Deep learning in remote sensing applications: A meta-analysis and review. ISPRS Journal of Photogrammetry and Remote Sensing 152:166–177. https://doi.org/10.1016/j.isprsjprs.2019.04.015 — verificado: 2026-10-10 — tipo: paper
- [F2] Zhu, X. X. et al. (2017). Deep learning in remote sensing: A comprehensive review and list of resources. IEEE Geoscience and Remote Sensing Magazine 5(4):8–36. https://doi.org/10.1109/MGRS.2017.2762307 — verificado: 2026-10-10 — tipo: paper
- [F3] Ronneberger, O., Fischer, P. y Brox, T. (2015). U-Net: Convolutional networks for biomedical image segmentation. MICCAI 2015, LNCS 9351:234–241. https://doi.org/10.1007/978-3-319-24574-4_28 — verificado: 2026-10-10 — tipo: paper
