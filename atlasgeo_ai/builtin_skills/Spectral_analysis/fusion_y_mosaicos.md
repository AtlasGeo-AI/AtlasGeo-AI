---
name: teledeteccion-fusion-y-mosaicos
description: >
  Usar para fusionar imágenes de distinta resolución (pansharpening con banda pancromática, mejora de bandas de 20 m a 10 m) y para
  construir composiciones libres de nubes (mediana, mejor píxel) a partir de varias fechas. Activar cuando el usuario mencione:
  pansharpening, fusión de imágenes, banda pancromática, mejorar resolución, 15 m Landsat, composición sin nubes, mosaico de
  imágenes satelitales, compuesto, mediana temporal, mejor píxel, imagen limpia.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, calidad]
---

# Fusión de imágenes y composiciones sin nubes

## Cuándo usar
- Obtener una imagen **visual** más nítida (color con detalle de la banda pancromática).
- Producir una imagen sin nubes del área para una época a partir de varias adquisiciones.
- **No** para obtener índices cuantitativos: ver Reglas duras.

## Antes de empezar
Confirma: **qué imágenes** hay (pancromática + multiespectral del mismo sensor, o varias fechas), **fecha y estación**, **nivel de producto** (reflectancia de superficie preferible), **objetivo final** (visualización
o análisis cuantitativo) y **tolerancia a mezclar fechas**. Si el objetivo es cuantitativo (índices, clasificación), avisa de que la fusión altera los valores espectrales.

## Flujo recomendado
1. **Verificar el registro**: la pancromática y la multiespectral deben estar coregistradas (error subpíxel).
2. **Remuestrear** la multiespectral a la rejilla de la pancromática antes de fusionar.
3. **Elegir el algoritmo** (tabla) según la prioridad: fidelidad espectral o nitidez [F1].
4. **Fusionar** y **evaluar**: comparar con la multiespectral original degradada (protocolo de consistencia) y con índices de calidad [F1][F2].
5. **Para composiciones multitemporales**: filtrar nubes y sombras con la máscara del producto, limitar a la misma estación y combinar por **mediana** (robusta) o por mejor píxel (más cercano a la fecha deseada) [F3].
6. **Etiquetar** el compuesto (ventana temporal, número de observaciones por píxel) y guardar el mapa de número de observaciones.
7. **Inspeccionar** visualmente costuras y artefactos.

## Parámetros y criterios
| Algoritmo / método | Característica |
|---|---|
| IHS / Brovey | Rápidos; distorsión espectral apreciable |
| Componentes principales | Equilibrio; sustituye el primer componente |
| Gram-Schmidt | Buena fidelidad en general; muy usado |
| Multirresolución (ondículas) | Mejor fidelidad espectral; más costo |

La comparación de [F1] muestra que ningún método gana en todos los casos: el mejor depende del sensor y de la métrica.
Para composiciones: la **mediana** reduce nubes residuales; el compuesto "máximo NDVI" favorece vegetación pero sesga el índice al alza (criterio práctico).

## Reglas duras
- **No** calcules índices (NDVI, NDWI…) ni clasifiques sobre imagen fusionada si necesitas valores físicos: calcula los índices **antes** de fusionar [F1].
- **No** mezcles estaciones distintas en un compuesto destinado a comparar fechas.
- **No** presentes un compuesto como una "fecha": declara el periodo.
- **No** fusiones imágenes sin registrar espacialmente.

## Errores frecuentes
- Halos y colores falsos en bordes por mala coregistración.
- Compuestos con costuras por fechas muy dispares.
- Sombras de nube residuales que sobreviven al compuesto de mediana.
- Fusión de imágenes con ángulos de visión muy distintos (efecto de paralaje en edificios).

## Validación
- Visual: nitidez sin halos ni deriva de color.
- Estadística: correlación entre la multiespectral original y la fusión degradada alta; índices de calidad calculados [F2].
- En compuestos: mapa de número de observaciones sin zonas con cero observaciones.

## Qué reportar al usuario
Método, imágenes de entrada (fecha, sensor), propósito permitido (visualización) y prohibido (cuantificación), métrica de calidad, número de observaciones y limitaciones.

## Herramientas
Fusión y compuestos con las herramientas de análisis de imagen del motor disponible o con composición temporal (`find_tool_for_task`); máscaras de nubes con `apply_cloud_mask`; unión de tiles vecinos de una misma fecha con `merge_rasters`; alineación en `raster-mosaico-recorte-remuestreo`.

## Fuentes
- [F1] Vivone, G. et al. (2015). A critical comparison among pansharpening algorithms. IEEE TGRS 53(5):2565–2586. https://doi.org/10.1109/TGRS.2014.2361734 — verificado: 2026-10-10 — tipo: paper
- [F2] Wang, Z. y Bovik, A. C. (2002). A universal image quality index. IEEE Signal Processing Letters 9(3):81–84. https://doi.org/10.1109/97.995823 — verificado: 2026-10-10 — tipo: paper
- [F3] Google Earth Engine (vigente). Compositing and mosaicking: mediana, mosaico y selección de calidad. https://developers.google.com/earth-engine/guides/ic_composite_mosaic — verificado: 2026-10-10 — tipo: doc-oficial
