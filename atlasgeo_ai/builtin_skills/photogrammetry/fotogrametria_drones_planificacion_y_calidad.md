---
name: fotogrametria-drones-planificacion-calidad
description: >
  Usar para planificar vuelos con dron, usar puntos de control (GCP), elegir parámetros de procesamiento y juzgar la calidad
  del resultado (ortomosaico, MDS, MDT, nube densa). Activar cuando el usuario mencione: dron, UAV, UAS, fotogrametría, SfM,
  ortomosaico, ortofoto, traslape, GCP, puntos de control, RTK, reporte de calidad, error de reproyección, modelo con huecos o
  deformado, planificar un vuelo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [fotogrametria, drones, calidad]
---

# Fotogrametría con drones: planificación, procesamiento y calidad

## Cuándo usar
- Antes del vuelo: definir traslape, patrón de vuelo y puntos de control para el producto que se necesita.
- Al lanzar el procesamiento: elegir la calidad y las opciones según el producto (solo ortomosaico vs. modelo 3D).
- Después: decidir si el resultado es utilizable, qué falló y qué repetir.

## Antes de empezar
Necesitas: **producto buscado** (ortomosaico, MDS/MDT, modelo 3D), **área y relieve**, **altura de vuelo y cámara** (define el GSD, tamaño de píxel en el terreno), **tipo de superficie** (texturizada o uniforme: agua, nieve, cultivos),
**existencia de GCP o de GNSS de precisión (RTK/PPK)** y **exactitud exigida**. Si el usuario no sabe qué altura volar, parte del **GSD** que necesita (resolución del producto) y calcula la altura con la cámara. Si no hay GCP ni RTK/PPK,
**avisa** de que la exactitud absoluta será de metros y solo la relativa será buena.

## Flujo recomendado
1. **Definir el producto**: ortomosaico 2D, MDS/MDT (2.5D) o modelo 3D completo. De eso depende el patrón de vuelo [F1].
2. **Planificar el vuelo**: traslape y ángulo de cámara según el producto (tabla). En terreno complejo, más traslape [F1].
3. **Colocar GCP** antes del vuelo, repartidos por toda el área y a distintas alturas [F2].
4. **Capturar** con luz estable; evitar sombras duras y reflejos cuando sea posible (criterio práctico).
5. **Revisar fotos**: eliminar borrosas o con sol directo en la lente antes de procesar.
6. **Procesar** con parámetros acordes al producto (`start_reconstruction` en AtlasGeo) y archivo de GCP bien formado [F2][F3].
7. **Leer el reporte de calidad** y verificar con puntos de chequeo **no** usados en el ajuste [F4].
8. **Entregar** con CRS, resolución y error estimado declarados.

## Parámetros y criterios
**Traslape y patrón de vuelo** (valores de la guía de OpenDroneMap) [F1]

| Producto | Patrón | Traslape |
|---|---|---|
| Modelo 3D completo | Nadir | 60% [F1] |
| Modelo 3D completo | Malla cruzada con cámara a 45° | 70–80% [F1] |
| Ortomosaico / MDS (2D y 2.5D) | Casi nadir (5–10° fuera de nadir) | 70–80% [F1] |
| Terreno complejo (edificios, vegetación) | Casi nadir | 80–83% [F1] |
| Terreno simple | Casi nadir | ≈ 70% [F1] |

**Puntos de control (GCP)** [F2]

| Aspecto | Recomendación |
|---|---|
| Cantidad | Mínimo 5; para proyectos grandes, 8–10 [F2] |
| Visibilidad | Cada GCP debe verse en al menos 5 imágenes [F2] |
| Posición | A 10–30 m del perímetro del proyecto, según el traslape [F2] |
| Reparto | Uniforme, con esquinas y centro, en zonas altas y bajas [F2] |
| Archivo | Línea 1 con la proyección (EPSG, PROJ o UTM WGS84); luego `geo_x geo_y geo_z im_x im_y image_name [gcp_name]` [F2] |
| Elevación | No usar NaN; si falta, 0.0 [F2] |

**Parámetros de ODM relevantes (valores por defecto vigentes)** [F3]

| Argumento | Defecto | Cuándo cambiarlo |
|---|---|---|
| `--feature-quality` | high [F3] | Bajar si falta memoria o el vuelo es de prueba |
| `--min-num-features` | 10000 [F3] | Subir en superficies con poca textura (agua, pasto, techos lisos) |
| `--pc-quality` | medium [F3] | Subir para nube más densa si hay RAM y tiempo |
| `--dem-resolution` | 5 cm/pixel, limitado por el GSD [F3] | No pedir más fino que el GSD: no aporta |
| `--orthophoto-resolution` | 5 cm/pixel, limitado por el GSD [F3] | Igual que el anterior |
| `--fast-orthophoto` | false [F3] | Solo para vista rápida: omite la reconstrucción densa |
| `--dsm` / `--dtm` | false [F3] | Activar según el producto; MDS con filtro progresivo, MDT con filtro morfológico simple [F3] |
| `--auto-boundary` | false [F3] | Activar para recortar bordes sin cobertura buena |

**Lectura del reporte de calidad (WebODM)** [F4]

| Indicador | Criterio |
|---|---|
| Imágenes reconstruidas | Deben ser casi todas; muchas no reconstruidas indican poco traslape o fotos malas [F4] |
| Mínimo reconstruido (Reconstructed Min.) | Debe ser mayor que 50; valores menores sugieren falta de buenas características [F4] |
| Cobertura de fotos | Buscar la mayor área posible con 5 o más fotos por zona [F4] |
| Error de reproyección | Cuanto menor, mejor; se informa en pixeles normalizados, pixeles y angular [F4] |
| Errores GCP/GPS | Dan una estimación; no sustituyen a puntos de chequeo independientes [F4] |

## Reglas duras
- **Nunca** declares exactitud absoluta si no la mediste con puntos de chequeo independientes.
- **Nunca** pidas una resolución de producto menor que el GSD real [F3].
- **Nunca** modifiques las fotos originales; las salidas van a una carpeta nueva.
- **No** proceses sin comprobar la calidad de las fotos (desenfoque, exposición, metadatos de posición).
- Si falta el CRS de los GCP o su elevación, **detén y pregunta**.

## Errores frecuentes
- **Traslape insuficiente** sobre árboles o edificios: huecos y deformaciones en el modelo [F1].
- **GCP mal formados** (orden de columnas, CRS equivocado, NaN en Z): la reconstrucción falla o el modelo queda desplazado [F2].
- **GCP visibles en pocas fotos** o clavados en una sola zona: no controlan la deformación (efecto de "cuenco") [F2].
- **Pedir resolución menor que el GSD**: el archivo crece y no hay más información [F3].
- **Usar solo los GCP para validar**: el error de los GCP usados en el ajuste es optimista; se requieren puntos de chequeo aparte [F4].
- **Superficies sin textura** (agua, nieve, cultivos uniformes, techos lisos): pocas características, huecos; aumentar traslape y características mínimas [F3][F4].
- **Mezclar CRS** del archivo de GCP con el del proyecto sin avisar.

## Validación
1. Reporte de calidad completo guardado con el producto.
2. Comparar contra **puntos de chequeo independientes** (no usados como GCP) y calcular RMSE horizontal y vertical [F4].
3. Inspección visual del ortomosaico en juntas de imágenes, bordes de edificios y vegetación.
4. Para uso cartográfico formal, contrastar con los estándares de exactitud posicional vigentes (ASPRS 2024 incluye adendas para fotogrametría y UAS) [F5].

## Qué reportar al usuario
GSD y traslape logrados, número de fotos reconstruidas, número de GCP y de puntos de chequeo, RMSE horizontal y vertical contra chequeo, resolución y CRS de los productos, zonas con baja calidad y rutas de salida.

## Herramientas
Para el procesamiento, ver `fotogrametria-procesamiento` (selección del motor y ejecución). Herramientas de AtlasGeo: `start_reconstruction`, `get_task_status`, `get_task_output`, `download_outputs` y `list_tasks` (motor abierto);
`list_photos`, `process_photos`, `get_job_status`, `metashape_import_markers` (GCP y puntos de chequeo) y `metashape_quality` (RMSE de control y de chequeo, error de reproyección) (motor comercial, si está configurado). Al terminar, si dejó una lección, `log_execution`. Productos resultantes se cargan en el geoproceso con `find_tool_for_task`.

## Fuentes
- [F1] OpenDroneMap (vigente). Flight Planning. https://docs.opendronemap.org/flying/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] OpenDroneMap (vigente). Ground Control Points. https://docs.opendronemap.org/gcp/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] OpenDroneMap (vigente). Arguments (valores por defecto). https://docs.opendronemap.org/arguments/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] WebODM (vigente). Interpreting Quality Reports. https://docs.webodm.net/references/quality-reports — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] ASPRS (2024). Positional Accuracy Standards for Digital Geospatial Data, Edition 2, Version 2: adendas de lidar, fotogrametría, UAS y oblicuas (resumen del anuncio). https://amerisurv.com/2024/06/28/asprs-positional-accuracy-standards-for-digital-geospatial-data-2024-announced/ — verificado: 2026-10-10 — tipo: guia
