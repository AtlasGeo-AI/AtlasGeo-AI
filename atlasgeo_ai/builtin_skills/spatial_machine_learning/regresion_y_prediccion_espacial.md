---
name: ml-espacial-regresion-prediccion
description: >
  Usar para predecir una variable continua o un conteo en el espacio con aprendizaje automático o regresión (biomasa, altura de
  dosel, humedad del suelo, precio, concentración, probabilidad de presencia): selección de predictores, validación espacial,
  incertidumbre y área de aplicabilidad. Activar cuando el usuario mencione: regresión, predecir, modelo predictivo,
  biomasa, mapa de una variable continua, probabilidad de ocurrencia, random forest regresión, modelo de distribución,
  covariables, extrapolación, validación espacial.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [ml-espacial, geoestadistica]
---

# Regresión y predicción espacial

## Cuándo usar
- Mapear una variable **medida en puntos o parcelas** a toda un área usando covariables (imágenes, relieve, clima).
- Estimar probabilidad de ocurrencia (presencia/ausencia) o conteos.
- Para categorías, `ml-espacial-clasificacion-exactitud`; para interpolación solo con coordenadas, `gis-interpolacion-espacial`.

## Antes de empezar
Debes tener: **variable respuesta** con unidades y calidad conocida, **ubicaciones** de las observaciones (con su precisión), **covariables** disponibles en toda el área, **área y fecha de aplicación**, y **uso del
resultado**. Pregunta cuántas observaciones existen y cómo se distribuyen. Si hay muy pocas (decenas) o están agrupadas, **avisa de que el modelo será poco fiable fuera del entorno de las muestras**.

## Flujo recomendado
1. **Explorar**: distribución de la respuesta, valores atípicos, relación con covariables, correlación espacial de la respuesta.
2. **Construir covariables** relevantes y comparables (misma resolución y CRS), controlar la colinealidad.
3. **Elegir el modelo**: lineal o aditivo (interpretable), árboles/random forest (robusto, no lineal), geoestadístico con covariables (regresión-kriging) si hay autocorrelación en los residuos [F1][F2].
4. **Validar con partición espacial** (por bloques o dejando fuera regiones), no con partición aleatoria de puntos vecinos [F3].
5. **Cuantificar la incertidumbre**: intervalos de predicción, validación cruzada por bloques y mapa de incertidumbre.
6. **Calcular el área de aplicabilidad**: marcar las zonas donde las covariables están fuera del rango de entrenamiento [F4].
7. **Interpretar** con cautela (importancia de variables no implica causalidad) y **documentar** el modelo.

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Métricas de error | RMSE y sesgo en las unidades de la variable; R² como complemento, no como único criterio [F1] |
| Validación | Partición espacial o cruzada por bloques; la partición aleatoria es optimista con datos autocorrelacionados [F3] |
| Predicción fuera de rango | Marcar con el área de aplicabilidad; no extrapolar [F4] |
| Autocorrelación residual | Revisar el índice de Moran de los residuos; si es alta, incorporar el término espacial [F1] |

## Reglas duras
- **No** reportes R² de entrenamiento como desempeño; usa validación espacial.
- **No** predigas fuera del área de aplicabilidad sin advertirlo [F4].
- **No** interpretes la importancia de variables como relación causal.
- **No** mezcles observaciones de fechas o instrumentos distintos sin considerarlo.
- **No** entregues un mapa sin su mapa de incertidumbre o, al menos, el RMSE de validación.

## Errores frecuentes
- Fuga de información: covariables derivadas de la propia respuesta o del periodo de validación.
- Observaciones agrupadas que sobreponderan una zona.
- Predicción en zonas con covariables nunca vistas (otro bioma).
- Ignorar la escala: parcela de campo frente a píxel de 30 m.
- Variables altamente correlacionadas que inestabilizan coeficientes.

## Validación
- RMSE y sesgo por validación espacial con mapa de residuos sin patrón espacial fuerte.
- Gráfico predicho-observado sin tendencia sistemática.
- Mapa de aplicabilidad y de incertidumbre incluidos.
- Revisión de valores físicamente imposibles (negativos, mayores que el máximo posible).

## Qué reportar al usuario
Variable y unidades, predictores, modelo, métricas con validación espacial, mapa de predicción e incertidumbre, zonas fuera del área de aplicabilidad y limitaciones del uso.

## Herramientas
Modelado con bibliotecas de aprendizaje automático o geoestadística (`validate_script` para ejecutar un script validado); alineación de covariables con `raster-mosaico-recorte-remuestreo`; muestreo con `gis-muestreo-espacial`.

## Fuentes
- [F1] Hengl, T., Heuvelink, G. B. M. y Rossiter, D. G. (2007). About regression-kriging: from equations to case studies. Computers & Geosciences 33(10):1301–1315. https://doi.org/10.1016/j.cageo.2007.05.001 — verificado: 2026-10-10 — tipo: paper
- [F2] Breiman, L. (2001). Random Forests. Machine Learning 45:5–32. https://doi.org/10.1023/A:1010933404324 — verificado: 2026-10-10 — tipo: paper
- [F3] Roberts, D. R. et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. Ecography 40(8):913–929. https://doi.org/10.1111/ecog.02881 — verificado: 2026-10-10 — tipo: paper
- [F4] Meyer, H. y Pebesma, E. (2021). Predicting into unknown space? Estimating the area of applicability of spatial prediction models. Methods in Ecology and Evolution 12:1620–1633. https://arxiv.org/abs/2005.07939 — verificado: 2026-10-10 — tipo: paper
