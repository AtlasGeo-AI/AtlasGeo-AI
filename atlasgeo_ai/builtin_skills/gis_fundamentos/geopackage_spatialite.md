---
name: gis-geopackage-spatialite
description: >
  Usar para trabajar con bases de datos espaciales de archivo (GeoPackage y SpatiaLite/SQLite): crear tablas, índices espaciales,
  consultas SQL espaciales, unir varias bases y mantenerlas rápidas, sin necesitar un servidor. Activar cuando el usuario
  mencione: GeoPackage, gpkg, SpatiaLite, SQLite espacial, base de datos en archivo, consulta SQL sobre capas, índice espacial,
  ATTACH, mod_spatialite, tabla muy lenta, varias capas en un solo archivo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [bases-de-datos, gis-fundamentos]
---

# GeoPackage y SpatiaLite (bases espaciales en archivo)

## Cuándo usar
- Datos de tamaño medio (miles a decenas de millones de entidades) en un solo archivo, sin servidor.
- Entrega de varias capas con atributos y estilos, o consultas SQL rápidas sobre capas locales.
- Si hay muchos usuarios escribiendo a la vez o necesidades de servidor, usa `gis-postgis-bases-de-datos-espaciales`.

## Antes de empezar
Confirma: **ruta del archivo**, si es **GeoPackage** (estándar OGC) o **SpatiaLite** (extensión de SQLite con sus propias funciones), **cuántas entidades**, y si la
operación **escribe** o solo lee. Si el usuario no sabe qué tiene, inspecciona las tablas de metadatos del archivo (`gpkg_contents` en GeoPackage; `geometry_columns` en SpatiaLite) [F1][F2].

## Flujo recomendado
1. **Listar** tablas/capas, tipo de geometría, SRID y número de filas.
2. **Revisar el índice espacial** de cada capa grande: en GeoPackage es un índice R-tree opcional; en SpatiaLite se crea explícitamente; sin él, los filtros espaciales recorren toda la tabla [F1][F2].
3. **Consultar con filtro de caja primero** (envolvente) y luego con el predicado exacto; limitar con `LIMIT` cuando se explora [F2].
4. **Mantener un SRID por columna**; transformar con la función de reproyección en la consulta, no a mano.
5. **Escribir en transacciones**; no editar el mismo archivo desde dos procesos.
6. **Unir varias bases** con `ATTACH DATABASE` en lugar de copiar tablas [F3].
7. **Compactar** (`VACUUM`) tras borrados grandes y recrear/actualizar el índice si cambió mucho.

## Parámetros y criterios
| Tema | GeoPackage | SpatiaLite |
|---|---|---|
| Estándar | OGC GeoPackage; abierto y portable [F1] | Extensión de SQLite con funciones `ST_*` propias [F2] |
| Índice espacial | R-tree vía tablas `rtree_<tabla>_<columna>` (si está habilitado) [F1] | `CreateSpatialIndex` por columna [F2] |
| Geometría | Formato binario GeoPackage (cabecera + WKB) [F1] | BLOB propio de SpatiaLite; **no** es intercambiable con el de GeoPackage sin convertir [F2] |
| Metadatos | `gpkg_contents`, `gpkg_geometry_columns`, `gpkg_spatial_ref_sys` [F1] | `geometry_columns`, `spatial_ref_sys` [F2] |

## Reglas duras
- **No** ejecutes `DROP`/`DELETE` sin `WHERE` ni sin confirmación explícita del usuario.
- **No** mezcles funciones de SpatiaLite sobre geometrías GeoPackage sin convertirlas; falla o da resultados vacíos.
- **No** abras el mismo archivo en escritura desde dos programas a la vez.
- **Siempre** limita (`LIMIT`) las exploraciones sobre tablas grandes.
- Haz copia del archivo antes de operaciones destructivas.

## Errores frecuentes
- Consulta lenta por falta de índice espacial o por aplicar una función a la columna en el `WHERE` (impide usarlo).
- La extensión de SpatiaLite no carga (biblioteca nativa no encontrada en la ruta del sistema); es un problema de entorno, no de la consulta.
- Unir tablas con SRID distinto sin transformar.
- Archivo bloqueado ("database is locked") por otra aplicación abierta en escritura.

## Validación
- Conteos y extensión por tabla coinciden con el origen tras una carga.
- Consultas espaciales usan el índice (revisa el plan de consulta con `EXPLAIN QUERY PLAN`).
- Todas las geometrías son válidas y comparten el SRID declarado.

## Qué reportar al usuario
Tablas creadas o modificadas (con filas y SRID), índices creados, tiempo de la consulta principal y cualquier limitación (p. ej. concurrencia).

## Herramientas
El gateway expone herramientas de base espacial (`spatial_db_list`, `spatial_db_schema`, `spatial_db_query`, `spatial_db_create_index`, `spatial_db_extent`): úsalas antes de
escribir SQL a mano.

## Fuentes
- [F1] OGC (vigente). GeoPackage Encoding Standard: tablas de contenido, geometrías y extensión R-tree. https://www.geopackage.org/ — verificado: 2026-10-10 — tipo: estandar
- [F2] SpatiaLite (vigente). Documentación: funciones SQL espaciales, índices y metadatos. https://www.gaia-gis.it/fossil/libspatialite/index — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] SQLite (vigente). ATTACH DATABASE y transacciones. https://www.sqlite.org/lang_attach.html — verificado: 2026-10-10 — tipo: doc-oficial
