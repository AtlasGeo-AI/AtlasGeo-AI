---
name: gis-metodo-de-trabajo-geoespacial
description: >
  Usar al INICIO de cualquier tarea geoespacial, sobre todo si el usuario no sabe exactamente qué pedir o la tarea mezcla varios
  pasos: define el objetivo, inventaría los datos, elige la skill correcta y fija las reglas de trabajo (CRS, no sobrescribir,
  validar, reportar). Activar cuando el usuario diga: "quiero analizar", "no sé por dónde empezar", "qué necesito para", mapa,
  análisis espacial, proyecto SIG, o cuando la tarea toque más de un tema (datos + análisis + mapa).
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [gis-fundamentos, calidad]
---

# Método de trabajo geoespacial (enrutador de skills)

## Cuándo usar
- Siempre que la petición sea abierta ("analiza la deforestación de esta zona", "necesito un mapa de riesgo").
- Cuando no esté claro qué skill aplica o en qué orden.
- No es una receta de análisis: **decide cuál skill cargar** y qué comprobar antes de ejecutar.

## Antes de empezar
Debes tener respuesta a estas preguntas. Si el usuario no las da, **pregúntalas (máximo 3 a la vez) o propón un valor por defecto y dilo**:
1. **Objetivo y decisión**: ¿qué se va a decidir o entregar con el resultado? (informe, mapa, tabla, capa para otro sistema).
2. **Área y periodo de interés**: polígono o bbox, fechas.
3. **Datos disponibles**: archivos, bases de datos, servicios; o si hay que buscarlos.
4. **Exactitud necesaria**: orientativa (exploratoria) o de ingeniería/legal.
5. **Región/país**: determina datum, CRS oficial y normas aplicables; **no asumas un país**.

Si el usuario no sabe cuál es el CRS, la escala o el formato: **inspecciona los datos** y reporta lo que encuentres (ver `gis-formatos-y-conversion-de-datos`).

## Flujo recomendado
1. **Reformula** el pedido en una frase con producto final, área y periodo; pide confirmación si hay ambigüedad real.
2. **Inventaría** cada insumo: formato, CRS, extensión, resolución o escala, fecha, valor NoData, atributos. No uses un dato que no hayas abierto.
3. **Enruta** con la tabla de abajo: carga la(s) skill(s) con `read_skill` o busca con `search_memory`; sigue su flujo.
4. **Comprueba prerrequisitos transversales**: CRS, extensión y NoData declarados en cada insumo [F2], geometrías válidas, solape espacial y temporal de los insumos.
5. **Ejecuta sobre copias**: las salidas finales van a una carpeta nueva; el original no se toca. Si la tarea cruza varios programas, de cada etapa se guarda solo su resultado final (el que recibe la siguiente); los pasos intermedios de la etapa quedan temporales dentro del programa y la persona decide si los conserva. Varios vectores finales, en un único contenedor. Las geometrías deben cumplir las reglas de validez de Simple Features [F3].
6. **Valida** con las comprobaciones de la skill (y un control visual: superponer el resultado sobre los datos de entrada).
7. **Reporta** en lenguaje del usuario: qué se hizo, con qué parámetros, qué limitaciones tiene, dónde están los archivos.

## Parámetros y criterios
Tabla de enrutamiento (tarea → skill):

| Si el usuario quiere… | Skill |
|---|---|
| Saber/cambiar el sistema de coordenadas, medir distancias o áreas | `gis-crs-datums-proyecciones` |
| Abrir, convertir o elegir formato (Shapefile, GeoPackage, GeoTIFF, COG, Parquet) | `gis-formatos-y-conversion-de-datos` |
| Limpiar geometrías, duplicados, topología, atributos | `gis-calidad-y-limpieza-de-datos` |
| Ubicar un mapa escaneado o una imagen sin coordenadas | `gis-georreferenciacion` |
| Overlay, buffer, unión, recorte, join espacial | `gis-geoprocesamiento-vectorial` |
| Vecino más cercano, rutas, áreas de servicio | `gis-proximidad-y-redes` |
| Convertir direcciones en coordenadas | `gis-geocodificacion` |
| Superficie continua desde puntos (lluvia, ruido, contaminación) | `gis-interpolacion-espacial` |
| Patrones, clústeres, puntos calientes, densidad | `gis-estadistica-espacial` |
| Dónde y cuántas muestras tomar | `gis-muestreo-espacial` |
| Idoneidad, priorización, ponderación de criterios | `gis-analisis-multicriterio` |
| Reclasificar, álgebra de mapas, estadísticas por zona, mosaico, recorte | `raster-algebra-reclasificacion-zonales`, `raster-mosaico-recorte-remuestreo` |
| Diseñar o exportar un mapa; publicar servicios | `cartografia-diseno-de-mapas`, `cartografia-publicacion-servicios-ogc` |
| Conseguir imágenes de satélite | `teledeteccion-seleccion-y-descarga` |
| Imagen óptica lista para analizar, índices | `teledeteccion-optica-preproceso-indices`, `teledeteccion-correccion-atmosferica-topografica` |
| Corrección atmosférica con el motor de análisis de imagen (FLAASH, QUAC, Landsat reciente) | `teledeteccion-envi-correccion-atmosferica` |
| Firmas espectrales, PCA, mezcla de materiales | `teledeteccion-analisis-espectral` |
| Vegetación, agua, incendios, temperatura | `teledeteccion-vegetacion`, `teledeteccion-agua`, `teledeteccion-severidad-incendios`, `teledeteccion-temperatura-superficial` |
| Cambios entre fechas, series temporales | `teledeteccion-series-temporales-cambios` |
| Radar (inundaciones, nubes persistentes) | `sar-sentinel1-preproceso-inundaciones` |
| Mapa de cobertura / clasificación | `ml-espacial-clasificacion-exactitud`, `ml-espacial-clasificacion-no-supervisada`, `ml-espacial-segmentacion-obia` |
| Predecir una variable continua o usar redes profundas | `ml-espacial-regresion-prediccion`, `ml-espacial-aprendizaje-profundo` |
| Pendiente, relieve, visibilidad, perfiles, volúmenes | `terreno-caracterizacion-superficie`, `terreno-visibilidad-perfiles`, `terreno-volumenes-diferencias-mdt` |
| Cuencas, drenaje, morfometría | `hidrologia-dem-acondicionamiento-cuencas`, `hidrologia-morfometria-cuencas` |
| Susceptibilidad a deslizamientos/inundaciones | `riesgos-susceptibilidad-amenazas` |
| Nubes de puntos LiDAR | `lidar-filtrado-suelo-calidad`, `lidar-terreno-dosel`, `lidar-clasificacion-ml` |
| Fotos de dron | `fotogrametria-drones-planificacion-calidad`, `fotogrametria-procesamiento` |
| Bases de datos espaciales | `gis-postgis-bases-de-datos-espaciales`, `gis-geopackage-spatialite` |
| Documentar datos y procesos | `gis-metadatos-y-linaje` |
| Aprender de un documento largo (norma, informe) sin leerlo entero | `gis-destilado-de-documentos` |
| Elegir con qué programa o motor ejecutar una tarea | `gis-seleccion-de-software-y-motor` |
| Datos de campo con GPS/GNSS, puntos de control | `gis-gnss-y-datos-de-campo` |
| Formularios móviles y levantamiento de campo | `gis-captura-de-campo-formularios` |
| Diseñar el esquema de una base de datos espacial | `gis-modelado-de-geodatabases` |
| Rutas de flota, ubicación de instalaciones, redes de servicios | `gis-logistica-ubicacion-asignacion` |
| Modelos tridimensionales, gemelos digitales, sombras y energía solar, BIM | `gis-gemelos-digitales` |
| Datos en vivo, sensores, geocercas y alertas | `gis-tiempo-real-iot-geocercas` |
| Ubicar lugares mencionados en textos | `gis-nlp-espacial-toponimos` |
| Automatizar un flujo repetible | `gis-automatizacion-flujos` |
| Subsidencia y deformación del terreno (InSAR) | `teledeteccion-insar-subsidencia` |
| Gases atmosféricos (NO2, SO2, CH4, CO) | `teledeteccion-gases-atmosfericos` |
| Suelo desnudo y área construida | `teledeteccion-suelo-y-urbano` |
| Imágenes desplazadas, ortorrectificación, coregistro | `teledeteccion-ortorrectificacion-corregistro` |
| Biomasa y carbono forestal con LiDAR | `lidar-inventario-biomasa-forestal` |
| Clima, precipitación, temperatura en NetCDF | `gis-datos-climaticos-netcdf` |
| Cobertura del suelo y deforestación (flujo completo) | `aplicaciones-cobertura-y-deforestacion` |
| Cultivos, parcelas, vigor y estrés agrícola | `aplicaciones-agricultura-cultivos` |
| No hay herramienta y hay que escribir un script | `gis-scripts-geoespaciales-seguros` |

## Reglas duras
Reglas de decisión previas (elige el insumo y el motor **antes** de procesar):
- **Sensor**: si la zona tiene nubosidad persistente o se necesita observar de noche, **no uses imágenes ópticas**: usa radar (`sar-sentinel1-preproceso-inundaciones`, `teledeteccion-insar-subsidencia`).
- **Volumen y edición**: si los datos vectoriales superan cientos de miles de filas o varias personas editan a la vez, **no uses archivos sueltos** (Shapefile, GeoJSON): recomienda una base espacial multiusuario (`gis-postgis-bases-de-datos-espaciales`) (criterio práctico).
- **Elevación**: para volúmenes de tierra, obras o ver estructuras bajo árboles, **no uses un modelo de elevación global gratuito**: pide LiDAR o fotogrametría con control (`terreno-volumenes-diferencias-mdt`).
- **Motor**: para pocos usuarios y un solo archivo basta una base en archivo (`gis-geopackage-spatialite`); para concurrencia o gran volumen, un servidor.
- **Escala de la herramienta**: elige la tecnología por el problema (volumen, concurrencia, física de la imagen, licencia), no por costumbre.

- **Nunca inventes** coordenadas, códigos EPSG, valores de un índice, fechas de imagen ni resultados. Si no lo mediste o no está en el dato, dilo.
- **Nunca midas áreas ni distancias en grados**; pasa a un CRS proyectado adecuado.
- **Nunca mezcles capas con CRS distinto** sin transformar de forma explícita y documentada.
- **Nunca sobrescribas** datos de entrada.
- Si un dato crítico falta (CRS, fecha, unidad), **detén el flujo y pregunta**; no rellenes con una suposición silenciosa.
- Si no existe una herramienta para el paso, dilo y propón la alternativa; no finjas haberlo hecho.
- **Valida las geometrías que vas a usar, no toda la base**: antes de una operación que combina geometrías (intersección, unión, diferencia, disolver, zonas de influencia) comprueba la validez [F3] **solo del subconjunto** que entra al análisis (el filtro por área de estudio, distrito o atributo). Valida la tabla completa solo si el usuario lo pide. Para áreas, conteos o consultas por atributo no hace falta.
- **Si hay geometrías inválidas, repáralas dentro de la consulta o del proceso, nunca en el dato original**, y dile al usuario cuántas eran: reparar puede cambiar ligeramente la forma y el área.
- **Usa índices y no los anules**: antes de una operación espacial sobre una tabla grande comprueba que exista el índice espacial (y uno por atributo en los filtros frecuentes). Si falta, propón crearlo y espera la confirmación del usuario (es una escritura). No apliques funciones (p. ej. transformar el CRS) a la columna indexada: transforma el otro lado; filtra primero por la caja envolvente. En tablas pequeñas (unas miles de filas) un índice no compensa.
- **Los polígonos con cientos de miles de vértices son un riesgo**: repararlos o intersectarlos puede agotar el tiempo de espera de un servidor remoto. Trabaja por lotes, acota el filtro o procesa en una base local.

## Errores frecuentes
- Empezar a calcular sin abrir los datos (CRS ausente, NoData mal definido, capa vacía).
- Elegir la skill por el nombre del software y no por el problema.
- Entregar un mapa sin decir fecha, fuente, CRS ni limitaciones.
- Confundir "se ejecutó sin error" con "el resultado es correcto".
- Operar sobre geometrías sin comprobar su validez: el motor no avisa y el resultado puede salir mal o la consulta fallar sin mensaje.
- Escribir un filtro que impide usar el índice (función aplicada a la columna indexada) y culpar al tamaño de los datos.

## Validación
- Cada insumo fue abierto y se conoce su CRS, extensión y fecha.
- El resultado se superpone con los insumos y tiene sentido espacial (ubicación, orden de magnitud de áreas y valores).
- La calidad se describe con los elementos de la norma de calidad de datos (exhaustividad, consistencia, exactitud) [F1].
- Los parámetros usados están registrados (para repetir el análisis).
- Se informó explícitamente de las limitaciones y supuestos.

## Qué reportar al usuario
1. Qué se pidió y qué se entregó (en una frase).
2. Datos usados (nombre, fecha, CRS) y los supuestos tomados.
3. Parámetros clave y por qué se eligieron.
4. Resultados con unidades; ruta de los archivos.
5. Limitaciones y siguiente paso recomendado.

## Herramientas
Localiza primero lo que ya existe: `find_tool_for_task`, `list_generated_scripts`, `list_skills`, `search_memory`. Usa la herramienta nativa de geoproceso del
motor disponible antes de escribir código; si hay que escribir un script, valídalo con `validate_script`; si dejó una lección, guárdala con `log_execution` (`memory_note`).
Antes de operar sobre geometrías de una base espacial usa `geometry_preflight` con el filtro del subconjunto: informa geometrías inválidas e índice espacial y no modifica nada.

## Fuentes
- [F1] ISO (2013). ISO 19157:2013 Geographic information — Data quality: elementos y medidas de calidad (exhaustividad, consistencia lógica, exactitud posicional/temática). https://www.iso.org/standard/32575.html — verificado: 2026-10-10 — tipo: estandar
- [F2] GDAL/OGR (vigente). Modelo de datos raster y vectorial: CRS, NoData, geotransformación y metadatos que se deben inspeccionar. https://gdal.org/en/stable/user/raster_data_model.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] OGC (vigente). OGC Simple Feature Access: modelo de geometrías y reglas de validez. https://www.ogc.org/standards/sfa/ — verificado: 2026-10-10 — tipo: estandar
