---
name: gis-muestreo-espacial
description: >
  Usar para diseñar un muestreo espacial: cuántas muestras tomar y dónde (aleatorio, sistemático, estratificado, por conglomerados,
  hipercubo latino condicionado), para inventarios, trabajo de campo, calibración y validación de mapas. Activar cuando el usuario
  mencione: muestreo, puntos de muestreo, diseño de muestreo, tamaño de muestra, estratificado, cuántas parcelas, puntos de
  campo, puntos de verificación, validar un mapa, muestras de suelo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, calidad, campo]
---

# Muestreo espacial

## Cuándo usar
- Planificar un trabajo de campo (suelo, vegetación, calidad de agua, encuestas geográficas).
- Seleccionar puntos de referencia para evaluar la exactitud de un mapa (ver `ml-espacial-clasificacion-exactitud`).
- Elegir puntos de entrenamiento o de calibración.

## Antes de empezar
Aclara: **objetivo** (estimar una media/proporción, mapear, validar, detectar un cambio), **población** (el área exacta y su estratificación posible), **precisión deseada** (error aceptable y nivel de confianza),
**restricciones de acceso** (caminos, permisos, pendiente, seguridad) y **presupuesto**. Si el usuario no tiene estratos, propón uno con datos disponibles (cobertura, altitud, tipo de suelo).

## Flujo recomendado
1. **Definir la población y el marco de muestreo** (polígono, rejilla de unidades).
2. **Elegir el diseño** (tabla): debe permitir **probabilidades de inclusión conocidas** si se quieren estimaciones sin sesgo [F1][F2].
3. **Calcular el tamaño de muestra** con la fórmula de proporciones o de medias y la variabilidad esperada (usa la de un estudio previo o una prueba piloto).
4. **Asignar muestras a estratos**: proporcional al tamaño, o con un mínimo por clase para clases raras [F1].
5. **Generar los puntos** con semilla aleatoria registrada; mantener una **distancia mínima** entre puntos si hay autocorrelación.
6. **Tener sustitutos** para puntos inaccesibles, con regla predefinida (el más cercano del mismo estrato), no a conveniencia.
7. **Documentar** diseño, semilla, tamaño y reglas de sustitución.

## Parámetros y criterios
| Diseño | Cuándo | Observaciones |
|---|---|---|
| Aleatorio simple | Población homogénea, sin información previa | Puede dejar huecos o agrupar; ineficiente si hay clases raras [F1] |
| Sistemático (rejilla) | Cobertura espacial uniforme, mapeo | Riesgo si el patrón del terreno coincide con el paso de la rejilla [F1] |
| Estratificado | Hay estratos conocidos y clases raras | Permite precisión por estrato; es el estándar en evaluación de exactitud [F1][F2] |
| Por conglomerados | Costos de desplazamiento altos | Menor precisión por muestra; requiere ajustar el error [F1] |
| Hipercubo latino condicionado | Mapeo de suelos con covariables continuas | Cubre el espacio de las covariables [F3] |

**Tamaño para una proporción**: n ≈ z² · p · (1 − p) / e², con p = 0.5 si no se conoce (peor caso), z = 1.96 (95 %) y e el error absoluto (p. ej. 0.05 da unas 385 muestras) [F1].
**Evaluación de exactitud temática**: asigna al menos unas 50 muestras por clase como regla práctica, más para clases grandes o variables [F4].

## Reglas duras
- **No** elijas puntos "a conveniencia" y los analices como si fuesen aleatorios.
- **No** reutilices los puntos de entrenamiento como puntos de validación.
- **No** sustituyas puntos inaccesibles sin regla predefinida.
- **Registra la semilla** y el diseño para poder repetir.

## Errores frecuentes
- Muestrear solo cerca de caminos (sesgo de accesibilidad).
- Ignorar las clases raras (cero muestras en una clase de interés).
- Rejilla alineada con el patrón de siembra o de terrazas.
- Puntos tan juntos que son pseudorréplicas (autocorrelación).
- Tamaño de muestra "por costumbre" sin relación con la precisión buscada.

## Validación
- Todas las unidades de la población tenían probabilidad positiva de ser elegidas.
- Número de puntos por estrato igual al previsto; las sustituciones están documentadas.
- Precisión esperada calculada con el tamaño final.

## Qué reportar al usuario
Diseño y justificación, tamaño de muestra y precisión esperada, asignación por estrato, semilla, archivo de puntos con identificador y lista de sustitutos.

## Herramientas
Generación de puntos aleatorios, sistemáticos o estratificados con el geoproceso nativo (`find_tool_for_task`); cálculo del tamaño en un script validado con `validate_script`.

## Fuentes
- [F1] Brus, D. J. (2019). Sampling for digital soil mapping: A tutorial supported by R scripts. Geoderma 338:464–480. https://doi.org/10.1016/j.geoderma.2018.07.036 — verificado: 2026-10-10 — tipo: paper
- [F2] Stehman, S. V. (2009). Sampling designs for accuracy assessment of land cover. International Journal of Remote Sensing 30(20):5243–5272. https://doi.org/10.1080/01431160903131000 — verificado: 2026-10-10 — tipo: paper
- [F3] Minasny, B. y McBratney, A. B. (2006). A conditioned Latin hypercube method for sampling in the presence of ancillary information. Computers & Geosciences 32(9):1378–1388. https://doi.org/10.1016/j.cageo.2005.12.009 — verificado: 2026-10-10 — tipo: paper
- [F4] Congalton, R. G. y Green, K. (2019). Assessing the Accuracy of Remotely Sensed Data: Principles and Practices, 3.ª ed. CRC Press. https://doi.org/10.1201/9780429052729 — verificado: 2026-10-10 — tipo: libro
