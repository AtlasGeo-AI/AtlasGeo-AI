---
name: aplicaciones-cobertura-y-deforestacion
description: >
  Usar para mapear cobertura/uso del suelo y su cambio, y en particular deforestación y pérdida de bosque, combinando imágenes
  satelitales, definiciones explícitas de bosque, estimación de áreas con incertidumbre y reporte. Activar cuando el usuario
  mencione: deforestación, pérdida de bosque, cobertura del suelo, uso del suelo, cambio de uso, bosque, degradación,
  reforestación, línea base, REDD, emisiones, mapa de cobertura multitemporal, tasa de deforestación.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [aplicaciones, teledeteccion, forestal]
---

# Cobertura del suelo y deforestación (flujo aplicado)

## Cuándo usar
- Producir un mapa de cobertura o una serie de mapas para dos o más fechas.
- Medir pérdida o ganancia de bosque y reportar áreas con incertidumbre.
- Esta skill **orquesta** otras: elige imágenes, preprocesa, clasifica o detecta cambios, evalúa y reporta.

## Antes de empezar
Define con el usuario, **antes de procesar**: **definición de bosque** (umbrales de área mínima, altura y cobertura de copa; usa la **definición nacional** si existe; la de referencia de FAO es tierra mayor de 0.5 ha con árboles de más de 5 m y copa mayor de 10 %) [F1];
**leyenda** (categorías mutuamente excluyentes; los inventarios de gases de efecto invernadero usan seis categorías de uso del suelo [F2]); **periodo y frecuencia**; **unidad mínima cartografiable**; **área**; y **uso final**
(informe oficial, monitoreo interno). **No asumas** una definición: pregúntala. Si el usuario no la conoce, propón la de FAO y **aclara** que puede no coincidir con la oficial de su país.

## Flujo recomendado
1. **Definir** leyenda y definición de bosque; fijar el periodo y las fechas de referencia (misma estación).
2. **Seleccionar y preparar imágenes**: `teledeteccion-seleccion-y-descarga` y `teledeteccion-optica-preproceso-indices` (con máscara de nubes; en zonas muy nubladas, considerar radar: `sar-sentinel1-preproceso-inundaciones`).
3. **Mapear la cobertura** de cada fecha (`ml-espacial-clasificacion-exactitud`) o **detectar el cambio** directamente (`teledeteccion-series-temporales-cambios`).
4. **Aplicar la definición de bosque**: unidad mínima, altura/cobertura (con LiDAR o productos de dosel si hay) y exclusión de plantaciones o cultivos arbóreos si la definición lo exige.
5. **Distinguir procesos**: deforestación (cambio permanente de uso), degradación (pérdida de dosel sin cambio de uso), perturbación natural (incendio, viento) y rebrote [F3].
6. **Estimar áreas** con una muestra de referencia estratificada, con intervalos de confianza (`gis-muestreo-espacial`, `ml-espacial-clasificacion-exactitud`) [F4].
7. **Comparar** con productos de referencia (p. ej. pérdida de cobertura arbórea global) solo como contraste, no como verdad [F3].
8. **Reportar** áreas, tasa anual, exactitud, metodología y limitaciones.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Definición de bosque (FAO, referencia) | Área mayor de 0.5 ha, altura de árboles mayor de 5 m, cobertura de copa mayor de 10 % [F1] |
| Categorías de uso para inventarios de GEI | Tierras forestales, agrícolas, praderas, humedales, asentamientos y otras tierras [F2] |
| Estimación de áreas | Con muestra probabilística y estimadores ajustados por errores; reportar intervalo [F4] |
| Productos globales de pérdida de bosque | Útiles como contraste; sus definiciones difieren de las nacionales [F3] |

## Reglas duras
- **Nunca** reportes un área de deforestación sin definición de bosque, periodo y exactitud.
- **Nunca** cuentes píxeles como si fueran el área real ajustada [F4].
- **Nunca** mezcles fechas de estaciones distintas ni sensores sin armonizar.
- **No** llames "deforestación" a toda pérdida de dosel: distingue el proceso.
- **No** uses un producto global como si fuera el oficial del país.

## Errores frecuentes
- Confundir plantaciones con bosque natural.
- Nubes y sombras que aparecen como "pérdida".
- Cambios de agricultura migratoria (rotación) contados como deforestación permanente.
- Umbral de área distinto entre fechas.
- Reportar tasas sin periodo claro.

## Validación
- Muestra de referencia independiente con interpretación por imágenes de alta resolución y protocolo documentado [F4].
- Matriz de errores del cambio y áreas ajustadas con intervalo de confianza.
- Revisión visual de zonas de cambio dudoso.

## Qué reportar al usuario
Definiciones y leyenda, fuentes de datos, método, áreas por categoría de cambio con intervalo, tasa anual, exactitud, limitaciones y archivos de salida.

## Herramientas
Flujo de teledetección de AtlasGeo (`search_stac`, `download_assets`, `apply_cloud_mask`); índices y diferencias entre fechas con el álgebra de mapas del software disponible (`raster-algebra-reclasificacion-zonales`), pasando antes a reflectancia con la escala y el offset del producto (`teledeteccion-optica-preproceso-indices`); clasificación y evaluación en las skills citadas; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] FAO (2018). Global Forest Resources Assessment 2020: Terms and Definitions (definición de bosque). https://www.fao.org/3/I8661EN/I8661en.pdf — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] IPCC (2006). Guidelines for National Greenhouse Gas Inventories, Vol. 4 (AFOLU): categorías de uso de la tierra. https://www.ipcc-nggip.iges.or.jp/public/2006gl/vol4.html — verificado: 2026-10-10 — tipo: estandar
- [F3] Hansen, M. C. et al. (2013). High-resolution global maps of 21st-century forest cover change. Science 342:850–853. https://doi.org/10.1126/science.1244693 — verificado: 2026-10-10 — tipo: paper
- [F4] Olofsson, P. et al. (2014). Good practices for estimating area and assessing accuracy of land change. Remote Sensing of Environment 148:42–57. https://doi.org/10.1016/j.rse.2014.02.015 — verificado: 2026-10-10 — tipo: paper
