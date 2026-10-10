---
name: raster-mosaico-recorte-remuestreo
description: >
  Usar para preparar rasters antes de analizarlos: unir escenas (mosaico), recortar a un área de interés, reproyectar,
  remuestrear a otra resolución y alinear la rejilla de varias capas. Activar cuando el usuario mencione: mosaico, unir
  imágenes, recortar raster, cortar por polígono, remuestrear, cambiar resolución, alinear, reproyectar un raster, costuras,
  tamaño de píxel, pirámides, diferentes extensiones.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [raster, gis-fundamentos, teledeteccion]
---

# Mosaico, recorte, reproyección y remuestreo de rasters

## Cuándo usar
- Combinar escenas contiguas o solapadas en una sola capa.
- Recortar al área de estudio para reducir tamaño y tiempo.
- Llevar varias capas a la misma rejilla antes de operar entre ellas (ver `raster-algebra-reclasificacion-zonales`).

## Antes de empezar
Para cada raster: **CRS, tamaño de píxel, extensión, tipo de dato, NoData, bandas y fecha**; y el **tipo de contenido** (continuo: reflectancia, elevación; categórico: clases; datos de recuento).
Define el **CRS y la resolución objetivo** (suelen ser los de la capa base o la de mayor importancia analítica). Si el usuario no la indica, usa la de la capa con mayor detalle **solo si el análisis lo requiere**; si no,
la más gruesa evita falsa precisión [F1].

## Flujo recomendado
1. **Inventario** de insumos: listar CRS y resolución; detectar diferencias.
2. **Elegir CRS, resolución y origen de la rejilla** objetivo (alineación de píxeles al mismo origen para que coincidan).
3. **Seleccionar el método de remuestreo** según el contenido (tabla).
4. **Reproyectar/remuestrear una sola vez** (cada remuestreo degrada el dato): combina reproyección y cambio de resolución en un paso [F1].
5. **Mosaicar**: definir el orden de prioridad en los solapes, igualar tipo de dato y NoData; considerar una vista virtual (VRT) para no duplicar datos [F2].
6. **Recortar** por polígono (máscara) o por caja; conservar NoData fuera del polígono y recortar a la extensión del polígono.
7. **Crear pirámides/teselas** si el raster se usará en visualización [F3].
8. **Verificar**: extensión, resolución, CRS, valores y costuras.

## Parámetros y criterios
| Contenido | Método de remuestreo |
|---|---|
| Categórico (clases, máscaras) | Vecino más cercano (nunca interpolación) [F1] |
| Continuo al **suavizar/reducir** (fino → grueso) | Promedio, o bilineal/cúbico según el caso [F1] |
| Continuo al **ampliar** (grueso → fino) | Bilineal o cúbico (no añade información) [F1] |
| Valores de conteo o de densidad | Suma, o promedio con ajuste de área |

**Mosaicos**: en los solapes, elige explícitamente la regla (el primero, el último, el de menor nubosidad, el promedio); las costuras visibles suelen deberse a fechas o correcciones distintas, no al mosaico.

## Reglas duras
- **Nunca** uses interpolación en rasters categóricos.
- **No** "mejores" la resolución remuestreando a un píxel menor: no añade detalle.
- **No** mosaiques sin igualar CRS, tipo de dato y NoData.
- **No** recortes sobreescribiendo el original.
- Si las capas no tienen el mismo origen de rejilla, **alinéalas** antes de operar entre ellas.

## Errores frecuentes
- Píxeles medio desplazados por una rejilla no alineada.
- Bandas negras (valor 0) interpretadas como datos tras el mosaico.
- Costuras por mosaicar escenas de fechas o líneas base distintas.
- Remuestrear dos veces (reproyectar y luego cambiar resolución) y degradar el dato.
- Recortar con un polígono en otro CRS: salida vacía o desplazada.

## Validación
- Extensión, resolución y CRS iguales a los esperados.
- Estadísticas (mín., máx., media) del recorte consistentes con el original en la misma zona.
- Sin costuras ni huecos en el mosaico a escala de trabajo (revisión visual).
- El NoData es coherente y está declarado.

## Qué reportar al usuario
Rejilla final (CRS, resolución, extensión), métodos de remuestreo usados y por qué, regla de solape, tamaño del archivo y ruta.

## Herramientas
Reproyección/remuestreo, mosaico y recorte con el geoproceso nativo o con GDAL (`gdalwarp`, `gdalbuildvrt`) [F1][F2]. Salida preferida: GeoTIFF con compresión y teselado.

## Fuentes
- [F1] GDAL (vigente). gdalwarp: reproyección, remuestreo, alineación (`-tap`), recorte por cutline. https://gdal.org/en/stable/programs/gdalwarp.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] GDAL (vigente). gdalbuildvrt: mosaicos virtuales y orden de prioridad. https://gdal.org/en/stable/programs/gdalbuildvrt.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Cloud Optimized GeoTIFF (vigente). Teselado y vistas reducidas. https://cogeo.org/ — verificado: 2026-10-10 — tipo: guia
