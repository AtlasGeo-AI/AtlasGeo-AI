---
name: gis-georreferenciacion
description: >
  Usar para dar coordenadas a un mapa escaneado, plano, foto aérea o imagen que no las tiene (o las tiene mal), o para corregir un
  raster desplazado, usando puntos de control. Activar cuando el usuario mencione: georreferenciar, georreferenciación, puntos de
  control, GCP, mapa escaneado, plano, imagen sin coordenadas, carta antigua, ajustar capa, transformación polinómica, thin plate
  spline, error RMS, imagen desplazada.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, calidad, teledeteccion]
---

# Georreferenciación con puntos de control

## Cuándo usar
- Un raster (mapa escaneado, plano, fotografía, imagen sin metadatos) debe ubicarse en el espacio.
- Una imagen georreferenciada está desplazada o deformada respecto a una referencia fiable.
- **No** para ortorrectificar fotos de dron/satélite con relieve (eso es fotogrametría: `fotogrametria-procesamiento`) ni para cambiar el CRS de algo que ya tiene coordenadas correctas (`gis-crs-datums-proyecciones`).

## Antes de empezar
Necesitas: (1) **la imagen** a georreferenciar y su calidad (resolución, distorsión); (2) **una referencia fiable** de la que sacar coordenadas (otra capa, imagen ortorrectificada, cuadrícula del propio mapa
con sus coordenadas impresas, puntos medidos con GNSS); (3) **el CRS de la referencia**; (4) la **exactitud requerida**. Si el mapa trae cuadrícula de coordenadas, úsala: es la mejor fuente de control.
Si el usuario no tiene referencia, **no inventes coordenadas**: pídele puntos conocidos o una base cartográfica.

## Flujo recomendado
1. **Identificar el CRS** del mapa o plano (la cuadrícula suele indicarlo) y del dato de referencia.
2. **Elegir puntos de control (GCP)**: cruces de calles, esquinas de edificios, intersecciones de cuadrícula. Evita elementos que cambian (orillas de ríos, vegetación) y puntos casi colineales.
3. **Distribuir** los puntos por toda la imagen, incluidos los bordes y esquinas, con más puntos de los mínimos [F1].
4. **Elegir la transformación** según la deformación (tabla) y calcular el error por punto y el error medio cuadrático (RMS) [F1].
5. **Revisar residuos**: corregir o quitar el punto con mayor residuo, volver a ajustar; no quitar puntos para "bajar el RMS" sin motivo.
6. **Remuestrear** al generar la salida: vecino más cercano para mapas con clases/texto, bilineal o cúbico para fotografías [F1].
7. **Verificar con puntos de chequeo independientes** (no usados en el ajuste).

## Parámetros y criterios
| Transformación | GCP mínimos | Cuándo |
|---|---|---|
| Polinómica de orden 1 (afín) | 3 [F1] | Mapa plano sin distorsión notable; rotación, escala y cizalla |
| Polinómica de orden 2 | 6 [F1] | Deformación suave del papel o proyección distinta |
| Polinómica de orden 3 | 10 [F1] | Deformación fuerte y regular; requiere muchos puntos bien distribuidos |
| Thin plate spline | Más puntos que el mínimo; pasa exacto por cada punto [F1] | Distorsión local irregular (mapas antiguos); riesgo de ondulaciones entre puntos |

**Exactitud**: el error RMS debe expresarse en unidades del terreno **y** en píxeles; acéptalo solo si es menor que la tolerancia del uso (para cartografía, una fracción del error gráfico a la escala del mapa; ≤ 1 píxel para imágenes y ≤ 0.5 mm a escala del mapa para planos) (criterio práctico).

## Reglas duras
- **No** uses un orden de polinomio alto con pocos puntos: se ajusta al ruido y deforma fuera de ellos.
- **No** declares exactitud solo con el RMS de los puntos usados; verifica con puntos de chequeo aparte [F2].
- **No** georreferencies "a ojo" sobre una referencia de calidad desconocida: la exactitud de salida no puede superar la de la referencia.
- Si el resultado cae fuera del área esperada, **detén y revisa** el CRS de los puntos (orden X/Y, zona UTM).

## Errores frecuentes
- Puntos concentrados en una esquina: el resto de la imagen queda sin control.
- Coordenadas introducidas con X e Y invertidas o en otra zona UTM.
- Usar orillas de ríos o lagos como puntos de control (cambian con el tiempo).
- Aplicar spline a un mapa con pocos puntos: pliegues entre ellos.
- Remuestrear un mapa temático con bilineal (mezcla colores de leyenda).

## Validación
- Mínimo 3 puntos de chequeo independientes (más en áreas grandes): error medio y máximo dentro de tolerancia (criterio práctico).
- Superposición con la referencia: elementos lineales coinciden a lo largo de toda la imagen, no solo cerca de los puntos.
- La salida declara CRS y no tiene bandas negras innecesarias (NoData correcto).

## Qué reportar al usuario
Número de GCP usados y de chequeo, transformación elegida y por qué, RMS (terreno y píxeles), error en los puntos de chequeo, CRS de salida y limitaciones (zonas con menos control).

## Herramientas
Georreferenciación con las herramientas de ajuste por puntos de control disponibles (`find_tool_for_task`); para script, GDAL permite asignar GCP [F3] y deformar con polinomio o thin plate spline [F1]. Salidas en carpeta nueva.

## Fuentes
- [F1] GDAL (vigente). gdalwarp: orden polinómico (1 a 3), mínimos de GCP, thin plate spline y métodos de remuestreo. https://gdal.org/en/stable/programs/gdalwarp.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] ASPRS (2023). Positional Accuracy Standards for Digital Geospatial Data, Edition 2: evaluación con puntos de chequeo independientes y RMSE. https://publicdocuments.asprs.org/PositionalAccuracyStd-Ed2-V1 — verificado: 2026-10-10 — tipo: estandar
- [F3] GDAL (vigente). gdal_translate: asignación de GCP a un raster. https://gdal.org/en/stable/programs/gdal_translate.html — verificado: 2026-10-10 — tipo: doc-oficial
