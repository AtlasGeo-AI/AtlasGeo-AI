---
name: raster-algebra-reclasificacion-zonales
description: >
  Usar para operar sobre rasters: álgebra de mapas (expresiones entre bandas o capas), reclasificación, máscaras, umbrales,
  estadísticas zonales (media, suma, mayoría por polígono), conteo de píxeles y cálculo de áreas. Activar cuando el usuario
  mencione: calculadora raster, álgebra de mapas, reclasificar, umbral, máscara, estadísticas zonales, media por polígono,
  área de cada clase, porcentaje de cobertura, NoData, tipo de dato.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [raster, gis-fundamentos]
---

# Álgebra de mapas, reclasificación y estadísticas zonales

## Cuándo usar
- Combinar o transformar rasters con expresiones (diferencias, razones, máscaras, condiciones).
- Reclasificar valores continuos en clases, o clases en otras.
- Resumir un raster por polígonos (zonas) o calcular áreas por clase.

## Antes de empezar
Para cada raster conoce: **CRS, tamaño de píxel, extensión, tipo de dato, valor NoData, escala/offset y unidades**. Para zonales: **la capa de zonas** (polígonos o raster), el **estadístico** deseado y si el raster es
**continuo o categórico**. Si el usuario no indica el NoData, léelo de los metadatos; si no existe, **pregunta** qué valor representa "sin dato".

## Flujo recomendado
1. **Alinear**: mismo CRS, tamaño de píxel y rejilla (ver `raster-mosaico-recorte-remuestreo`); sin alineación, las expresiones comparan píxeles desplazados.
2. **Elegir el tipo de dato de salida** que contenga el resultado (flotante para razones y medias; entero solo para clases); evita desbordamientos [F1].
3. **Propagar NoData**: la salida debe ser NoData donde cualquier entrada lo sea [F1].
4. **Proteger divisiones**: evita división por cero (condición o denominador mínimo).
5. **Aplicar la expresión o la tabla de reclasificación**, definiendo si los límites son inclusivos o exclusivos y cubriendo todo el rango (incluidos extremos).
6. **Estadísticas zonales**: asegurarse de que las zonas y el raster están en el mismo CRS; decidir la regla de píxeles de borde (centro dentro o todo lo que toca); usar mayoría o conteo para categorías, media/suma/desviación para continuos.
7. **Áreas**: área = número de píxeles × área de píxel, en un CRS proyectado de área adecuada; no uses grados.
8. **Comprobar** con un recuadro pequeño calculado a mano y con el histograma de la salida.

## Parámetros y criterios
| Situación | Criterio |
|---|---|
| Razón o índice normalizado | Salida en flotante; dominio esperado −1 a 1 si es una diferencia normalizada [F1] |
| Clases (códigos) | Entero sin signo con NoData reservado (p. ej. 0 o 255 según el tipo) [F1] |
| Valor escalado (reflectancia ×10 000) | Aplicar la escala y el offset del producto antes de operar [F1] |
| Zonales de categorías | Usar mayoría, conteo o fracción por clase; **no** media de códigos [F2] |
| Píxeles de borde | Declarar si "centro dentro" o "toca"; las zonas pequeñas respecto al píxel dan estadísticas poco fiables |

Un polígono con menos de unos pocos píxeles produce estadísticas inestables; indícalo (criterio práctico).

## Reglas duras
- **No** promedies códigos de clases (la media de "1" y "3" no es una clase).
- **No** operes capas con tamaño de píxel o CRS distintos sin remuestrear explícitamente.
- **No** pierdas el NoData: tratar −9999 o 0 como dato real contamina estadísticas.
- **No** reclasifiques sobre el original; genera una nueva capa.
- **Declara la unidad** de cada estadístico (m², ha, %, índice sin unidad).

## Errores frecuentes
- Resultado todo en 0 o todo NoData por una condición mal escrita o por un NoData heredado.
- Desbordamiento en enteros de 8 o 16 bits al sumar o multiplicar.
- Reclasificación con huecos (valores sin regla pasan a NoData).
- Áreas calculadas con píxeles en grados.
- Zonales con polígonos en otro CRS: salida vacía.

## Validación
- Mín., máx. y media plausibles; histograma sin picos anómalos en un valor.
- Nº de píxeles de cada clase × área de píxel ≈ área total de la zona de estudio.
- Casos pequeños verificados manualmente.
- NoData consistente con las entradas.

## Qué reportar al usuario
Expresión o regla usada (con tabla de reclasificación), tipo de dato y NoData de salida, estadísticas por zona con unidad, áreas por clase y su CRS de cálculo.

## Herramientas
Calculadora y reclasificación raster del geoproceso nativo (`find_tool_for_task`); para lotes grandes, GDAL (`gdal_calc`) [F1]. Estadísticas zonales como herramienta nativa de zonas; en Python, Rasterio lee con máscaras [F3].

## Fuentes
- [F1] GDAL (vigente). gdal_calc: expresiones, tipos de dato y NoData. https://gdal.org/en/stable/programs/gdal_calc.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] GDAL/Rasterio (vigente). Modelo de datos raster: bandas, tipo, NoData y estadísticas. https://gdal.org/en/stable/user/raster_data_model.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Rasterio (vigente). Lectura con máscaras y enmascarado por geometrías. https://rasterio.readthedocs.io/en/stable/ — verificado: 2026-10-10 — tipo: doc-oficial
