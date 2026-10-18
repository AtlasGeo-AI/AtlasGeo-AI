---
name: teledeteccion-gases-atmosfericos
description: >
  Usar para mapear y analizar gases atmosféricos con sensores satelitales (Sentinel-5P/TROPOMI): NO2, SO2, CO, CH4, O3,
  filtrado por calidad, promedios temporales, anomalías y fuentes puntuales. Activar cuando el usuario mencione: calidad del
  aire, NO2, dióxido de nitrógeno, SO2, metano, monóxido de carbono, Sentinel-5P, TROPOMI, contaminación atmosférica,
  columna troposférica, emisiones, concentración de gases.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, atmosfera, ambiente]
---

# Gases atmosféricos con Sentinel-5P

## Cuándo usar
- Ver patrones espaciales y tendencias de NO2, SO2, CO, CH4 u O3 en columna.
- Detectar fuentes (ciudades, industrias, incendios) y anomalías (por ejemplo, confinamientos).
- **No** es una medición de concentración al nivel del suelo: es **columna vertical** integrada en la atmósfera.

## Antes de empezar
Define: **gas** y producto, **área y periodo**, **objetivo** (patrón medio, anomalía, fuente puntual) y si necesita **concentración en superficie** (requiere estaciones de calidad del aire o modelos). Si el usuario pide
"concentración en µg/m³", **aclara** que el satélite entrega columnas y que la conversión requiere datos adicionales.

## Flujo recomendado
1. **Elegir producto** y nivel (nivel 2 por orbita o nivel 3 agregado) con su resolución espacial [F1].
2. **Filtrar por calidad** usando el campo de calidad del producto y su umbral recomendado; **enmascarar nubes** [F1].
3. **Convertir unidades** si hace falta (mol/m² a otras) y documentar.
4. **Agregar en el tiempo**: media/mediana en una ventana apropiada; los datos diarios tienen muchos huecos por nubes.
5. **Calcular anomalías** respecto a una línea base del mismo periodo del año.
6. **Detectar fuentes** comparando contra el fondo regional; considerar viento y vida media del gas.
7. **Validar** con estaciones terrestres o redes de medición cuando existan.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Medida | Columna vertical total o troposférica, no concentración superficial [F1] |
| Filtro de calidad | Usar el valor de calidad del producto; el corte lo da la guía del producto (0.75 es habitual para NO2) (criterio práctico) |
| Agregación | Promedio o mediana en ventanas semanales/mensuales para reducir huecos y ruido [F1] |
| Resolución espacial | Del orden de pocos kilómetros por píxel; no distingue calles [F1] |

## Reglas duras
- **Nunca** presentes columnas como concentración en superficie.
- **Nunca** omitas el filtro de calidad y de nubes.
- **No** compares periodos de distinta cobertura de nubes sin considerarlo.
- **No** atribuyas una fuente sin considerar viento y transporte.

## Errores frecuentes
- Comparar fechas con distinta cantidad de píxeles válidos.
- Interpretar valores negativos pequeños (ruido) como errores graves.
- Mezclar productos operacionales y reprocesados.
- Atribuir al satélite resolución de calle.

## Validación
- Contraste con estaciones de calidad del aire (correlación y sesgo).
- Patrones coherentes con fuentes conocidas.
- Comparación entre dos periodos de cobertura similar.

## Qué reportar al usuario
Producto y versión, filtros aplicados, periodo, agregación, unidades, mapas y anomalías, limitaciones (columna, nubes, resolución).

## Herramientas
`search_stac` y catálogos de datos de gases (documentación de la misión [F2] y del producto [F3]); recorte con `clip_raster`; estadísticas por zona en `raster-algebra-reclasificacion-zonales`; series con `teledeteccion-series-temporales-cambios`.

## Fuentes
- [F1] Veefkind, J. P. et al. (2012). TROPOMI on the ESA Sentinel-5 Precursor: A GMES mission for global observations of the atmospheric composition for climate, air quality and ozone layer applications. Remote Sensing of Environment 120:70–83. https://doi.org/10.1016/j.rse.2011.09.027 — verificado: 2026-10-10 — tipo: paper
- [F2] ESA / Copernicus (vigente). Sentinel-5P mission: productos y documentación. https://sentiwiki.copernicus.eu/web/s5p-mission — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Google Earth Engine (vigente). Sentinel-5P NO2 (OFFL L3): bandas, unidades y filtros. https://developers.google.com/earth-engine/datasets/catalog/COPERNICUS_S5P_OFFL_L3_NO2 — verificado: 2026-10-10 — tipo: doc-oficial
