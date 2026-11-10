---
name: teledeteccion-suelo-y-urbano
description: >
  Usar para mapear suelo desnudo, áreas construidas e impermeables con índices espectrales (NDBI, BSI y afines), su
  combinación con vegetación y agua, y sus limitaciones. Activar cuando el usuario mencione: NDBI, BSI, suelo desnudo, área
  construida, superficie impermeable, expansión urbana, mancha urbana, índice de edificación, urbanización, minería a cielo
  abierto, suelo expuesto.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, urbano, suelos]
---

# Suelo desnudo y áreas urbanas con índices

## Cuándo usar
- Delimitar áreas construidas o suelo expuesto en imágenes multiespectrales.
- Seguir expansión urbana o apertura de suelo (minería, agricultura de secano).
- Combinar con vegetación y agua para una clasificación temática básica.

## Antes de empezar
Necesitas: **imagen en reflectancia de superficie** y enmascarada (`teledeteccion-optica-preproceso-indices`), bandas **Azul, Rojo, NIR, SWIR1**, **fecha/estación** y **contexto** (clima árido o húmedo, tipo de suelo).
Pregunta qué quiere diferenciar (construido vs suelo agrícola vs roca). Si no hay claridad, **explica** que el suelo desnudo seco y el construido son espectralmente parecidos y que se requieren índices combinados o clasificación.

## Flujo recomendado
1. **Preparar** reflectancia y máscara.
2. **Calcular índices** relevantes: NDBI, BSI y los de vegetación/agua complementarios (`teledeteccion-vegetacion`, `teledeteccion-agua`) [F1][F2].
3. **Combinar** con reglas: construido = NDBI alto y NDVI bajo y no agua; suelo = BSI alto y NDVI bajo.
4. **Calibrar umbrales** con muestras locales; los umbrales genéricos no transfieren entre regiones.
5. **Limpiar**: filtros de mayoría, área mínima.
6. **Evaluar** con muestras (`ml-espacial-clasificacion-exactitud`); considerar clasificación supervisada si la confusión es alta.
7. **Seguir cambios** entre fechas de la misma estación (`teledeteccion-series-temporales-cambios`).

## Parámetros y criterios
| Índice | Fórmula | Uso | Fuente |
|---|---|---|---|
| NDBI | (SWIR1 − NIR) / (SWIR1 + NIR) | Áreas construidas (en combinación con vegetación) | [F1] |
| BSI | ((SWIR1 + Rojo) − (NIR + Azul)) / ((SWIR1 + Rojo) + (NIR + Azul)) | Suelo desnudo | [F2] |
| Combinación | Umbrales sobre NDBI, BSI y NDVI | Separar construido, suelo y vegetación | [F1][F2] |

## Reglas duras
- **Nunca** uses un umbral de otra región sin recalibrar.
- **Nunca** presentes un índice solo como "área construida" sin validación.
- **No** compares estaciones distintas (la humedad del suelo y la vegetación cambian el índice).
- **Siempre** reporta la confusión esperada (suelo seco, roca, arena).

## Errores frecuentes
- Suelo desnudo árido clasificado como construido.
- Sombras de edificios y de relieve.
- Agua turbia o arena húmeda con valores confusos.
- Resolución de 30 m que mezcla construido y vegetación.

## Validación
- Muestras de campo o imagen de alta resolución por clase.
- Matriz de errores y confusión entre construido y suelo.
- Revisión visual en zonas periurbanas.

## Qué reportar al usuario
Índices y umbrales con su calibración, área por clase (CRS métrico), exactitud, confusiones y limitaciones.

## Herramientas
Índices (incluidos NDBI y BSI; catálogo de fórmulas por sensor [F3]) con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`); validación con `ml-espacial-clasificacion-exactitud`.

## Fuentes
- [F1] Zha, Y., Gao, J. y Ni, S. (2003). Use of normalized difference built-up index in automatically mapping urban areas from TM imagery. International Journal of Remote Sensing 24(3):583–594. https://doi.org/10.1080/01431160304987 — verificado: 2026-10-10 — tipo: paper
- [F2] Chen, X.-L., Zhao, H.-M., Li, P.-X. y Yin, Z.-Y. (2006). Remote sensing image-based analysis of the relationship between urban heat island and land use/cover changes. Remote Sensing of Environment 104(2):133–146. https://doi.org/10.1016/j.rse.2005.11.016 — verificado: 2026-10-10 — tipo: paper
- [F3] Henrich, V. et al. (vigente). Index DataBase: catálogo de índices espectrales por sensor. https://www.indexdatabase.de/ — verificado: 2026-10-10 — tipo: guia
