---
name: gis-datos-climaticos-netcdf
description: >
  Usar para trabajar con datos climáticos y ambientales en rejillas multidimensionales (NetCDF, Zarr): precipitación,
  temperatura, reanálisis, series mensuales, anomalías y agregaciones espaciales o temporales, con unidades, calendarios y
  longitudes correctos. Activar cuando el usuario mencione: NetCDF, ERA5, CHIRPS, precipitación, temperatura, reanálisis,
  clima, anomalía, climatología, serie climática, rejilla, cubo de datos, normal climática.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [clima, datos, gis-fundamentos]
---

# Datos climáticos en rejillas (NetCDF/Zarr)

## Cuándo usar
- Extraer series de precipitación o temperatura para un área o puntos.
- Calcular medias, acumulados, anomalías o climatologías.
- Preparar variables climáticas como covariables de un modelo (`ml-espacial-regresion-prediccion`).

## Antes de empezar
Aclara: **variable y unidades**, **fuente** (reanálisis, producto satelital, estación interpolada) y su **resolución espacial y temporal**, **periodo**, **área o puntos** y **el estadístico** buscado (suma, media, anomalía).
Pregunta qué **línea base** quiere para anomalías (periodo de referencia). Si el usuario no la define, **propón el periodo estándar de 30 años** y avisa de la elección [F2].

## Flujo recomendado
1. **Inspeccionar** el archivo: dimensiones (tiempo, latitud, longitud, niveles), variables, unidades, calendario, `_FillValue`, factor de escala y desplazamiento [F1].
2. **Normalizar coordenadas**: longitud en −180 a 180 o 0 a 360 según el caso; orden de latitud; CRS geográfico declarado.
3. **Aplicar escala y desplazamiento** y convertir unidades (K a °C; m a mm; flujos por segundo a acumulados).
4. **Recortar** al área de interés con margen.
5. **Agregar en el tiempo** con la operación correcta: **suma** para precipitación acumulada, **media** para temperatura; respetar el calendario y la zona horaria.
6. **Agregar en el espacio** con **ponderación por área** (coseno de la latitud) en rejillas geográficas.
7. **Calcular anomalías** respecto a la climatología del mismo mes o día del año de la línea base.
8. **Validar** con estaciones o con otra fuente; reportar sesgos conocidos del producto.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Convenciones | Los atributos de unidades, ejes y calendario siguen las convenciones CF [F1] |
| Normal climática | Referencia de 30 años según las guías de la OMM [F2] |
| Reanálisis | Útiles para cobertura continua; no equivalen a mediciones [F3] |
| Precipitación satelital/mixta | Combinan satélite y estaciones; revisar su validez regional [F4] |
| Agregación espacial | Ponderar por el área de celda (cos lat) en rejillas lat/lon [F1] |

## Reglas duras
- **Nunca** promedies precipitación acumulada como si fuese una tasa ni sumes temperaturas.
- **Nunca** ignores el factor de escala, el offset y el valor de relleno.
- **Nunca** mezcles calendarios (360 días, noleap) sin convertir.
- **Nunca** presentes un reanálisis como medición observacional.
- **Declara** la fuente, versión y resolución en todo producto.

## Errores frecuentes
- Longitudes 0–360 comparadas con −180–180: el recorte sale vacío.
- Unidades en kelvin o en metros presentadas como °C o mm.
- Medias no ponderadas en latitudes altas.
- Zona horaria UTC interpretada como local en acumulados diarios.
- Climatología de periodos desiguales entre variables.

## Validación
- Series puntuales comparadas con estaciones cercanas (correlación y sesgo).
- Rango físico plausible (precipitación no negativa).
- Totales anuales coherentes con valores conocidos de la zona.

## Qué reportar al usuario
Fuente y versión, variable y unidades, periodo, método de agregación, línea base de anomalías, validación y limitaciones.

## Herramientas
Lectura y operación con bibliotecas de rejillas multidimensionales (xarray) en scripts validados (`validate_script`); salida a GeoTIFF/CSV con `gis-formatos-y-conversion-de-datos`; estadísticas por zona en `raster-algebra-reclasificacion-zonales`.

## Fuentes
- [F1] CF Conventions (vigente). Climate and Forecast Metadata Conventions: unidades, ejes, calendarios y atributos. https://cfconventions.org/ — verificado: 2026-10-10 — tipo: estandar
- [F2] OMM (2017). Guidelines on the Calculation of Climate Normals (WMO-No. 1203). https://library.wmo.int/idurl/4/55797 — verificado: 2026-10-10 — tipo: estandar
- [F3] Hersbach, H. et al. (2020). The ERA5 global reanalysis. Quarterly Journal of the Royal Meteorological Society 146:1999–2049. https://doi.org/10.1002/qj.3803 — verificado: 2026-10-10 — tipo: paper
- [F4] Funk, C. et al. (2015). The climate hazards infrared precipitation with stations—a new environmental record for monitoring extremes. Scientific Data 2:150066. https://doi.org/10.1038/sdata.2015.66 — verificado: 2026-10-10 — tipo: paper
