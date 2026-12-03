---
name: ml-espacial-clasificacion-no-supervisada
description: >
  Usar para agrupar píxeles o entidades por similitud sin muestras etiquetadas (clustering): K-means, ISODATA, mezcla gaussiana,
  jerárquico; elegir el número de clústeres, interpretar y etiquetar clases, y decidir si conviene pasar a supervisada. Activar
  cuando el usuario mencione: clasificación no supervisada, clustering, k-means, ISODATA, agrupar, clústeres espectrales,
  sin muestras de campo, exploración de la imagen, cuántas clases hay, unsupervised.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [ml-espacial, teledeteccion]
---

# Clasificación no supervisada (clustering)

## Cuándo usar
- **No hay muestras etiquetadas** y hace falta una primera estructura de la imagen.
- Exploración: ¿cuántos tipos espectrales distintos hay? ¿dónde están?
- Generar clases semilla para después definir muestras de entrenamiento.
- Si el usuario necesita **un mapa con clases temáticas definidas** (bosque, cultivo, agua) y tiene muestras o puede obtenerlas: `ml-espacial-clasificacion-exactitud`.

## Antes de empezar
Necesitas: **imagen preprocesada** (reflectancia, nubes enmascaradas), **bandas o índices** a usar, **número aproximado de clases buscadas** (o un rango), **tamaño del área** y **qué decisión**
se tomará. Pregunta: "¿cuántos tipos de cobertura esperas ver?". Si el usuario no sabe, empieza con un **rango** (p. ej. de 5 a 15) y deja que las métricas y la interpretación decidan.

## Flujo recomendado
1. **Seleccionar variables**: bandas no redundantes, índices informativos; considerar reducción por PCA si hay muchas bandas correlacionadas (`teledeteccion-analisis-espectral`).
2. **Estandarizar** las variables si tienen escalas distintas (el clustering usa distancias).
3. **Elegir el algoritmo**: K-means (clústeres compactos y de tamaño similar), ISODATA (ajusta el número de clases), mezcla gaussiana (clases elípticas y probabilidades), jerárquico (pocos datos) [F1][F2].
4. **Probar varios números de clústeres** y compararlos con una métrica interna (silueta, Davies-Bouldin, inercia) y con la interpretabilidad [F1][F3][F4].
5. **Muestrear** si la imagen es muy grande: ajustar el modelo sobre una muestra aleatoria y aplicarlo a toda la imagen.
6. **Interpretar los clústeres**: ver su firma espectral, ubicarlos sobre imagen en color verdadero y asignarles una etiqueta temática (con apoyo de campo o imágenes de alta resolución).
7. **Fusionar clústeres** equivalentes y separar clústeres que mezclan clases.
8. **Evaluar** con una muestra de referencia independiente (`ml-espacial-clasificacion-exactitud`); sin evaluación, el resultado es solo exploratorio.

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Número de clústeres (k) | No existe un valor "correcto": compara métricas internas y la interpretabilidad temática [F1][F3] |
| Silueta | De −1 a 1; valores altos indican clústeres compactos y bien separados [F3] |
| Davies-Bouldin | Valores bajos indican mejor separación [F4] |
| Inicialización de K-means | Usar inicialización mejorada y varias repeticiones [F2][F5] |
| Escalado | Estandarizar variables antes de calcular distancias [F1] |

## Reglas duras
- **No** presentes clústeres como "clases temáticas" sin interpretarlos y etiquetarlos con evidencia.
- **No** reportes exactitud sin muestra de referencia independiente.
- **No** uses el mismo número de clases "por costumbre"; justifica con métricas y objetivo.
- **No** mezcles bandas con y sin escalar.
- Si el resultado cambia mucho entre ejecuciones, **avísalo** (inestabilidad por inicialización).

## Errores frecuentes
- Clústeres que representan **sombra, nube o iluminación** y no cobertura.
- Un clúster "mezcla" de clases distintas con firma similar.
- Demasiadas clases difíciles de interpretar o muy pocas que aglutinan todo.
- Clasificar con nubes sin enmascarar.
- No guardar el modelo/semilla y no poder repetir el resultado.

## Validación
- Firma espectral media de cada clúster con sentido físico.
- Coherencia visual con imagen de alta resolución o campo.
- Métricas internas reportadas y estabilidad en varias semillas.
- Con muestra independiente: matriz de errores si se etiquetó.

## Qué reportar al usuario
Variables y algoritmo, número de clústeres y por qué, tabla clúster → etiqueta propuesta, mapa, métricas internas y, si existe, exactitud; recomendación de pasar a supervisada si procede.

## Herramientas
Clustering en el motor de análisis de imagen disponible (`find_tool_for_task`) o en bibliotecas de aprendizaje automático [F2]; reporta el modelo y la semilla; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Richards, J. A. y Jia, X. (2013). Remote Sensing Digital Image Analysis, 5.ª ed. Springer. https://doi.org/10.1007/978-3-642-30062-2 — verificado: 2026-10-10 — tipo: libro
- [F2] scikit-learn (vigente). Clustering: K-means, mezcla gaussiana, jerárquico, métricas de evaluación. https://scikit-learn.org/stable/modules/clustering.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Rousseeuw, P. J. (1987). Silhouettes: A graphical aid to the interpretation and validation of cluster analysis. Journal of Computational and Applied Mathematics 20:53–65. https://doi.org/10.1016/0377-0427(87)90125-7 — verificado: 2026-10-10 — tipo: paper
- [F4] Davies, D. L. y Bouldin, D. W. (1979). A cluster separation measure. IEEE Transactions on Pattern Analysis and Machine Intelligence 1(2):224–227. https://doi.org/10.1109/TPAMI.1979.4766909 — verificado: 2026-10-10 — tipo: paper
- [F5] Lloyd, S. P. (1982). Least squares quantization in PCM. IEEE Transactions on Information Theory 28(2):129–137. https://doi.org/10.1109/TIT.1982.1056489 — verificado: 2026-10-10 — tipo: paper
