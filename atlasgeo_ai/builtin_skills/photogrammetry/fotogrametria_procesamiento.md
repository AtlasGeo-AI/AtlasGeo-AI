---
name: fotogrametria-procesamiento
description: >
  Usar para procesar fotografías aéreas (dron/UAV) o terrestres en ortomosaico, MDS/MDT y nube de puntos con el motor
  fotogramétrico disponible: elegir motor, lanzar el trabajo, seguir su estado y entregar productos. Activar cuando el usuario
  mencione: procesar fotos, reconstrucción 3D, ortomosaico, ortofoto, nube densa, MDE desde fotos, estado del trabajo, tarea de
  procesamiento, descargar resultados, fotos de dron.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [fotogrametria, drones]
---

# Fotogrametría: procesamiento de fotos

## Cuándo usar
- Ya existen las fotos (y opcionalmente GCP) y hay que producir ortomosaico, MDS/MDT o nube.
- Para planificar el vuelo y evaluar la calidad con criterios: `fotogrametria-drones-planificacion-calidad`.
- Para georreferenciar una foto aislada o un mapa: `gis-georreferenciacion` (no es fotogrametría de bloque).

## Antes de empezar
Necesitas: **carpeta de fotos** (cuántas, formato, con coordenadas EXIF o sin ellas), **producto deseado**, **calidad** (prueba rápida o entrega final), **CRS de salida**, **puntos de control** (archivo con CRS y elevación),
**carpeta de salida** nueva y **motor disponible** (comprueba cuál está configurado). Si el usuario no sabe qué motor tiene, **verifica la disponibilidad** (herramientas de comprobación) y explica qué falta; no intentes programar el procesamiento a mano.
Si hay **menos de unas decenas de fotos** o poco traslape, **avisa** de que la reconstrucción puede fallar (criterio práctico).

## Flujo recomendado
1. **Elegir motor**: motor abierto en servidor si hay un nodo accesible; motor comercial si hay licencia y está configurado.
2. **Comprobar el motor** y la licencia/servidor; si no está disponible, informar el error exacto.
3. **Revisar las fotos**: número, formato, metadatos de posición; descartar borrosas.
4. **Lanzar el procesamiento** con parámetros acordes al producto (calidad media por defecto; alta para entrega final) y registrar el identificador del trabajo.
5. **Seguir el estado** sin sondeos agresivos; esperar los estados `running`, `done`, `error`, `cancelled`, `stalled`.
6. **Si falla**, leer el log del trabajo: causas comunes son cámaras no alineadas (poco traslape) o memoria insuficiente.
7. **Descargar/ubicar productos** y registrar el reporte de calidad.
8. **Pasar a análisis**: MDT/MDS a terreno (`terreno-caracterizacion-superficie`), nube a LiDAR (`lidar-filtrado-suelo-calidad`), ortomosaico a cartografía.

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Calidad de prueba vs entrega | Prueba: calidad baja o media para verificar alineación; entrega: calidad alta (criterio práctico) |
| Resolución de productos | No más fina que el GSD (ver `fotogrametria-drones-planificacion-calidad`) [F1] |
| CRS de salida | UTM local o el oficial del país; declararlo en el reporte [F1] |
| Estado de trabajo | Un trabajo largo (minutos a horas): consultar con intervalos, no en bucle apretado (criterio práctico) |

## Reglas duras
- **Nunca** modifiques las fotos originales; toda salida va a una carpeta nueva.
- **No** sobrescribas un proyecto existente salvo orden explícita.
- **No** repitas un proceso fallido igual: cambia parámetros o corrige datos.
- **No** reportes exactitud sin puntos de chequeo independientes.
- Si el motor no está disponible, **detente y explica qué falta**.

## Errores frecuentes
- "Cámaras no alineadas": falta traslape o fotos de mala calidad.
- Modelo deformado (cuenco) sin control: pocos GCP o mal repartidos.
- Memoria insuficiente en calidad alta: bajar calidad o dividir el bloque.
- CRS de GCP distinto del del proyecto.
- Descargar resultados antes de que el trabajo termine.

## Validación
- Reporte de calidad con traslape, error de reproyección y errores de GCP.
- Puntos de chequeo independientes: RMSE horizontal y vertical.
- Inspección visual del ortomosaico (juntas, bordes, vegetación) y del MDS (hoyos, picos).
- Interpretación del reporte de calidad según la guía del motor [F2]; vigila la deformación sistemática en forma de cúpula o cuenco [F3] y el número y ubicación de los GCP [F4].

## Qué reportar al usuario
Motor y parámetros, número de fotos reconstruidas, tiempo, productos con CRS y resolución, calidad medida con puntos de chequeo, problemas y rutas de salida.

## Herramientas
AtlasGeo: motor abierto — `start_reconstruction(images_dir, options)`, `get_task_status`, `get_task_output`, `download_outputs`, `cancel_task`, `remove_task`, `list_tasks`.
Motor comercial — empieza por `metashape_check` (versión, licencia y si la ventana del usuario está conectada) y `metashape_project_info` (qué ya existe en el proyecto: no repitas etapas hechas).
- Todo de una vez: `process_photos(photos_dir, output_dir, name, quality, products, crs_epsg, multispectral)`.
- Paso a paso (reanudar, cambiar parámetros de una sola etapa): `metashape_run_stage(stage, project, ...)` con `add_photos`, `align`, `optimize`, `depth_maps`, `point_cloud`, `mesh`, `texture`, `dem`, `orthomosaic`, `classify_ground`, `export`.
- Control: `metashape_import_markers` (deja puntos de chequeo con `check_points`), `metashape_detect_markers`, y mide con `metashape_quality` (RMSE de control y de chequeo, error de reproyección).
- Multiespectral: `metashape_calibrate_reflectance` antes del ortomosaico; `metashape_export_index` / `metashape_export_bands`.
- Productos que ya existen: `metashape_import_raster`. Lo que no cubra una tool: `search_metashape_api` → `get_metashape_api_details` → `call_metashape_method`.
- Seguimiento: `get_job_status`, `list_jobs`, `cancel_job`.
Si el proceso dejó una lección o un error que recordar, guárdalo con `log_execution`.

## Fuentes
- [F1] OpenDroneMap (vigente). Documentación de procesamiento, argumentos y resolución limitada por el GSD. https://docs.opendronemap.org/arguments/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] WebODM (vigente). Interpretación de reportes de calidad. https://docs.webodm.net/references/quality-reports — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] James, M. R. y Robson, S. (2014). Mitigating systematic error in topographic models derived from UAV and ground-based image networks. Earth Surface Processes and Landforms 39(10):1413–1420. https://doi.org/10.1002/esp.3609 — verificado: 2026-10-10 — tipo: paper
- [F4] Sanz-Ablanedo, E. et al. (2018). Accuracy of unmanned aerial vehicle (UAV) and SfM photogrammetry survey as a function of the number and location of ground control points used. Remote Sensing 10(10):1606. https://doi.org/10.3390/rs10101606 — verificado: 2026-10-10 — tipo: paper
