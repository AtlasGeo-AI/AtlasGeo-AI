---
name: teledeteccion-ortorrectificacion-corregistro
description: >
  Usar para corregir la geometría de imágenes de satélite o aéreas: ortorrectificación con modelo de elevación y parámetros
  RPC/orbitales, puntos de control, y coregistro entre imágenes (multitemporal o multisensor) con medición del error de
  registro. Activar cuando el usuario mencione: ortorrectificar, ortorrectificación, RPC, desplazamiento entre imágenes,
  coregistro, registro de imágenes, desfase, geometría, no coinciden las imágenes, corrección geométrica.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, geometria, calidad]
---

# Ortorrectificación y coregistro de imágenes

## Cuándo usar
- Una imagen tiene distorsión por relieve o inclinación del sensor y debe ajustarse a coordenadas de mapa.
- Dos imágenes (de fechas o sensores distintos) no se superponen bien y hay que alinearlas antes de comparar.
- Para imágenes que ya vienen ortorrectificadas (productos L1C/L2, Collection 2) normalmente **no** hace falta: solo verificar el coregistro.

## Antes de empezar
Necesitas: **imagen y metadatos** (RPC o modelo del sensor), **MDT** de resolución acorde (su calidad limita el resultado), **puntos de control** de buena calidad (GNSS o ortoimagen de referencia), **CRS de salida** y
**exactitud requerida**. Pregunta si la imagen ya es ortorrectificada (nivel de producto). Si no hay MDT ni puntos de control, **avisa** de que la exactitud absoluta será limitada.

## Flujo recomendado
1. **Identificar el nivel** de la imagen: sin corregir, con modelo RPC o ya ortorrectificada.
2. **Preparar el MDT** en el CRS y datum vertical correctos (altura elipsoidal u ortométrica según el modelo) [F1][F2].
3. **Ortorrectificar** con el modelo del sensor (RPC refinado con puntos de control cuando haya) [F1][F2].
4. **Medir el error** en puntos de chequeo independientes (RMSE horizontal) [F1].
5. **Coregistrar** imágenes entre sí: elegir una **imagen base** y alinear las demás; medir el desplazamiento residual [F3].
6. **Remuestrear** una sola vez con el método adecuado (`raster-mosaico-recorte-remuestreo`).
7. **Verificar** con superposición y perfiles en rasgos lineales (carreteras, bordes).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Modelo de sensor | RPC (coeficientes racionales) con refinamiento por puntos de control [F2] |
| Fuente de error | MDT, geometría de vista, puntos de control y remuestreo [F1] |
| Coregistro | Medir desplazamientos locales y corregirlos con un método automático o por puntos [F3] |
| Tolerancia | Para detección de cambios, el error de registro debe ser menor que medio píxel (criterio práctico) |

## Reglas duras
- **Nunca** ortorrectifiques con MDT en otro datum vertical sin convertirlo.
- **Nunca** declares exactitud sin puntos de chequeo independientes.
- **No** remuestrees varias veces.
- **No** compares imágenes no coregistradas para detectar cambios.
- **Siempre** reporta el RMSE y la imagen base.

## Errores frecuentes
- Desplazamiento sistemático por usar altura elipsoidal como ortométrica.
- Puntos de control sobre rasgos que cambian (cursos de agua).
- MDT demasiado grueso en relieve fuerte.
- Bordes de imagen con mayor error.

## Validación
- RMSE horizontal en puntos de chequeo (cantidad y distribución reportadas).
- Superposición con una referencia: rasgos lineales coinciden.
- Desplazamiento residual entre imágenes por debajo de la tolerancia.

## Qué reportar al usuario
Nivel de partida, MDT y puntos de control usados, método, RMSE, imagen base, remuestreo y limitaciones.

## Herramientas
Deformación por RPC y puntos de control con GDAL (`gdalwarp`) o herramientas fotogramétricas del motor disponible (`find_tool_for_task`); coregistro automático con software abierto especializado [F3]; georreferenciación manual en `gis-georreferenciacion`.

## Fuentes
- [F1] Toutin, T. (2004). Review article: Geometric processing of remote sensing images: models, algorithms and methods. International Journal of Remote Sensing 25(10):1893–1924. https://doi.org/10.1080/0143116031000101611 — verificado: 2026-10-10 — tipo: paper
- [F2] Grodecki, J. y Dial, G. (2003). Block adjustment of high-resolution satellite images described by rational polynomials. Photogrammetric Engineering & Remote Sensing 69(1):59–68. https://doi.org/10.14358/PERS.69.1.59 — verificado: 2026-10-10 — tipo: paper
- [F3] Scheffler, D., Hollstein, A., Diedrich, H., Segl, K. y Hostert, P. (2017). AROSICS: An automated and robust open-source image co-registration software for multi-sensor satellite data. Remote Sensing 9(7):676. https://doi.org/10.3390/rs9070676 — verificado: 2026-10-10 — tipo: paper
