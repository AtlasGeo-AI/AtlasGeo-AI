---
name: hidrologia-dem-acondicionamiento-cuencas
description: >
  Usar para análisis hidrológico basado en un MDT/DEM: corregir depresiones, calcular dirección y acumulación de flujo, delimitar
  cuencas y redes de drenaje, e índices topográficos (humedad TWI). Activar cuando el usuario mencione: cuenca, microcuenca,
  delimitación, drenaje, red hidrográfica, acumulación de flujo, depresiones, sumideros, fill sinks, breach, D8, D-infinito,
  TWI, índice topográfico de humedad, escorrentía, DEM hidrológico.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [hidrologia, terreno]
---

# Hidrología con DEM: acondicionamiento, flujo y cuencas

## Cuándo usar
- Para derivar redes de drenaje, cuencas y áreas de aporte desde un MDT (de LiDAR, fotogrametría o DEM global).
- Cuando la red de drenaje sale cortada, con "lagos" falsos o con flujos que no llegan a la salida: casi siempre hay depresiones sin tratar.
- Para índices topográficos (TWI) que alimentan análisis de humedad, deslizamientos o erosión.

## Antes de empezar
Necesitas: **MDT** (no MDS) con CRS y unidades conocidos, **área de interés con margen** (para no cortar divisorias), **puntos de salida** (si se piden cuencas puntuales) y **objetivo** (red de drenaje, cuenca, TWI, áreas de aporte).
Si el usuario solo da coordenadas del punto de salida, **verifica** que coincida con un cauce (acumulación alta) y **ajústalo al píxel de mayor acumulación cercano** avisando. Si el MDT está en grados, **reproyecta** (`gis-crs-datums-proyecciones`).
Para parámetros de forma, pendiente media y jerarquía de la cuenca delimitada, usa `hidrologia-morfometria-cuencas`.

## Flujo recomendado
1. **Verificar el MDT**: CRS proyectado en metros, resolución adecuada a la escala, sin huecos (nodata) en el área de interés.
2. **Acondicionar el relieve**: eliminar depresiones espurias, preferentemente **rompiendo** (breaching) las barreras y rellenando solo cuando
   la rotura exceda un límite, o rellenar con un algoritmo de prioridad (Wang y Liu) [F1][F2][F5].
3. **Calcular la dirección de flujo**: D8 (una celda destino) o D-infinito (reparte entre dos celdas vecinas) [F3].
4. **Calcular la acumulación de flujo** (área de aporte) con la dirección anterior.
5. **Extraer la red** de drenaje con un umbral de acumulación y **delimitar cuencas** desde los puntos de salida.
6. **Derivar índices** (pendiente, TWI) a partir del área de aporte específica y la pendiente local [F4].
7. **Validar** contra la red hidrográfica oficial/ortofoto y revisar visualmente las divisorias.

## Parámetros y criterios
**Corrección de depresiones**

| Método | Qué hace | Cuándo | Fuente |
|---|---|---|---|
| Relleno por prioridad (Wang y Liu) | Identifica depresiones con el concepto de "elevación de derrame" y las rellena con una cola de prioridad | Caso general; muy eficiente y difundido en SAGA y Whitebox | [F1] |
| Rotura (breaching) de Lindsay | Excava un canal desde cada depresión hasta la salida más cercana | Preferible en la mayoría de los casos porque conserva mejor las características del terreno | [F2][F5] |
| Híbrido rotura-relleno | Rompe hasta una profundidad máxima y rellena el resto | Cuando una rotura sería demasiado larga o profunda | [F2] |

Valores que se han usado con buenos resultados en la práctica con Whitebox: profundidad máxima de rotura de 15 a 20 m e incremento de plano de 0.00001 [F5].

**Dirección de flujo**

| Método | Característica | Fuente |
|---|---|---|
| D8 | La dirección es una de las 8 celdas vecinas | [F3] |
| D-infinito (Tarboton, 1997) | Ángulo continuo de 0 a 2π; el flujo se reparte entre las dos celdas vecinas; requiere un MDT sin depresiones | [F3] |

El MDT debe estar sin depresiones antes de calcular la dirección; si hay depresiones reales (karst, cráteres) se marcan como nodata para que no se rellenen [F3].

**Índice topográfico de humedad**: el TWI se basa en el índice de Kirkby y Beven, a / tan β, con a como el área de aporte por unidad de longitud de
contorno y β como la pendiente local; se usa normalmente en forma logarítmica [F4].

El **umbral de acumulación** para definir un cauce depende de la escala, el clima y la resolución del MDT; no existe un valor universal: se
calibra comparando con la red hidrográfica conocida de la zona (criterio práctico).

## Reglas duras
- **Nunca** delimites una cuenca sin acondicionar el MDT (depresiones).
- **Nunca** trabajes con el MDT en grados ni con un MDS (copas y edificios) como si fuera terreno.
- **Nunca** inventes un umbral de acumulación: calíbralo contra la red conocida o declara que es provisional.
- **Siempre** valida el punto de salida: si cae fuera del cauce, la cuenca será un fragmento.
- Si el MDT tiene huecos (NoData) en el área, **detén y trata** los huecos antes de continuar.

## Errores frecuentes
- **No acondicionar el MDT**: el flujo se estanca en depresiones artificiales y la red queda incompleta [F1][F3].
- **Rellenar todo sin límite** en un MDT ruidoso: se crean planicies grandes que alteran la red; preferir rotura o híbrido [F2][F5].
- **Usar MDS (con árboles y edificios) en vez de MDT**: los objetos actúan como presas; usar un MDT de suelo (ver skill de filtrado de suelo).
- **Calcular en grados** (CRS geográfico): pendientes y áreas incorrectas; trabajar en UTM.
- **Resolución demasiado fina o gruesa para la escala**: el drenaje real se pierde o se exagera.
- **Mezclar áreas fuera de la cuenca**: recortar con margen para no cortar las divisorias.
- **Interpretar un TWI sin considerar la resolución**: el índice cambia con el tamaño de celda [F4].

## Validación
1. Superponer la red derivada con la hidrografía oficial y con la ortofoto; revisar cruces con vías y puentes.
2. Verificar que cada cuenca delimitada contiene su punto de salida y que no atraviesa divisorias claras.
3. Comparar áreas de cuenca con valores de referencia conocidos (cuencas oficiales).
4. Registrar el método de corrección de depresiones y el umbral de acumulación usados.

## Qué reportar al usuario
MDT usado (fuente, resolución, CRS), método de corrección de depresiones y su cantidad, método de dirección de flujo, umbral de acumulación y su justificación, área de la cuenca (km² o ha, con CRS de cálculo), punto de salida
ajustado, red de drenaje y limitaciones (resolución, MDT con árboles).

## Herramientas
| Tarea | Herramienta |
|---|---|
| Buscar algoritmos | `search_geoprocessing_tools("fill sinks")`, `("watershed")`, `("flow accumulation")` y `get_algorithm_details` (o `find_tool_for_task`) |
| Ejecución | `run_processing` con algoritmos hidrológicos nativos del motor disponible |
| Terreno de entrada | `generate_dem` (LiDAR, MDT por suelo) |
| Lecciones y errores | `log_execution` |

## Fuentes
- [F1] Wang, L. y Liu, H. (2006). An efficient method for identifying and filling surface depressions in digital elevation models for hydrologic analysis and modelling. International Journal of Geographical Information Science 20(2):193–213. https://saga-gis.sourceforge.io/saga_tool_doc/9.3.0/ta_preprocessor_4.html — verificado: 2026-10-10 — tipo: paper
- [F2] Lindsay, J. B. (2016). Efficient hybrid breaching-filling sink removal methods for flow path enforcement in digital elevation models. Hydrological Processes. https://grass.osgeo.org/grass85/manuals/addons/r.hydrodem.html — verificado: 2026-10-10 — tipo: paper
- [F3] Tarboton, D. G. (1997). A new method for the determination of flow directions and contributing areas in grid digital elevation models. Water Resources Research 33(2):309–319; documentación de TauDEM. https://hydrology.usu.edu/taudem/taudem5/help53/DInfinityFlowDirections.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Kirkby, M. J. y Beven, K. J. (1979). A physically based, variable contributing area model of basin hydrology. Hydrological Sciences Bulletin 24(1):43–69. https://eprints.whiterose.ac.uk/111293 — verificado: 2026-10-10 — tipo: paper
- [F5] Carleton University (vigente). Hydrological & Terrain Analysis using WhiteboxTools: preferencia por rotura y parámetros de uso. https://dges.carleton.ca/CUOSGwiki/index.php/Hydrological_&_Terrain_Analysis_using_WhiteboxTools — verificado: 2026-10-10 — tipo: guia
