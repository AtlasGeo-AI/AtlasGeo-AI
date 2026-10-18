---
name: terreno-volumenes-diferencias-mdt
description: >
  Usar para calcular volúmenes (corte y relleno, acopios, excavaciones, embalses) y cambios de elevación entre dos modelos
  digitales (DoD) con su incertidumbre. Activar cuando el usuario mencione: volumen, corte y relleno, cubicación, acopio,
  excavación, movimiento de tierras, diferencia de MDT, DoD, erosión, sedimentación, balance sedimentario, cambio topográfico,
  hundimiento.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [terreno, ingenieria, geomorfologia]
---

# Volúmenes y diferencias entre modelos de elevación

## Cuándo usar
- Cuantificar el material movido, acopiado o excavado.
- Comparar dos fechas de una superficie (levantamientos con dron o LiDAR) para erosión/sedimentación o deslizamientos.
- Obtener volumen sobre/bajo un plano de referencia (embalse, cubeta).

## Antes de empezar
Necesitas: **dos superficies** (o una superficie y un plano de referencia), del **mismo tipo** (MDT con MDT o MDS con MDS), **CRS proyectado idéntico** y misma unidad vertical, **resolución** compatible, **área de interés** (polígono de
la zona de trabajo) y **exactitud vertical** de cada una (según el estándar de exactitud posicional vigente [F2]). Si el usuario quiere "el volumen del acopio" sin superficie base, **pregunta cómo definirla** (terreno perimetral interpolado, plano, levantamiento previo): el resultado depende enteramente de ella.

## Flujo recomendado
1. **Verificar compatibilidad**: CRS horizontal y vertical idénticos, misma rejilla (alinear y remuestrear si no) (`raster-mosaico-recorte-remuestreo`).
2. **Comprobar el registro**: en **zonas estables** (sin cambio esperado), la diferencia debe ser cercana a cero; si hay un sesgo o inclinación, corregir o declarar [F1].
3. **Calcular la diferencia** ΔZ = Z₂ − Z₁ (positivo = acreción o relleno; negativo = pérdida o corte).
4. **Estimar la incertidumbre**: combinar los errores verticales de ambas superficies y establecer un **umbral de detección** (nivel de confianza); descartar o marcar los cambios menores [F1].
5. **Integrar el volumen**: suma de ΔZ × área de celda, por separado para ganancia y pérdida, y neto.
6. **Delimitar** con polígonos de la zona de trabajo; reportar el volumen con su incertidumbre.
7. **Validar** con una medición independiente o con un volumen conocido.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Umbral de detección (a 95 %) | t × √(σ₁² + σ₂²), con t ≈ 1.96 y σ el error vertical de cada superficie [F1] |
| Volumen | Σ(ΔZ × área de celda) por zona; reportar ganancia, pérdida y neto [F1] |
| Superficies | MDT con MDT o MDS con MDS; mezclar tipos inventa cambios (vegetación, estructuras) |
| Incertidumbre del volumen | Proporcional al área y al error vertical combinado [F1] |

## Reglas duras
- **Nunca** calcules volúmenes con un modelo de elevación global gratuito (resolución de decenas de metros y error vertical de varios metros [F4]): exige LiDAR o fotogrametría con puntos de control.
- **Nunca** reportes un volumen sin su **incertidumbre** o al menos el error vertical de los datos.
- **Nunca** restes superficies de tipo distinto (MDS − MDT) como si fuese cambio de terreno.
- **Nunca** mezcles CRS o datum vertical.
- **No** reportes cambios menores que el umbral de detección como reales.
- Declara la **superficie base** elegida.

## Errores frecuentes
- Desplazamiento horizontal entre fechas que crea cambios falsos en bordes y taludes.
- Sesgo vertical sistemático (geoide/altura elipsoidal) que se confunde con relleno.
- Vegetación cambiando entre fechas contada como volumen.
- Celdas con NoData tratadas como cero.
- Unidades verticales mezcladas.

## Validación
- Zonas estables con diferencia cercana a cero (media y desviación reportadas).
- Mapa de cambios coherente con lo observado en campo/ortofoto.
- Volumen comparado con una medición de referencia (topografía clásica) si existe.

## Qué reportar al usuario
Superficies y fechas, superficie base, error vertical y umbral de detección, volúmenes (ganancia, pérdida, neto) con unidad (m³) e incertidumbre, mapa de diferencias y limitaciones.

## Herramientas
Diferencia con álgebra raster (`raster-algebra-reclasificacion-zonales`); superficies con `generate_dem` (LiDAR) o desde fotogrametría (`fotogrametria-procesamiento`); estadísticas zonales para volumen por polígono; la resta de rasters se hace con álgebra de mapas [F3].

## Fuentes
- [F1] Wheaton, J. M., Brasington, J., Darby, S. E. y Sear, D. A. (2010). Accounting for uncertainty in DEMs from repeat topographic surveys: improved sediment budgets. Earth Surface Processes and Landforms 35(2):136–156. https://doi.org/10.1002/esp.1886 — verificado: 2026-10-10 — tipo: paper
- [F2] ASPRS (2023). Positional Accuracy Standards for Digital Geospatial Data, Edition 2: exactitud vertical y evaluación. https://publicdocuments.asprs.org/PositionalAccuracyStd-Ed2-V1 — verificado: 2026-10-10 — tipo: estandar
- [F4] Farr, T. G. et al. (2007). The Shuttle Radar Topography Mission. Reviews of Geophysics 45:RG2004. https://doi.org/10.1029/2005RG000183 — verificado: 2026-10-10 — tipo: paper
- [F3] GDAL (vigente). gdal_calc: operaciones entre rasters para diferencias de superficies. https://gdal.org/en/stable/programs/gdal_calc.html — verificado: 2026-10-10 — tipo: doc-oficial
