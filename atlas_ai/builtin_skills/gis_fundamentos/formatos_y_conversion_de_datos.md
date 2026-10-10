---
name: gis-formatos-y-conversion-de-datos
description: >
  Usar para elegir, inspeccionar o convertir formatos de datos geoespaciales (Shapefile, GeoPackage, GeoJSON, GeoParquet, GeoTIFF,
  Cloud Optimized GeoTIFF, NetCDF, KML, CSV con coordenadas, CAD) sin perder atributos ni precisión. Activar cuando el usuario
  mencione: convertir, exportar, formato, shapefile, geopackage, geojson, kml, csv, COG, tiff, parquet, límite de 10 caracteres,
  archivo muy pesado, abrir datos que no cargan.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [gis-fundamentos, datos]
---

# Formatos y conversión de datos

## Cuándo usar
- Al recibir datos que no se pueden abrir, o que se abren con atributos truncados o geometrías raras.
- Al elegir el formato de entrega o de trabajo.
- Al convertir tablas con coordenadas (CSV/Excel) a capas, o al reducir el peso de rasters.

## Antes de empezar
Pregunta o determina: **para qué** se usará el archivo (análisis, intercambio, web, archivo histórico), **quién lo abrirá** (software/versión), **tamaño** aproximado,
si hay **atributos de texto largo, tildes, fechas, o más de 255 columnas**, y el **CRS**. Si el usuario no sabe, inspecciona el archivo y recomienda por la tabla de abajo.

## Flujo recomendado
1. **Inspeccionar** el origen: driver/formato, tipo de geometría, número de entidades, CRS, extensión, campos y tipos, codificación, NoData y tamaño de pixel (raster).
2. **Elegir el formato destino** con la tabla de criterios.
3. **Convertir sin transformar de más**: conservar el CRS salvo que haya que reproyectar (ver `gis-crs-datums-proyecciones`); fijar la codificación UTF-8 [F2].
4. **Para tablas con coordenadas**: confirmar qué columna es X (longitud/este) e Y (latitud/norte), el separador decimal y el CRS de las coordenadas **antes** de crear los puntos.
5. **Para rasters grandes**: crear con compresión y teselado; para uso en nube/web, producir un Cloud Optimized GeoTIFF con pirámides [F3].
6. **Comparar** origen y destino: mismo número de entidades, mismos campos, misma extensión y CRS.
7. Guardar la salida en carpeta nueva; no sobrescribir.

## Parámetros y criterios
| Formato | Úsalo para | Límites a vigilar |
|---|---|---|
| GeoPackage (.gpkg) | Formato **de trabajo y entrega por defecto** para vectores y rasters pequeños; un solo archivo, varias capas, sin límite de 10 caracteres [F1] | Algunos programas antiguos no lo abren |
| Shapefile (.shp) | Intercambio con sistemas heredados | Nombres de campo de hasta 10 caracteres, tamaño de .dbf de hasta 2 GB, un solo tipo de geometría, sin fechas con hora [F2] |
| GeoJSON | Web y APIs | Se espera en WGS 84 (EPSG:4326); sin índice espacial; pesa mucho con muchas entidades [F2] |
| GeoParquet | Grandes tablas vectoriales y analítica | Menos soporte en herramientas de escritorio [F4] |
| GeoTIFF | Raster general | Sin pirámides ni teselas es lento en mapas grandes [F3] |
| Cloud Optimized GeoTIFF | Raster para web/nube, lectura parcial por HTTP | Requiere teselas internas y vistas reducidas [F3] |
| NetCDF / Zarr | Cubos multidimensionales y series temporales | Verificar la georreferenciación (rejilla y CRS) [F5] |
| CSV con coordenadas | Intercambio simple de puntos | Sin CRS embebido: pregúntalo siempre |

## Reglas duras
- **No sobrescribas** el original; no "arregles" un archivo corrupto en el sitio.
- **No exportes a Shapefile** si hay nombres de campo largos, tildes críticas o más de un tipo de geometría sin avisar al usuario de la pérdida; ofrece GeoPackage.
- **No supongas el CRS** de un CSV ni de un archivo sin .prj.
- Si la conversión **cambia** el número de entidades o trunca campos, repórtalo; no lo ocultes.

## Errores frecuentes
- Campos truncados a 10 caracteres y renombrados con sufijos al exportar a Shapefile.
- Caracteres con tilde corruptos por codificación no UTF-8 en el .dbf.
- Coordenadas con coma decimal leídas como texto → capa vacía o puntos en (0,0).
- Fechas con hora convertidas a texto o perdidas.
- Un raster categórico comprimido con pérdida (JPEG) o remuestreado de forma bilineal.
- Perder el NoData: valores 0 o −9999 tratados como datos reales.
- Geometrías mixtas (punto y polígono) en una sola capa que el destino no admite.

## Validación
- Mismo número de entidades y mismos campos (nombre, tipo) en origen y destino, salvo los cambios declarados.
- Misma extensión y CRS; estadísticas básicas (mín., máx., media) de un raster iguales dentro de la tolerancia.
- El archivo se abre en una segunda herramienta.
- Las tildes y los campos de texto largos se ven completos.

## Qué reportar al usuario
Formato origen → destino, razones, qué se perdió o cambió (campos truncados, geometrías descartadas), tamaño final y ruta.

## Herramientas
Usa la utilidad de conversión nativa disponible (`find_tool_for_task`); GDAL/OGR cubre prácticamente todos los formatos, tanto vector como raster. Para bases de datos, la carga y
exportación se hacen con las herramientas de datos espaciales del gateway.

## Fuentes
- [F1] OGC (vigente). GeoPackage Encoding Standard: contenedor SQLite para vectores, rasters y atributos. https://www.ogc.org/standards/geopackage/ — verificado: 2026-10-10 — tipo: estandar
- [F2] GDAL/OGR (vigente). Driver Shapefile: límites de nombre de campo y tamaño, codificación. https://gdal.org/en/stable/drivers/vector/shapefile.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Cloud Optimized GeoTIFF (vigente). Definición y buenas prácticas de COG. https://cogeo.org/ — verificado: 2026-10-10 — tipo: guia
- [F4] GeoParquet (vigente). Especificación de geometrías en Apache Parquet. https://geoparquet.org/ — verificado: 2026-10-10 — tipo: estandar
- [F5] Xarray (vigente). Datos etiquetados multidimensionales (NetCDF/Zarr) y su uso con rejillas georreferenciadas. https://xarray.dev/ — verificado: 2026-10-10 — tipo: doc-oficial
