---
name: cartografia-publicacion-servicios-ogc
description: >
  Usar para publicar o consumir datos geoespaciales por servicios estándar: mapas web (WMS/WMTS), entidades (WFS/OGC API Features),
  teselas, COG y catálogos STAC; y para preparar los datos para ello. Activar cuando el usuario mencione: publicar mapa en web,
  WMS, WFS, WMTS, geoservicio, servicio de mapas, API de entidades, teselas, visor web, servidor de mapas, compartir capas,
  consumir un servicio de otra institución.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [cartografia, interoperabilidad]
---

# Publicación y consumo de servicios geoespaciales (OGC)

## Cuándo usar
- Compartir capas para que otros las consuman sin copiar archivos.
- Consumir un servicio de una institución en el análisis o en el mapa.
- Preparar datos grandes para una visualización web fluida.

## Antes de empezar
Define: **quién consumirá** (equipo, público), **qué necesita** (solo ver = servicio de mapas; descargar/consultar entidades = servicio de entidades; analizar rasters = COG/STAC), **datos** (tamaño, actualización),
**seguridad y licencia** (¿público o restringido?), y **CRS** de los clientes (la web suele usar EPSG:3857 para teselas y EPSG:4326 en servicios de entidades). Si el usuario no sabe, recomienda por la tabla.

## Flujo recomendado
1. **Elegir el servicio** según la necesidad (tabla).
2. **Preparar los datos**: validar geometrías, CRS declarado, simbología y metadatos; para rasters, crear COG con vistas reducidas [F3].
3. **Elegir el CRS de publicación** y los niveles de escala; para teselas, definir esquema de teselado y zoom máximo.
4. **Configurar la capa** en el servidor (nombre, título, resumen, extensión, estilos).
5. **Probar** con clientes distintos (visor web y cliente de escritorio): petición de capacidades, mapa, información por clic.
6. **Documentar** URL, capas, CRS, licencia y contacto en los metadatos.
7. **Monitorear**: caducidad de datos y límite de uso.

## Parámetros y criterios
| Necesidad | Servicio |
|---|---|
| Ver un mapa renderizado (imagen) | WMS [F1] |
| Ver mapa con teselas pre-generadas (rápido en web) | WMTS o teselas vectoriales [F2] |
| Consultar o descargar entidades vectoriales | WFS u OGC API Features [F4] |
| Analizar rasters sin descargar todo el archivo | COG en almacenamiento HTTP [F3] |
| Descubrir imágenes de satélite por fecha y área | Catálogo STAC [F5] |

## Reglas duras
- **No** publiques datos con restricción de licencia ni datos personales.
- **No** publiques sin metadatos mínimos (fuente, fecha, CRS, contacto).
- **No** asumas el CRS del cliente; declara los CRS admitidos.
- Si consumes un servicio, **cita la fuente y respeta los límites** de uso y la licencia.

## Errores frecuentes
- Capas pesadas servidas sin pirámides ni teselas (lentitud).
- Eje X/Y invertido en peticiones WFS con CRS geográficos.
- Mezclar CRS entre capas del cliente sin reproyectar en el servidor.
- Servicio sin límite de entidades por petición.

## Validación
- La petición de capacidades devuelve la capa con extensión y CRS correctos.
- La capa se ve igual en dos clientes distintos.
- La información por clic devuelve atributos esperados.
- Tiempos de carga aceptables a las escalas objetivo.

## Qué reportar al usuario
URL(s) del servicio, capas y CRS admitidos, formato(s), licencia, límites, y cómo conectarlas desde un cliente.

## Herramientas
Servidores de mapas y de catálogos disponibles; para consumo, herramientas de búsqueda de catálogo (`search_stac`) y descarga recortada (`download_assets`) en el flujo de teledetección (`teledeteccion-seleccion-y-descarga`).

## Fuentes
- [F1] OGC (vigente). Web Map Service (WMS). https://www.ogc.org/standards/wms/ — verificado: 2026-10-10 — tipo: estandar
- [F2] OGC (vigente). Web Map Tile Service (WMTS). https://www.ogc.org/standards/wmts/ — verificado: 2026-10-10 — tipo: estandar
- [F3] Cloud Optimized GeoTIFF (vigente). Definición y uso de COG. https://cogeo.org/ — verificado: 2026-10-10 — tipo: guia
- [F4] OGC (vigente). OGC API — Features. https://www.ogc.org/standards/ogcapi-features/ — verificado: 2026-10-10 — tipo: estandar
- [F5] STAC (vigente). SpatioTemporal Asset Catalog: especificación. https://stacspec.org/en — verificado: 2026-10-10 — tipo: estandar
