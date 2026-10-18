---
name: teledeteccion-temperatura-superficial
description: >
  Usar para obtener y analizar temperatura de la superficie terrestre (LST) a partir de bandas térmicas (Landsat 8/9, ECOSTRESS,
  MODIS): producto de superficie, conversión de radiancia a temperatura, corrección por emisividad, islas de calor urbano
  y anomalías. Activar cuando el usuario mencione: temperatura superficial, LST, térmico, banda 10, isla de calor, calor urbano,
  emisividad, anomalía térmica, temperatura de brillo, estrés térmico.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, termico, urbano]
---

# Temperatura de la superficie terrestre (LST)

## Cuándo usar
- Mapear temperatura superficial en ciudades, cultivos, minas, glaciares o volcanes.
- Comparar zonas urbanas y rurales (isla de calor) o fechas.
- **No** es la temperatura del aire: no la presentes como tal.

## Antes de empezar
Necesitas: **producto o banda térmica** (Landsat Collection 2 Surface Temperature u otras), **fecha y hora de la adquisición**, **máscara de nubes**, **cobertura** (para emisividad) y
**objetivo** (absoluto o comparativo). Pregunta si necesita valores absolutos o solo patrones relativos; para absolutos con exactitud, exige calibración. Si existe el producto de **temperatura de superficie** oficial, **úsalo** antes de derivar uno propio.

## Flujo recomendado
1. **Usar el producto oficial** de temperatura de superficie si existe para el sensor y la fecha; si no, derivar desde la banda térmica.
2. **Convertir DN a radiancia y a temperatura de brillo** con las constantes del metadato (K1, K2) [F1].
3. **Corregir la emisividad** de la superficie (cobertura vegetal, suelo, agua, urbano) con un método documentado (p. ej. a partir de NDVI) [F2][F3].
4. **Corregir la atmósfera** (canal único, ventana dividida o producto con modelo atmosférico) [F2][F3].
5. **Convertir** unidades (kelvin → °C = K − 273.15) y **enmascarar** nubes y sombras.
6. **Analizar**: estadísticos por zona, anomalías respecto a una referencia, comparación por cobertura.
7. **Validar** con estaciones o mediciones in situ si hay, e informar la incertidumbre.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Escala del producto de superficie Landsat C2 | ST (K) = DN × 0.00341802 + 149.0 [F4] |
| Resolución térmica Landsat 8/9 | Banda térmica captada a 100 m y remuestreada a 30 m en los productos [F4] |
| Banda térmica a preferir en Landsat 8/9 | Usar la banda 10 (menos afectada por la luz parásita); evitar métodos que usen la 11 sin precaución [F4] |
| Hora de adquisición | Paso diurno de media mañana: no es el máximo diario ni la temperatura nocturna [F4] |
| Métodos de recuperación | Canal único (una banda), ventana dividida (dos bandas) con precisión comparable según las condiciones [F2][F3] |

## Reglas duras
- **No** presentes LST como temperatura del aire ni como temperatura "máxima del día".
- **No** compares valores absolutos entre sensores o productos sin considerar emisividad y calibración.
- **No** calcules LST en píxeles con nubes o sombras.
- **No** ignores la resolución: a 100 m no se ven edificios ni calles individuales.
- Reporta siempre la **incertidumbre** o al menos las limitaciones del método.

## Errores frecuentes
- Aplicar la escala de reflectancia a la banda térmica (o viceversa).
- Emisividad constante para todo el territorio (error alto en agua, urbano y suelo desnudo).
- Interpretar diferencias de 1–2 K como reales sin considerar la incertidumbre.
- Comparar fechas de distinta estación y llamar al resultado "tendencia".
- Mezclar grados Celsius y kelvin en estadísticas.

## Validación
- Agua profunda y superficies conocidas dan temperaturas plausibles.
- Contraste con estaciones o sensores de referencia a la misma hora (indica diferencia).
- Rango de valores plausible para la zona y estación.

## Qué reportar al usuario
Producto o método, fecha y hora, unidades, estadísticas por zona, comparaciones (referencia rural/urbana), incertidumbre y limitaciones.

## Herramientas
Cálculo con álgebra raster (`raster-algebra-reclasificacion-zonales`) sobre el producto térmico; descarga recortada con `download_assets`; estadísticas por zona en el geoproceso nativo.

## Fuentes
- [F1] USGS (vigente). Uso de productos Landsat Level-1: conversión de DN a radiancia y a temperatura de brillo con las constantes K1 y K2 del metadato. https://www.usgs.gov/landsat-missions/using-usgs-landsat-level-1-data-product — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Jiménez-Muñoz, J. C. et al. (2014). Land surface temperature retrieval methods from Landsat-8 thermal infrared sensor data. IEEE Geoscience and Remote Sensing Letters 11(10):1840–1843. https://doi.org/10.1109/LGRS.2014.2312032 — verificado: 2026-10-10 — tipo: paper
- [F3] Sobrino, J. A., Jiménez-Muñoz, J. C. y Paolini, L. (2004). Land surface temperature retrieval from LANDSAT TM 5. Remote Sensing of Environment 90(4):434–440. https://doi.org/10.1016/j.rse.2004.02.003 — verificado: 2026-10-10 — tipo: paper
- [F4] USGS (vigente). Landsat Collection 2 Surface Temperature: escala, resolución y recomendaciones de uso. https://www.usgs.gov/landsat-missions/landsat-collection-2-surface-temperature — verificado: 2026-10-10 — tipo: doc-oficial
