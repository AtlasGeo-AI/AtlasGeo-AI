---
name: gis-interpolacion-espacial
description: >
  Usar para generar una superficie continua a partir de mediciones puntuales (precipitación, temperatura, contaminación, ruido,
  salinidad, nivel freático, propiedades del suelo): elegir método (IDW, kriging, spline, vecino natural, regresión), validar
  con validación cruzada y no extrapolar. Activar cuando el usuario mencione: interpolar, interpolación, IDW, kriging,
  variograma, superficie de lluvia, mapa de isolíneas, isoyetas, mapa continuo desde estaciones, spline.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, geoestadistica]
---

# Interpolación espacial

## Cuándo usar
- Estimar una variable continua (lluvia, temperatura, concentración) en lugares sin medición a partir de puntos medidos.
- **No** para variables categóricas (usos del suelo) ni para elevaciones de un LiDAR denso (ver `lidar-terreno-dosel`).
- Si existen covariables que explican la variable (altitud para la temperatura), considera `ml-espacial-regresion-prediccion`.

## Antes de empezar
Necesitas: **puntos con valor** (cuántos, distribución, unidad, fecha), **extensión y resolución** de salida, **CRS proyectado**, y **para qué** se usará (mapa orientativo o insumo cuantitativo).
Verifica: número de puntos, duplicados en la misma ubicación, valores atípicos y si la variable es continua. Si hay muy pocos puntos (apenas una decena) **avisa de que la superficie será poco fiable**.

## Flujo recomendado
1. **Explorar los datos**: mapa de puntos, histograma, valores atípicos, tendencia con la altitud/latitud, agrupamiento de las muestras.
2. **Transformar** si la distribución es muy asimétrica (log) y revertir al final.
3. **Elegir el método** (tabla): determinista (IDW, spline, vecino natural) para exploración rápida; **geoestadístico (kriging)** cuando se necesita incertidumbre y hay suficientes datos para modelar la variación espacial [F1][F2].
4. **Kriging**: calcular el semivariograma empírico, ajustar un modelo (efecto pepita, meseta, rango), revisar anisotropía [F2].
5. **Validación cruzada** (dejar uno fuera o k-fold espacial): comparar RMSE y sesgo entre métodos y elegir el mejor, no el de apariencia más suave [F1].
6. **Limitar la extrapolación**: enmascarar zonas más lejos del rango de influencia de los datos o fuera del casco convexo.
7. **Generar** la superficie y, si el método lo permite, el mapa de incertidumbre (varianza del kriging).

## Parámetros y criterios
| Método | Cuándo | Advertencias |
|---|---|---|
| IDW | Exploración rápida, muchos puntos bien distribuidos | El exponente de la distancia controla la suavidad; produce "ojos de buey" alrededor de los puntos; no da incertidumbre [F1] |
| Vecino natural | Datos irregulares, superficie localmente suave | No extrapola más allá del casco convexo [F1] |
| Spline | Superficies suaves (nivel freático, relieve) | Puede sobrepasar los valores observados; sensible a atípicos; los splines regularizados con tensión suavizan ese efecto [F1][F3] |
| Kriging ordinario | Necesidad de incertidumbre, datos suficientes, estacionariedad razonable | Exige modelar el variograma; con pocos pares se ajusta mal (criterio práctico: unas cien o más observaciones para estimar un variograma estable [F2]) |
| Regresión + kriging de residuos | Hay covariables (altitud, distancia a la costa) | Las covariables deben existir en toda el área [F2] |

## Reglas duras
- **No** interpoles variables categóricas ni conteos por unidad de área sin normalizar.
- **No** entregues solo el mapa: acompáñalo del RMSE de validación cruzada y de la densidad de datos.
- **No** extrapoles fuera del área de influencia de los datos sin avisarlo.
- **No** compares dos métodos solo por su aspecto; usa la validación cruzada.
- Trabaja en un **CRS proyectado**, no en grados.

## Errores frecuentes
- Muestras agrupadas en un valle y extrapoladas a la montaña.
- Ignorar el efecto de la altitud en lluvia y temperatura.
- Usar el variograma por defecto sin revisarlo.
- Resolución de salida mucho más fina que la densidad de datos (falsa precisión).
- Mezclar fechas o instrumentos distintos en el mismo conjunto de puntos.

## Validación
- RMSE y sesgo de la validación cruzada reportados y comparados con la desviación típica de los datos (si el RMSE se acerca a ella, el modelo aporta poco).
- Los valores interpolados caen dentro de un rango físicamente posible.
- La superficie coincide con la intuición (patrón y gradientes) en un recorrido de comprobación.

## Qué reportar al usuario
Método y parámetros, número de puntos, RMSE/sesgo por validación cruzada, zonas poco fiables (lejos de datos) y mapa de incertidumbre si existe.

## Herramientas
Algoritmos de interpolación del motor de geoproceso o bibliotecas de geoestadística; localízalos con `find_tool_for_task`. Salidas como raster en carpeta nueva con CRS declarado.

## Fuentes
- [F1] Li, J. y Heap, A. D. (2011). A review of comparative studies of spatial interpolation methods in environmental sciences: Performance and impact factors. Ecological Informatics 6(3–4):228–241. https://doi.org/10.1016/j.ecoinf.2010.12.003 — verificado: 2026-10-10 — tipo: paper
- [F2] Webster, R. y Oliver, M. A. (2007). Geostatistics for Environmental Scientists, 2.ª ed. Wiley. https://doi.org/10.1002/9780470517277 — verificado: 2026-10-10 — tipo: libro
- [F3] GRASS GIS (vigente). v.surf.rst: interpolación por splines regularizados con tensión. https://grass.osgeo.org/grass-stable/manuals/v.surf.rst.html — verificado: 2026-10-10 — tipo: doc-oficial
