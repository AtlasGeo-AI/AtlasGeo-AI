---
name: teledeteccion-correccion-atmosferica-topografica
description: >
  Usar para decidir y aplicar correcciones radiométricas de imágenes ópticas (Landsat, Sentinel-2 y otros): de números digitales a
  radiancia y reflectancia, corrección atmosférica (DOS, 6S, Sen2Cor, LaSRC), corrección topográfica en relieve, normalización
  BRDF y armonización entre sensores. Activar cuando el usuario mencione: corrección atmosférica, reflectancia TOA, reflectancia
  de superficie, DOS, Sen2Cor, FLAASH, 6S, corrección topográfica, sombras de relieve, C-correction, BRDF, NBAR, armonizar
  Landsat y Sentinel, normalización radiométrica, imagen antigua sin corrección.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, calidad, radiometria]
---

# Corrección radiométrica, atmosférica y topográfica

## Cuándo usar
- La imagen **no** viene como reflectancia de superficie (productos L1, sensores antiguos o sin producto L2, imagen comercial, dron multiespectral).
- Hay relieve fuerte y las laderas en sombra distorsionan índices o clasificaciones.
- Se combinan sensores o fechas y los valores no son comparables.
- **No** apliques correcciones propias si ya existe un producto de superficie oficial (L2A, Collection 2 Level-2): es duplicar la corrección y degradar el dato.

## Antes de empezar
Debes conocer: **sensor y nivel de procesamiento**, **fecha y hora de adquisición**, **geometría solar y de visión** (en metadatos), **metadato de calibración** (coeficientes de cada banda), **elevación del terreno** (MDT) si se corrige relieve, y **uso final**
(índices comparables entre fechas, clasificación en una sola fecha, o solo visualización). La **corrección atmosférica es necesaria** al comparar fechas, calcular parámetros biofísicos o aplicar firmas espectrales; para una
clasificación de **una sola** fecha suele ser menos crítica [F1]. Si el usuario no sabe el nivel de su imagen, **léelo del metadato** (nombre del producto y archivo de metadatos) antes de decidir.

## Flujo recomendado
1. **Identificar el nivel**: DN sin calibrar → radiancia → reflectancia en el techo de la atmósfera (TOA) → reflectancia de superficie. Parar cuando el nivel necesario ya exista.
2. **¿Existe producto de superficie?** Si sí, **úsalo** y salta a la corrección topográfica solo si hace falta. Si no, sigue.
3. **Calibrar a radiancia y reflectancia TOA** con los coeficientes del metadato (ganancia y sesgo por banda, ángulo solar, distancia Tierra-Sol) [F2].
4. **Elegir método atmosférico** (tabla): empírico de imagen (DOS), modelo físico de transferencia radiativa, o procesador oficial del sensor.
5. **Aplicar** y **comprobar** que los objetos oscuros (agua profunda, sombra densa) quedan cerca de cero en NIR/SWIR y que no aparecen valores negativos masivos.
6. **Corrección topográfica** solo si el relieve es marcado y el análisis es sensible a la iluminación (bosques en montaña, series multitemporales): elegir método y evaluar la mejora con la correlación entre reflectancia e iluminación [F3].
7. **Normalizar BRDF y armonizar sensores** si se hace composición de muchas escenas o series multisensor [F4][F5].
8. **Documentar** método, parámetros (visibilidad, aerosoles, modelo), fecha de proceso y comprobación.

## Parámetros y criterios
| Método | Cuándo | Limitaciones |
|---|---|---|
| Sustracción de objeto oscuro (DOS) | Sin datos atmosféricos, corrección rápida, una escena | Supone un píxel oscuro real; corrige solo aditivo (dispersión), no absorción [F6] |
| Transferencia radiativa (6S, MODTRAN y derivados) | Se conocen aerosoles/vapor de agua o hay productos auxiliares | Requiere parámetros de entrada fiables [F7] |
| Procesador oficial (Sen2Cor para Sentinel-2; LaSRC para Landsat 8/9; LEDAPS para Landsat 4–7) | Existe para el sensor | Productos oficiales ya listos reducen la necesidad de rehacerlos [F8][F9][F10] |
| Línea empírica con blancos de referencia | Hay blancos de reflectancia conocida en la escena (dron) | Requiere medición en campo |

**Correcciones de relieve**

| Método | Rasgo |
|---|---|
| Coseno | Simple; sobrecorrige zonas poco iluminadas [F3] |
| C-correction | Añade un término empírico; mejora laderas sombrías [F3] |
| Minnaert | Parámetro por clase de cobertura; mejor si hay estratificación [F3] |
| Modelos con ángulo de incidencia y dosel | Para bosques; requieren más datos |

Evaluar con la **correlación entre reflectancia y cos(ángulo de incidencia)**: debe disminuir tras corregir [F3].

## Reglas duras
- **No** corrijas dos veces: si ya es reflectancia de superficie, no apliques otra corrección atmosférica.
- **No** apliques corrección topográfica a terreno plano (introduce ruido).
- **No** uses la reflectancia TOA para comparar fechas o aplicar firmas espectrales sin corregir la atmósfera [F1].
- **No** mezcles imágenes corregidas con métodos distintos en una misma serie sin justificarlo.
- Si faltan metadatos de calibración, **detente y pregunta**; no inventes coeficientes.

## Errores frecuentes
- Valores negativos tras DOS por un píxel oscuro elegido en una sombra de nube.
- Corrección topográfica con MDT de resolución muy distinta de la imagen o sin coregistrar.
- Aplicar el coseno en laderas de baja iluminación (explosión de reflectancia).
- Mezclar L1C con L2A en la misma serie.
- Olvidar convertir el offset de línea base de Sentinel-2 (ver `teledeteccion-optica-preproceso-indices`).

## Validación
- Los píxeles de agua profunda tienen reflectancia próxima a cero en NIR/SWIR y la vegetación densa muestra el pico NIR esperado.
- Comparación con un producto de superficie oficial o con un sitio invariante (arena, techo): diferencias dentro de la tolerancia (indica cuál).
- La correlación reflectancia–iluminación baja tras la corrección topográfica [F3].
- Series temporales de sitios invariantes sin tendencia espuria.

## Qué reportar al usuario
Nivel de partida y de llegada, método y parámetros, comprobaciones hechas y su resultado, limitaciones (aerosoles, relieve) y si la imagen es comparable con otras fechas o sensores.

## Herramientas
Procesadores atmosféricos oficiales o del motor disponible (`find_tool_for_task`); cálculo de reflectancia con álgebra raster (`raster-algebra-reclasificacion-zonales`); recortes y remuestreo en `raster-mosaico-recorte-remuestreo`.

## Fuentes
- [F1] Song, C., Woodcock, C. E., Seto, K. C., Lenney, M. P. y Macomber, S. A. (2001). Classification and change detection using Landsat TM data: when and how to correct atmospheric effects? Remote Sensing of Environment 75(2):230–244. https://doi.org/10.1016/S0034-4257(00)00169-3 — verificado: 2026-10-10 — tipo: paper
- [F2] USGS (vigente). Landsat Collection 2 Level-2 Science Products: calibración y reflectancia de superficie. https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Riaño, D., Chuvieco, E., Salas, J. y Aguado, I. (2003). Assessment of different topographic corrections in Landsat-TM data for mapping vegetation types. IEEE Transactions on Geoscience and Remote Sensing 41(5):1056–1061. https://doi.org/10.1109/TGRS.2003.811693 — verificado: 2026-10-10 — tipo: paper
- [F4] Roy, D. P. et al. (2016). A general method to normalize Landsat reflectance data to nadir BRDF adjusted reflectance. Remote Sensing of Environment 176:255–271. https://doi.org/10.1016/j.rse.2016.01.023 — verificado: 2026-10-10 — tipo: paper
- [F5] Claverie, M. et al. (2018). The Harmonized Landsat and Sentinel-2 surface reflectance data set. Remote Sensing of Environment 219:145–161. https://doi.org/10.1016/j.rse.2018.09.002 — verificado: 2026-10-10 — tipo: paper
- [F6] Chavez, P. S. (1988). An improved dark-object subtraction technique for atmospheric scattering correction of multispectral data. Remote Sensing of Environment 24(3):459–479. https://doi.org/10.1016/0034-4257(88)90019-3 — verificado: 2026-10-10 — tipo: paper
- [F7] Vermote, E. F., Tanré, D., Deuzé, J. L., Herman, M. y Morcrette, J.-J. (1997). Second Simulation of the Satellite Signal in the Solar Spectrum, 6S: an overview. IEEE TGRS 35(3):675–686. https://doi.org/10.1109/36.581987 — verificado: 2026-10-10 — tipo: paper
- [F8] Main-Knorn, M. et al. (2017). Sen2Cor for Sentinel-2. Proc. SPIE 10427. https://doi.org/10.1117/12.2278218 — verificado: 2026-10-10 — tipo: paper
- [F9] Vermote, E. et al. (2016). Preliminary analysis of the performance of the Landsat 8/OLI land surface reflectance product. Remote Sensing of Environment 185:46–56. https://doi.org/10.1016/j.rse.2016.04.008 — verificado: 2026-10-10 — tipo: paper
- [F10] Masek, J. G. et al. (2006). A Landsat surface reflectance dataset for North America, 1990–2000. IEEE Geoscience and Remote Sensing Letters 3(1):68–72. https://doi.org/10.1109/LGRS.2005.857030 — verificado: 2026-10-10 — tipo: paper
