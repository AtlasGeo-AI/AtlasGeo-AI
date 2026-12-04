---
name: gis-seleccion-de-software-y-motor
description: >
  Usar para decidir QUÉ programa o motor emplear en cada tarea geoespacial y cuándo conviene o no: escritorio SIG (ArcGIS Pro,
  QGIS), análisis de imagen (ENVI), LiDAR (PDAL), fotogrametría (Metashape, OpenDroneMap) y bases de datos espaciales
  (PostGIS, SpatiaLite). Activar cuando el usuario mencione: qué software uso, QGIS o ArcGIS, ENVI, Metashape u ODM, PostGIS o
  SpatiaLite, licencia, mejor herramienta para, comparar programas, qué motor.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, herramientas]
menciona_software: true
---

# Selección de software y motor de procesamiento

> Esta es la **única skill que nombra programas a propósito**. Las demás describen el método sin ataduras;
> aquí se decide con qué motor ejecutarlo. Si hay más de un motor válido, **recomienda y explica el porqué**; no impongas.

## Cuándo usar
- El usuario pregunta con qué programa hacer algo, o pide comparar opciones.
- La tarea puede resolverse con varios motores y hay que elegir por volumen, licencia, física de la imagen o concurrencia.
- Antes de delegar a un experto/subagente: para saber a cuál corresponde.

## Antes de empezar
Averigua (pregunta si falta): **qué tarea exacta** (la skill del dominio la define), **qué software tiene instalado o licenciado el usuario** (`gateway_health`, `list_components`), **volumen y número de usuarios**, **si necesita
repetir el proceso** (automatización) y **restricciones de licencia o de red**. Nunca asumas que el usuario tiene un programa de pago.

## Flujo recomendado
1. **Identifica el tipo de tarea** (vectorial, imagen satelital, nube de puntos, fotos de dron, base de datos).
2. **Consulta la tabla** y elige el motor primario; si no está disponible, el alternativo.
3. **Comprueba disponibilidad real**: herramientas expuestas por el gateway (`find_tool_for_task`) y estado (`gateway_health`); no ofrezcas un motor que no está conectado.
4. **Respeta las sesiones únicas**: algunos motores admiten una sola sesión o licencia; no lances trabajos concurrentes sobre ellos (`atlasgeo_experts` indica si están ocupados).
5. **Prefiere la herramienta nativa** del motor antes de escribir código (`gis-scripts-geoespaciales-seguros`).
6. **Declara tu elección** al usuario con la razón y la alternativa.

## Parámetros y criterios
| Motor | Cuándo usarlo | Evitarlo para | Fuente |
|---|---|---|---|
| ArcGIS Pro | Análisis de redes complejo, geoestadística, GIS 3D y BIM, flujos de aprendizaje profundo y automatización con ArcPy; requiere licencia | Servidores web o bases abiertas sin licencias del fabricante | [F1][F2] |
| QGIS | Geoproceso ágil, mapas temáticos, análisis hidrológico y de terreno vía sus proveedores de algoritmos, scripts con PyQGIS; sin costo de licencia | Física de imagen satelital en bruto muy especializada | [F3][F4] |
| ENVI | Corrección atmosférica avanzada, calibración de sensores, análisis hiperespectral y desmezcla espectral; licencia comercial; sesión única | Edición vectorial fina o diseño de bases relacionales | [F5] |
| PDAL (LiDAR) | Clasificación y filtrado de nubes de puntos, MDT/MDS, métricas forestales; sin licencia | Cuando solo hay fotos ópticas sin nube de elevación | [F6] |
| Metashape | Fotogrametría comercial de alta gama con control terrestre y mallas texturizadas; licencia | Procesamiento masivo automatizado en servidores sin licencia | [F7] |
| OpenDroneMap | Ortomosaicos, nubes y MDE automatizados en contenedores y servidores, sin costo de licencia | Modelos fotorrealistas de calidad cinematográfica | [F8] |
| SpatiaLite / GeoPackage | Consultas SQL espaciales en proyectos locales de un solo archivo y pocos usuarios | Producción multiusuario o de alta concurrencia | [F9] |
| PostGIS | Datos masivos centralizados, muchos editores a la vez, índices espaciales avanzados | Análisis rápidos de un solo uso sin necesidad de servidor | [F10] |
| Google Colab | Python pesado sin gastar el equipo del usuario: estadística espacial, entrenar modelos (GPU en la cuenta gratuita si hay cupo), Earth Engine en Python; máquina efímera de la cuenta del usuario | Datos locales muy grandes (hay que subirlos), trabajos de más de unas horas o que no toleran que la máquina se apague | [F11] |

**Reglas de decisión transversales**
- Nubosidad persistente o necesidad de observar de noche: radar, no imágenes ópticas (`sar-sentinel1-preproceso-inundaciones`).
- Muchas filas o edición concurrente: base espacial de servidor (`gis-postgis-bases-de-datos-espaciales`) (criterio práctico).
- Volúmenes de tierra o estructuras bajo árboles: LiDAR o fotogrametría con control, no modelos de elevación globales.
- Proceso repetible por lotes: motor con interfaz de scripts o línea de comandos (`gis-automatizacion-flujos`).
- Cálculo pesado en Python sin herramienta nativa y equipo modesto: máquina remota (`colab_run_code`), con los datos leídos desde la nube cuando se pueda (criterio práctico).

## Reglas duras
- **Nunca** impongas un programa: ofrece el principal y una alternativa.
- **Nunca** propongas un motor que el gateway no tiene conectado sin avisar de que hay que instalarlo.
- **Nunca** lances dos trabajos a la vez sobre un motor de sesión única.
- **No** recomiendes software de pago como único camino si existe una alternativa abierta suficiente.
- Si el usuario ya trabaja con un programa, **respétalo** salvo que no pueda resolver la tarea.

## Errores frecuentes
- Elegir por costumbre y no por volumen, concurrencia o física del dato.
- Usar un motor de escritorio como base de datos multiusuario.
- Pedir procesamiento masivo en un motor con licencia de sesión única.
- Ignorar que la herramienta no está disponible en la instalación del usuario.

## Validación
- El motor elegido tiene la herramienta necesaria expuesta (se comprobó).
- La elección se justificó con volumen, licencia o física de la tarea.
- Se ofreció alternativa cuando el motor primario no estaba disponible.

## Qué reportar al usuario
Motor elegido y razón, alternativa, requisitos (licencia, instalación), si hay sesión única y el siguiente paso.

## Herramientas
`find_tool_for_task`, `gateway_health`, `list_components`, `atlasgeo_experts` (quién está libre u ocupado) y la skill del dominio correspondiente.

## Fuentes
- [F1] Esri (vigente). ArcGIS Pro: documentación del producto (análisis de redes, 3D, geoestadística, aprendizaje profundo). https://pro.arcgis.com/en/pro-app/latest/get-started/get-started.htm — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Esri (vigente). ArcPy: qué es y cómo automatizar geoproceso. https://pro.arcgis.com/en/pro-app/latest/arcpy/get-started/what-is-arcpy-.htm — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] QGIS (vigente). Marco de procesamiento y proveedores de algoritmos. https://docs.qgis.org/latest/en/docs/user_manual/processing/index.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] QGIS (vigente). Guía del desarrollador de PyQGIS. https://docs.qgis.org/latest/en/docs/pyqgis_developer_cookbook/index.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] NV5 Geospatial (vigente). ENVI: producto y capacidades de análisis de imagen e hiperespectral. https://www.nv5geospatialsoftware.com/Products/ENVI — verificado: 2026-10-10 — tipo: doc-oficial
- [F6] PDAL (vigente). Documentación: lectura, filtros y escritura de nubes de puntos. https://pdal.io/en/stable/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F7] Agisoft (vigente). Metashape Professional: características. https://www.agisoft.com/features/professional-edition/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F8] OpenDroneMap (vigente). Documentación del proyecto. https://docs.opendronemap.org/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F9] SpatiaLite (vigente). Documentación: SQL espacial sobre SQLite. https://www.gaia-gis.it/fossil/libspatialite/index — verificado: 2026-10-10 — tipo: doc-oficial
- [F10] PostGIS (vigente). Documentación: tipos, índices y rendimiento. https://postgis.net/docs/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F11] Google (vigente). Colaboratory: preguntas frecuentes (recursos, límites de uso y duración de las máquinas). https://research.google.com/colaboratory/faq.html — verificado: 2026-12-03 — tipo: doc-oficial
