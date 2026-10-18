---
name: ml-espacial-segmentacion-obia
description: >
  Usar para segmentar imágenes en objetos homogéneos y clasificarlos (análisis de imágenes basado en objetos, OBIA): elegir
  algoritmo y parámetro de escala, calcular atributos de objeto (espectrales, forma, textura, contexto), clasificar objetos y
  evaluar. Activar cuando el usuario mencione: segmentación, OBIA, objetos, superpíxeles, SLIC, mean-shift, multiresolución,
  parámetro de escala, imágenes de alta resolución, edificios, parcelas, copas de árboles, delimitar objetos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [ml-espacial, teledeteccion, segmentacion]
---

# Segmentación y análisis basado en objetos (OBIA)

## Cuándo usar
- Imágenes de **alta o muy alta resolución** (dron, satélite submétrico), donde el objeto (edificio, copa, parcela) ocupa muchos píxeles.
- Se quiere **delimitar objetos** y clasificarlos usando forma, textura y contexto, no solo color.
- Para imágenes de resolución media donde la clasificación por píxel es suficiente, ver `ml-espacial-clasificacion-exactitud`.

## Antes de empezar
Define: **objeto de interés y su tamaño típico** (qué escala se busca), **imagen y bandas** (con calidad radiométrica), **muestras** de entrenamiento y referencia (`gis-muestreo-espacial`), y **uso final**
(inventario, cartografía catastral, monitoreo). Si el usuario no sabe qué escala usar, **propón probar varias y compararlas visualmente** con objetos conocidos; no existe un parámetro universal [F1][F2].

## Flujo recomendado
1. **Preparar la imagen**: reflectancia, nubes y sombras tratadas; opcional: capas auxiliares (altura de dosel, pendiente, índices).
2. **Elegir el algoritmo de segmentación**: multiresolución (crecimiento de regiones), superpíxeles SLIC, mean-shift/segmentación por desplazamiento de media, watershed; según software disponible [F3][F4].
3. **Seleccionar la escala**: probar un rango, evaluar con una medida objetiva (homogeneidad interna y heterogeneidad entre vecinos) y con inspección visual; hay herramientas de estimación automática de escala [F2][F5].
4. **Evitar sobre- y sub-segmentación**: un objeto real partido en muchos (sobre) o varios objetos unidos (sub); la sobre-segmentación es más fácil de corregir en la clasificación.
5. **Calcular atributos de objeto**: espectrales (media, desviación), forma (área, compacidad), textura, contexto (vecinos, relación con subobjetos) [F1][F6].
6. **Clasificar los objetos** con un clasificador supervisado o con reglas; **muestreo por objetos** con probabilidad conocida [F6].
7. **Evaluar** por objetos y por área (matriz de errores) con muestra independiente [F6].
8. **Refinar**: fusionar/dividir objetos y suavizar; exportar como vector.

## Parámetros y criterios
| Parámetro | Efecto |
|---|---|
| Escala | Mayor escala → objetos más grandes y menos numerosos; depende del tamaño del objeto [F2] |
| Peso de color vs forma | Más forma → objetos más regulares; más color → más sensibles a variación espectral [F2] |
| Compacidad vs suavidad | Controla borde irregular o compacto del objeto [F2] |
| Número de superpíxeles (SLIC) | Aproximadamente el número de objetos; compactación controla la regularidad [F3] |
| Capas de entrada | Cada capa añadida puede mejorar la separación si es informativa [F5] |

## Reglas duras
- **No** elijas la escala por un solo ensayo ni "porque queda bonito"; compara y justifica.
- **No** mezcles entrenamiento y validación en el mismo objeto o en objetos vecinos [F6].
- **No** evalúes solo por conteo de objetos: incluye exactitud por área.
- **No** uses segmentación sobre imagen con sombras o nubes sin tratarlas.
- **Documenta** parámetros de segmentación para repetir el proceso.

## Errores frecuentes
- Objeto real fragmentado por sombras internas (copas, tejados).
- Escala única para objetos de tamaños muy distintos (usar jerarquía o varias escalas).
- Atributos de forma calculados en un CRS en grados.
- Entrenar con pocos objetos por clase.
- Confundir "segmento" con "objeto semántico".

## Validación
- Comparación visual de segmentos con objetos digitalizados de referencia (muestra aleatoria).
- Medida cuantitativa de calidad de la segmentación (sobre/sub-segmentación) con referencia [F5].
- Matriz de errores por objeto y por área de la clasificación (`ml-espacial-clasificacion-exactitud`).

## Qué reportar al usuario
Algoritmo y parámetros (escala, pesos), capas usadas, número de objetos, atributos, clasificador, exactitud y limitaciones (sombras, escala), y ruta del vector y del raster de segmentos.

## Herramientas
Segmentación y clasificación por objetos en el motor de análisis de imagen disponible o en herramientas de geoproceso (búsqueda con `find_tool_for_task`); bibliotecas abiertas de segmentación [F4]. Atributos de forma en CRS proyectado.

## Fuentes
- [F1] Blaschke, T. (2010). Object based image analysis for remote sensing. ISPRS Journal of Photogrammetry and Remote Sensing 65(1):2–16. https://doi.org/10.1016/j.isprsjprs.2009.06.004 — verificado: 2026-10-10 — tipo: paper
- [F2] Drăguţ, L., Tiede, D. y Levick, S. R. (2010). ESP: a tool to estimate scale parameter for multiresolution image segmentation of remotely sensed data. International Journal of Geographical Information Science 24(6):859–871. https://doi.org/10.1080/13658810903174803 — verificado: 2026-10-10 — tipo: paper
- [F3] Achanta, R. et al. (2012). SLIC superpixels compared to state-of-the-art superpixel methods. IEEE TPAMI 34(11):2274–2282. https://doi.org/10.1109/TPAMI.2012.120 — verificado: 2026-10-10 — tipo: paper
- [F4] scikit-image (vigente). Módulo de segmentación (SLIC, watershed, felzenszwalb, quickshift). https://scikit-image.org/docs/stable/api/skimage.segmentation.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] Johnson, B. y Xie, Z. (2011). Unsupervised image segmentation evaluation and refinement using a multi-scale approach. ISPRS Journal of Photogrammetry and Remote Sensing 66(4):473–483. https://doi.org/10.1016/j.isprsjprs.2011.02.006 — verificado: 2026-10-10 — tipo: paper
- [F6] Ma, L. et al. (2017). A review of supervised object-based land-cover image classification. ISPRS Journal of Photogrammetry and Remote Sensing 130:277–293. https://doi.org/10.1016/j.isprsjprs.2017.06.001 — verificado: 2026-10-10 — tipo: paper
