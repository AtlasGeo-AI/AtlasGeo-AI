---
name: gis-migracion-a-supabase-postgis
description: >
  Usar para pasar una base espacial (SpatiaLite, GeoPackage o PostGIS, local o remota) a Supabase u otro PostgreSQL con
  PostGIS, sin escribir filas por el LLM. Activar cuando el usuario mencione: Supabase, migrar la base, subir mis datos a
  la nube, pasar el GeoPackage a PostGIS, copiar una base a otro servidor, respaldo en Postgres, publicar mi base.
version: 1.0
actualizado: 2026-10-14
revisar_antes: 2027-04-14
confianza: media
menciona_software: true
areas: [bases-de-datos, gis-fundamentos]
---

# Migrar una base espacial a Supabase / PostGIS

## Cuándo usar
- El usuario quiere llevar tablas con geometría de una base local (SpatiaLite/GeoPackage) o de un PostGIS a un proyecto Supabase.
- Cualquier tamaño: la carga la hace Python por lotes. **No leas filas ni escribas `INSERT`**: gastaría tokens y es lento.
- Para consultar o administrar el proyecto Supabase (tablas, funciones, avisos de seguridad) se usa además el MCP oficial de Supabase, si el usuario lo instaló [F1].

## Antes de empezar
1. `spatial_db_list` y `postgis_conn_list` para ver los **nombres** registrados. Origen y destino se usan por nombre.
2. Si no hay conexión a Supabase, **no pidas contraseñas ni claves**: indica al usuario la pestaña *Supabase* de la WebUI
   (instalar el MCP oficial y registrar la conexión PostGIS con el *Session pooler*) [F3]. Los secretos viven solo en la WebUI.
3. Revisa el origen con `spatial_db_schema` / `postgis_conn_schema`: tablas, SRID y tipos de geometría.

## Flujo recomendado
1. **Plan:** `db_migrate(source, target, dry_run=true)`. Devuelve tablas, filas, columnas, SRID, geometría y avisos.
   Resume el plan al usuario (tablas, filas, esquema destino) y **pide confirmación**.
2. **Requisito PostGIS:** si el plan trae `postgis_en_destino=false` / `requisito`, el destino aún no tiene PostGIS [F2].
   Dile al usuario que hay que instalarlo (en Supabase: `CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT
   EXISTS postgis WITH SCHEMA extensions;`) y **pide su confirmación**: es una escritura en su proyecto. Con ella,
   repite con `install_postgis=true`; también puede instalarlo él con el botón «PostGIS» de la WebUI o
   `atlasgeo postgis enable <conexión>`. Sin confirmación, **no pases** `install_postgis=true`.
3. **Ejecutar:** repite con `dry_run=false`. Crea el esquema `atlasgeo_<origen>`, copia por lotes,
   crea un índice GIST por tabla y activa RLS [F4]. Usa `tables=[...]` si solo quiere algunas.
4. **Verificar:** cada tabla trae `estado`, `filas_copiadas` y `coincide`. Compara además con `postgis_conn_query` (conteo y `ST_IsValid`) sobre el destino.
5. **Después (si el usuario conectó Supabase en AtlasGeo):** `supabase_get_advisors` para revisar seguridad y
   `supabase_list_tables` para confirmar [F1]. Empieza por `supabase_status`: indica el proyecto fijado y si está en
   solo lectura. Sin esas tools, verifica con `postgis_conn_query`.
6. Reporta origen, destino, tablas y filas migradas; si algo falló o dejó una lección, guárdalo con `log_execution`.

## Parámetros y criterios
- `schema`: por defecto `atlasgeo_<origen>` (nuevo). Los esquemas del sistema (auth, storage, extensions...) están vetados.
- `if_exists`: `fail` (default), `append` (las columnas deben coincidir) o `replace` (borra esa tabla destino).
- `enable_rls`: activo por defecto; sin políticas, la API pública no puede leer ni escribir esas tablas hasta que el usuario las defina [F4].
- `limit_rows`: solo para una prueba rápida con pocas filas.
- `install_postgis`: instala la extensión en el destino si falta. Solo con confirmación explícita del usuario.
- Conexión: usa el *pooler* de Supabase; el host directo `db.<ref>.supabase.co` es solo IPv6 [F3].

## Reglas duras
- **No destructivo:** esquema nuevo por defecto. `replace` solo con `confirm_replace=true` y confirmación clara del usuario.
- **Secretos:** nunca pidas, escribas ni repitas contraseñas, claves o cadenas de conexión en respuestas, scripts o notas del cerebro.
- **CRS:** se conserva el SRID de origen. Una capa sin SRID queda en 0 (aviso): pregunta al usuario por el CRS correcto antes de análisis métricos. El orden de coordenadas es [Longitud, Latitud].
- **Plan primero:** nunca ejecutes con `dry_run=false` sin haber mostrado el plan y recibido confirmación.

## Errores frecuentes
- *no se pudo conectar al destino*: host, puerto, usuario (`postgres.<ref>` en el pooler) o contraseña mal registrados; corregir en la WebUI.
- *ya existe*: la tabla está en el destino; decidir con el usuario entre `append`, `replace` o un esquema distinto.
- *mod_spatialite no disponible*: una base SpatiaLite necesita esa extensión para leer la geometría; el GeoPackage no.
- *tipos de geometría mezclados* (Polygon y MultiPolygon): se reintenta con geometría genérica y queda indicado en el estado.

## Validación
- `filas_en_destino` igual a las filas de origen (o a `limit_rows`) en cada tabla: `coincide=true`.
- `ST_IsValid` y `ST_SRID` coherentes en una muestra del destino; extensión de la capa similar a la del origen (`ST_Extent`).
- Índice espacial presente y RLS activa en las tablas nuevas.

## Qué reportar al usuario
- Esquema destino y tablas migradas con filas copiadas y si coinciden con el origen.
- Avisos: SRID 0, columnas copiadas como texto, tablas omitidas y el motivo.
- Que las tablas nuevas tienen RLS sin políticas, y qué debe hacer si quiere exponerlas por la API de Supabase.

## Herramientas
- `db_migrate` (migración, plan y ejecución), `spatial_db_list`/`spatial_db_schema`, `postgis_conn_list`/`postgis_conn_schema`/`postgis_conn_query`, `log_execution` (lecciones y errores).
- Supabase a través de AtlasGeo (opcional, solo si el usuario lo conectó en la pestaña Supabase): `supabase_status`,
  `supabase_list_tables`, `supabase_get_advisors`, `supabase_execute_sql`, `supabase_search_docs`. Van limitadas a un
  proyecto y en solo lectura salvo que el usuario habilite escritura; `supabase_apply_migration` solo existe con ese permiso.

## Fuentes
- [F1] Supabase (vigente). Model Context Protocol (MCP) con Supabase: instalación por cliente, parámetros y herramientas. https://supabase.com/docs/guides/ai-tools/mcp — verificado: 2026-10-14 — tipo: doc-oficial
- [F2] Supabase (vigente). PostGIS: habilitar la extensión y trabajar con datos geoespaciales. https://supabase.com/docs/guides/database/extensions/postgis — verificado: 2026-10-14 — tipo: doc-oficial
- [F3] Supabase (vigente). Conectarse a Postgres: conexión directa, session pooler y transaction pooler. https://supabase.com/docs/guides/database/connecting-to-postgres — verificado: 2026-10-14 — tipo: doc-oficial
- [F4] Supabase (vigente). Row Level Security. https://supabase.com/docs/guides/database/postgres/row-level-security — verificado: 2026-10-14 — tipo: doc-oficial
