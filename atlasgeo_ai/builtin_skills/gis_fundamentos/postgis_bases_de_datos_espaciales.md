---
name: gis-postgis-bases-de-datos-espaciales
description: >
  Usar para diseñar, consultar y optimizar bases de datos espaciales PostGIS: elegir geometry o geography, SRID, índices GiST/BRIN,
  validez de geometrías, consultas lentas con polígonos grandes (ST_Subdivide) y mantenimiento (VACUUM ANALYZE, CLUSTER). Activar
  cuando el usuario mencione: PostGIS, PostgreSQL, SQL espacial, índice espacial, ST_Intersects, consulta lenta, geometría inválida,
  ST_MakeValid, SRID, geography, carga masiva, miles de polígonos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [bases-de-datos, gis-fundamentos]
---

# PostGIS: modelado, consultas y rendimiento

## Cuándo usar
- Al crear tablas espaciales o cargar datos masivos.
- Cuando una consulta espacial tarda demasiado o devuelve resultados raros (geometrías inválidas, SRID distinto).
- Antes de ejecutar operaciones de escritura con el MCP: validar el esquema y los SRID.

## Antes de empezar
Necesitas: **conexión o base** a usar (y si es de producción), **esquema y tablas** implicadas, **SRID** de cada tabla, **tipo de operación** (lectura, escritura, carga, cambio de esquema) y **volumen**. Antes de una escritura o un cambio de esquema,
**confirma con el usuario** cuál es la base y que existe copia. Si el usuario describe una tabla por su nombre pero no sabe el SRID o las columnas, **inspecciona el esquema**; no lo supongas. Para bases en archivo sin servidor: `gis-geopackage-spatialite`.

## Flujo recomendado
1. **Inspeccionar** el esquema: `list_spatial_layers` (SRID y tipo geométrico) y `get_table_schema`.
2. **Fijar el SRID** de cada tabla y transformar con `ST_Transform` si los SRID difieren: toda operación entre pares exige SRID iguales [F1].
3. **Elegir el tipo**: `geometry` para datos locales con cálculo plano; `geography` para extensiones continentales o globales con
   distancias reales sobre la esfera [F1].
4. **Validar geometrías** (`ST_IsValid`, `ST_IsValidDetail`) y repararlas con `ST_MakeValid` antes de operaciones de superposición [F1].
5. **Crear el índice espacial** (GiST por defecto) y, tras una carga masiva, ejecutar `VACUUM ANALYZE` [F1][F2].
6. **Escribir consultas que usen el índice**: filtrar con el operador de caja envolvente `&&` o con funciones `ST_*` que lo usen [F2].
7. **Medir**: revisar el plan con `EXPLAIN (ANALYZE)` y confirmar el uso del índice.
8. **Documentar** cambios de esquema, índices creados y SRID en el job.

## Parámetros y criterios
**Elección de tipo** [F1]

| Situación | Tipo | Razón |
|---|---|---|
| Datos locales o regionales en una proyección | geometry | Cálculo cartesiano plano, más rápido y con más funciones [F1] |
| Datos globales o continentales, distancias reales | geography | Modelo esférico; la ruta más corta es un arco de círculo máximo [F1] |
| geography con coordenadas proyectadas en metros | No admitido | geography solo acepta sistemas geodésicos (longitud/latitud) [F1] |

**Índices espaciales** [F1]

| Índice | Cuándo | Sintaxis |
|---|---|---|
| GiST | Opción estándar para casi todo | `CREATE INDEX nombre ON tabla USING GIST (geom);` [F1] |
| GiST concurrente | Producción, para no bloquear escrituras | `CREATE INDEX CONCURRENTLY nombre ON tabla USING GIST (geom);` [F1] |
| BRIN | Tablas muy grandes, ordenadas espacialmente y casi estáticas; creación mucho más rápida y tamaño mucho menor | `CREATE INDEX nombre ON tabla USING BRIN (geom);` [F1] |
| SP-GiST | Alternativa cuando GiST rinde poco | `CREATE INDEX nombre ON tabla USING SPGIST (geom);` [F1] |

**Rendimiento** [F2][F3]

| Problema | Técnica |
|---|---|
| Pocas filas pero con geometrías enormes: el planificador elige un barrido secuencial | Guardar una columna con la caja envolvente y consultar contra ella, o desactivar temporalmente `enable_seqscan` [F2] |
| Tabla de lectura intensiva con un índice dominante | `CLUSTER` para reordenar físicamente según el índice (la columna geométrica debe ser NOT NULL) [F2] |
| Geometrías 3D/4D consultadas con funciones 2D | Convertir una vez con `ST_Force2D` para evitar la conversión en cada consulta [F2] |
| Después de cargas masivas o muchos cambios | `VACUUM ANALYZE` para que el planificador use bien los índices [F2] |
| Polígonos grandes y complejos en uniones espaciales | `ST_Subdivide` (mínimo 5 vértices máximos por parte) reduce los "aciertos" del índice y el trabajo de reverificación [F3] |

## Reglas duras
- **Nunca** ejecutes `DROP`, `TRUNCATE` ni `DELETE`/`UPDATE` sin `WHERE` sin **confirmación explícita** del usuario.
- **Nunca** ejecutes escrituras sobre una base sin saber a qué base apuntas.
- **Siempre** limita (`LIMIT`) las exploraciones y usa transacciones para cambios múltiples.
- **No** construyas SQL concatenando texto del usuario sin parametrizar.
- **No** cambies el SRID de una columna con `UpdateGeometrySRID` para "arreglar" datos mal posicionados: transforma con `ST_Transform` si el SRID real es otro.

## Errores frecuentes
- **SRID distinto entre capas**: error o resultado vacío; transformar antes de unir o intersectar [F1].
- **Geometrías inválidas** (autointersecciones, anillos abiertos): fallan `ST_Intersection` y `ST_Union`; validar y reparar [F1].
- **Función que anula el índice**: envolver la columna en una función (por ejemplo `ST_Transform(geom, 4326)` en el filtro) impide el
  uso del índice; transformar la constante, no la columna, o crear un índice funcional (criterio práctico).
- **Medir con geometry en grados**: las áreas y distancias salen en unidades sin sentido; proyectar a UTM o usar geography [F1].
- **Olvidar `VACUUM ANALYZE`** tras importar: el planificador usa estadísticas viejas y elige barridos secuenciales [F2].
- **Índice sin restricción de validez**: una tabla sin `CHECK (ST_IsValid(geom))` permite que entren geometrías rotas [F1].
- **Escritura destructiva sin confirmación**: `DROP DATABASE/SCHEMA` exige confirmación explícita del usuario (regla del proyecto).

## Validación
1. `SELECT Find_SRID('public','tabla','geom')` y `ST_SRID` coinciden con el esperado.
2. `ST_IsValid` sin falsos en la tabla (o lista de reparadas).
3. `EXPLAIN (ANALYZE)` muestra el índice espacial en uso en las consultas críticas.
4. Conteos antes/después de transformaciones y cargas.

## Qué reportar al usuario
Base y esquema usados, SRID y tipo de geometría de cada tabla, cambios aplicados (tablas, índices) con conteos antes/después, tiempos de la consulta principal, y confirmaciones recibidas para operaciones de escritura.

## Herramientas
| Tarea | Herramienta |
|---|---|
| Tablas y capas | `list_tables`, `list_spatial_layers`, `get_table_schema` |
| Lectura | `execute_read_query` (se envuelve con `LIMIT`) |
| Escritura | `execute_write_query` (operaciones destructivas exigen `confirm_destructive=true`) |
| Índices | `create_standard_index`, `create_spatial_index` |
| Calidad | `validate_and_fix_geometries`, `reproject_geometry_column` |
| Análisis | `spatial_buffer_search`, `find_nearest_neighbors`, `spatial_join`, `cluster_points_dbscan` |

## Fuentes
- [F1] PostGIS (vigente). Spatial Data Management: tipos geometry/geography, índices GiST/BRIN/SP-GiST, validez y SRID. https://postgis.net/docs/using_postgis_dbmanagement.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] PostGIS (vigente). Performance tips. https://postgis.net/docs/performance_tips.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] PostGIS (vigente). ST_Subdivide. https://postgis.net/docs/ST_Subdivide.html — verificado: 2026-10-10 — tipo: doc-oficial
