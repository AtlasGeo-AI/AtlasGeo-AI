---
name: gis-estadistica-espacial
description: >
  Usar para detectar y cuantificar patrones espaciales: autocorrelación (Moran), puntos calientes y fríos (Getis-Ord Gi*), clústeres
  y valores atípicos locales (LISA), densidad de puntos (kernel) y agrupamiento de puntos (DBSCAN). Activar cuando el usuario
  mencione: autocorrelación, Moran, hot spot, punto caliente, clúster, agrupamiento, densidad de kernel, concentración,
  patrón espacial, ¿está agrupado o disperso?, delitos, casos de enfermedad, incidencias.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, estadistica-espacial]
---

# Estadística espacial: patrones, puntos calientes y densidad

## Cuándo usar
- Saber si un fenómeno está **agrupado, disperso o aleatorio**, y **dónde** se concentra.
- Detectar zonas con valores significativamente altos o bajos, o puntos atípicos rodeados de valores contrarios.
- Producir una superficie de densidad a partir de eventos puntuales.

## Antes de empezar
Define: **unidad de análisis** (puntos, polígonos), **variable** (conteo, tasa, valor medido), **escala** del fenómeno y **CRS proyectado**. Si la variable es un conteo por zona, necesitas la **población o área
de base** para trabajar con **tasas**, no conteos brutos. Si el usuario no sabe qué definición de "vecino" usar, empieza con vecinos por contigüidad (polígonos) o k vecinos más cercanos (puntos) y compara la sensibilidad.

## Flujo recomendado
1. **Normalizar**: convertir conteos en tasas o densidades; si las poblaciones son pequeñas, suavizar (bayesiano empírico) para evitar tasas extremas por azar.
2. **Definir los pesos espaciales** (vecindad) y comprobar que ninguna unidad queda aislada.
3. **Autocorrelación global (I de Moran)**: valor del índice y su significancia por permutaciones [F1].
4. **Autocorrelación local**: LISA (alto-alto, bajo-bajo, alto-bajo, bajo-alto) o Getis-Ord Gi* (z-score) [F2][F3].
5. **Corregir comparaciones múltiples** (por ejemplo, tasa de falso descubrimiento) antes de declarar zonas "significativas" [F4].
6. **Densidad de kernel** para eventos puntuales: elegir ancho de banda con criterio y reportarlo.
7. **Agrupamiento de puntos con DBSCAN** si se quieren clústeres explícitos, con parámetros justificados [F5].
8. **Mapear** con clases claras (significativo/no significativo) y reportar parámetros.

## Parámetros y criterios
| Estadístico | Interpretación | Notas |
|---|---|---|
| I de Moran global | Positivo: valores similares agrupados; cercano a cero: aleatorio; negativo: dispersión alternada [F1] | Depende de la matriz de pesos |
| Gi* (z-score) | z > 1.96 (95 %) punto caliente; z < −1.96 punto frío; con 1.65 y 2.58 para 90 % y 99 % [F3] | Aplicar corrección por pruebas múltiples [F4] |
| LISA | Clústeres alto-alto/bajo-bajo y atípicos alto-bajo/bajo-alto [F2] | Resultado local, no confirmatorio |
| DBSCAN | `eps` (radio) y `min_samples` definen densidad; ruido = −1 [F5] | Elegir `eps` con el gráfico de k-distancias |
| Kernel | El ancho de banda domina la forma; mayor ancho, más suave | Documentar su valor (criterio práctico) |

## Reglas duras
- **No** mapees conteos brutos como "riesgo": normaliza por población o área.
- **No** declares "punto caliente" sin significancia estadística ni corrección por pruebas múltiples [F4].
- **No** cambies el esquema de vecindad hasta obtener el resultado deseado; fija y justifica antes.
- **Reconoce el efecto del tamaño y la forma de las unidades** (problema de la unidad de área modificable): el patrón puede cambiar al agregar de otra manera [F6].
- Para puntos, trabaja en **metros proyectados**.

## Errores frecuentes
- Zonas aisladas (islas) sin vecinos que rompen los pesos.
- Confundir densidad de población con densidad del evento (el "mapa de población" disfrazado).
- Elegir un ancho de banda enorme y concluir que "hay un solo clúster".
- Interpretar un LISA como causal.
- Efectos de borde: los límites del área de estudio sesgan las densidades.

## Validación
- Sensibilidad: repetir con otra definición de vecindad o ancho de banda y comprobar que las conclusiones principales se mantienen.
- Zonas calientes coinciden con una inspección visual de los datos de entrada.
- Los resultados se reportan con estadístico, valor p y corrección usada.

## Qué reportar al usuario
Estadístico global, tipos y número de zonas significativas, método de vecindad o ancho de banda, corrección por pruebas múltiples, mapa y limitaciones (tamaño de unidad, efectos de borde).

## Herramientas
Estadística espacial en bibliotecas especializadas o en el motor de geoproceso (`find_tool_for_task`); para clústeres de puntos, también disponible en la base de datos espacial (`cluster_points_dbscan`).

## Fuentes
- [F1] Moran, P. A. P. (1950). Notes on continuous stochastic phenomena. Biometrika 37(1–2):17–23. https://doi.org/10.1093/biomet/37.1-2.17 — verificado: 2026-10-10 — tipo: paper
- [F2] Anselin, L. (1995). Local Indicators of Spatial Association—LISA. Geographical Analysis 27(2):93–115. https://doi.org/10.1111/j.1538-4632.1995.tb00338.x — verificado: 2026-10-10 — tipo: paper
- [F3] Getis, A. y Ord, J. K. (1992). The Analysis of Spatial Association by Use of Distance Statistics. Geographical Analysis 24(3):189–206. https://doi.org/10.1111/j.1538-4632.1992.tb00261.x — verificado: 2026-10-10 — tipo: paper
- [F4] Benjamini, Y. y Hochberg, Y. (1995). Controlling the False Discovery Rate. Journal of the Royal Statistical Society B 57(1):289–300. https://doi.org/10.1111/j.2517-6161.1995.tb02031.x — verificado: 2026-10-10 — tipo: paper
- [F5] scikit-learn (vigente). DBSCAN: parámetros eps y min_samples. https://scikit-learn.org/stable/modules/generated/sklearn.cluster.DBSCAN.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F6] Fotheringham, A. S. y Wong, D. W. S. (1991). The modifiable areal unit problem in multivariate statistical analysis. Environment and Planning A 23(7):1025–1044. https://doi.org/10.1068/a231025 — verificado: 2026-10-10 — tipo: paper
