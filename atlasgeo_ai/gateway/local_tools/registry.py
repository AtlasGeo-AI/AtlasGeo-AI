"""Registro de las tools locales: `build_local_tools` devuelve los pares (Tool, handler) del gateway."""

from __future__ import annotations

from typing import Any

from mcp.types import Tool

from atlasgeo_ai.brain.knowledge_service import KnowledgeService
from atlasgeo_ai.executor.sandbox import Sandbox
from atlasgeo_ai.gateway import lazy_catalog
from atlasgeo_ai.gateway.local_tools.schemas import (
    ATLAS_CALL_SCHEMA,
    ATLAS_DESCRIBE_SCHEMA,
    ATLAS_SERVERS_SCHEMA,
    ATLASGEO_EXPERTS_SCHEMA,
    ATLASGEO_PATHS_SCHEMA,
    BIBLIOTECA_FIND_SCHEMA,
    BRAIN_LIST_SCHEMA,
    BRAIN_READ_SCHEMA,
    BRAIN_SEARCH_SCHEMA,
    DB_CREATE_SCHEMA,
    DB_EXTRACT_LAYER_SCHEMA,
    DB_MIGRATE_SCHEMA,
    DB_SAVE_LAYERS_SCHEMA,
    DISTILL_DOCUMENT_SCHEMA,
    EMPTY_SCHEMA,
    ENABLE_EXTENSION_SCHEMA,
    FIND_TOOL_SCHEMA,
    GATEWAY_HEALTH_SCHEMA,
    GEOMETRY_PREFLIGHT_SCHEMA,
    INGEST_DOCUMENT_SCHEMA,
    JOB_CONFIRMATION_SCHEMA,
    JOB_WATCH_SCHEMA,
    LIST_COMPONENTS_SCHEMA,
    LIST_SCRIPTS_SCHEMA,
    LIST_SKILLS_SCHEMA,
    LOG_EXECUTION_SCHEMA,
    MEMORY_SEARCH_SCHEMA,
    POSTGIS_LIST_SCHEMA,
    POSTGIS_QUERY_SCHEMA,
    POSTGIS_SCHEMA_SCHEMA,
    READ_MEMORY_SCHEMA,
    READ_SKILL_SCHEMA,
    RELOAD_SCHEMA,
    RESOLVE_RESOURCE_SCHEMA,
    RUN_SCRIPT_SCHEMA,
    SAVE_TO_BRAIN_SCHEMA,
    SPATIAL_DB_CREATE_INDEX_SCHEMA,
    SPATIAL_DB_EXTENT_SCHEMA,
    SPATIAL_DB_LIST_SCHEMA,
    SPATIAL_DB_QUERY_SCHEMA,
    SPATIAL_DB_SCHEMA_SCHEMA,
    SPATIAL_DB_WRITE_SCHEMA,
    VALIDATE_SCRIPT_SCHEMA,
    WORKFLOW_CANVAS_SCHEMA,
    WORKFLOW_INFO_SCHEMA,
    WORKFLOW_JOB_SCHEMA,
    WORKFLOW_LIST_SCHEMA,
    WORKFLOW_RUN_SCHEMA,
    WORKFLOW_SAVE_SCHEMA,
    WORKFLOW_VALIDATE_SCHEMA,
    WORKSPACE_CATALOG_SCHEMA,
    WORKSPACE_CREATE_SCHEMA,
    WORKSPACE_LIST_SCHEMA,
    WORKSPACE_REFRESH_SCHEMA,
    WORKSPACE_SELECT_SCHEMA,
)
from atlasgeo_ai.gateway.local_tools.brain import (
    _handle_brain_list,
    _handle_brain_read,
    _handle_brain_search,
    _handle_distill_document,
    _handle_find_tool,
    _handle_ingest_document,
    _handle_learning_stats,
    _handle_list_skills,
    _handle_log_execution,
    _handle_memory_search,
    _handle_read_memory,
    _handle_read_skill,
    _handle_save_to_brain,
)
from atlasgeo_ai.gateway.local_tools.common import _tracked
from atlasgeo_ai.gateway.local_tools.databases import (
    _handle_db_create,
    _handle_db_extract_layer,
    _handle_db_migrate,
    _handle_db_save_layers,
    _handle_enable_extension,
    _handle_geometry_preflight,
    _handle_postgis_list,
    _handle_postgis_query,
    _handle_postgis_schema,
    _handle_spatial_db_create_index,
    _handle_spatial_db_extent,
    _handle_spatial_db_query,
    _handle_spatial_db_schema,
    _handle_spatial_db_write,
    _handle_spatial_dbs,
)
from atlasgeo_ai.gateway.local_tools.scripts import (
    _handle_list_components,
    _handle_list_scripts,
    _handle_run_script,
    _handle_validate_script,
)
from atlasgeo_ai.gateway.local_tools.system import (
    _handle_atlasgeo_experts,
    _handle_atlasgeo_paths,
    _handle_atlasgeo_reload,
    _handle_gateway_health,
)
from atlasgeo_ai.gateway.local_tools.workflows import (
    _handle_job_confirmation,
    _handle_job_events,
    _handle_job_watch,
    _handle_workflow_canvas,
    _handle_workflow_info,
    _handle_workflow_job,
    _handle_workflow_list,
    _handle_workflow_run,
    _handle_workflow_save,
    _handle_workflow_validate,
)
from atlasgeo_ai.gateway.local_tools.workspaces import (
    _handle_biblioteca_find,
    _handle_biblioteca_list,
    _handle_resolve_resource,
    _handle_workspace_catalog,
    _handle_workspace_create,
    _handle_workspace_list,
    _handle_workspace_refresh,
    _handle_workspace_select,
    _handle_workspace_settings,
)


def build_local_tools(
    router, sandbox: Sandbox, knowledge: KnowledgeService, logger: Any, reload=None, orchestrator=None
) -> list[tuple[Tool, Any]]:
    """Devuelve las herramientas locales listas para router.register_local().

    ``reload`` es una corrutina opcional (gateway.reload) que re-sincroniza los
    backends MCP en caliente para la tool ``atlasgeo_reload``.
    """
    return [
        (
            Tool(
                name="validate_script",
                description=(
                    "Valida código Python en un sandbox aislado (o en QGIS con server='qgis'). Captura "
                    "stdout/stderr, aplica timeout y devuelve el feedback (exit_code/error) para el bucle de "
                    "autocorrección. save=true guarda lo que funcionó para reutilizarlo: con server='qgis', "
                    "'arcgispro', 'metashape' o 'rustgis' solo una tool de la caja AtlasGeo-AI del programa "
                    "(plantillas: atlasgeo_tool_template, atlasgeo_tool_template_arcgis, "
                    "atlasgeo_tool_template_metashape y atlasgeo_tool_template_rustgis; pasa test_parameters), que "
                    "queda en su caja de herramientas (o el menu AtlasGeo-AI de Metashape) y en el cerebro; en los "
                    "demás servidores el script se guarda solo si el usuario lo pide, en la carpeta de scripts de su Biblioteca (<carpeta>/<server>/). La tool declara descripción corta, "
                    "tags y la descripción de cada parámetro (es lo que el cerebro compara con la tarea); al "
                    "corregir una tool que ya existe conserva su descripción y sus tags salvo que el usuario pida "
                    "cambiarlos."
                ),
                inputSchema=VALIDATE_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"validar_script:{args.get('script_id', '?')}",
                lambda job: _handle_validate_script(router, sandbox, knowledge, args, orchestrator, job),
                params={"server": args.get("server", "executor"), "save": bool(args.get("save"))},
            ),
        ),
        (
            Tool(
                name="list_generated_scripts",
                description=(
                    "Catálogo de lo ya guardado (check-first): primero las tools del toolbox AtlasGeo-AI "
                    "(`toolbox_atlasgeo`: se ejecutan con su `run_with`, p. ej. run_processing('atlasgeoai:...')) "
                    "y luego los scripts persistidos, con su descripción y entradas. Pasa query='palabras clave' "
                    "para filtrar por tarea ANTES de escribir código nuevo; reutilizar es más barato que "
                    "reprogramar. Los gee_* son plantillas de referencia (reference_only): se ejecutan con las "
                    "tools de GEE."
                ),
                inputSchema=LIST_SCRIPTS_SCHEMA,
            ),
            lambda args: _handle_list_scripts(args),
        ),
        (
            Tool(
                name="list_components",
                description=(
                    "Descubrimiento híbrido: lista los MCPs y skills disponibles con "
                    "su origen ('builtin' de fábrica o 'user' del perfil ~/.atlasgeo). PRIMER PASO "
                    "del protocolo check-first: antes de crear algo, mira aquí qué tools/skills "
                    "ya existen para reutilizar."
                ),
                inputSchema=LIST_COMPONENTS_SCHEMA,
            ),
            lambda args: _handle_list_components(args),
        ),
        (
            Tool(
                name="list_skills",
                description=(
                    "Lista las skills de AtlasGeo (procedimientos y criterios de metodo, de fabrica y del usuario) "
                    "con su name, path y origen. Sirven para cualquier programa: consultalas ante una tarea compleja "
                    "o ambigua antes de programar."
                ),
                inputSchema=LIST_SKILLS_SCHEMA,
            ),
            lambda args: _handle_list_skills(args),
        ),
        (
            Tool(
                name="read_skill",
                description=(
                    "Lee las instrucciones completas de una skill por su path o su name (de list_skills). Leela "
                    "ANTES de un geoproceso complejo si hay una que aplica (p. ej. gis-metodo-de-trabajo-geoespacial)."
                ),
                inputSchema=READ_SKILL_SCHEMA,
            ),
            lambda args: _handle_read_skill(args),
        ),
        (
            Tool(
                name="log_execution",
                description=(
                    "Guarda en el cerebro una LECCION o un ERROR de la tarea (memory_note corta, 1-3 frases, sin "
                    "codigo; status=error si fallo) para no repetirlo, conectado a lo que trata: script_id (tool, "
                    "script, analisis o workflow) o server (programa). El linaje (fuentes, parametros, script) va al "
                    "registro, no al cerebro. Las corridas de lo guardado y sus fallos los registra el gateway solo: "
                    "no la llames para eso. Sin leccion ni error, no la llames salvo que el usuario pida dejar "
                    "constancia de la tarea."
                ),
                inputSchema=LOG_EXECUTION_SCHEMA,
            ),
            lambda args: _handle_log_execution(knowledge, args),
        ),
        (
            Tool(
                name="ingest_document",
                description=(
                    "Ingiere un documento (PDF, DOCX, XLSX, ...) en el cerebro: lo convierte a "
                    "Markdown localmente (MarkItDown, sin tokens de LLM). Clasifica solo: normas/"
                    "teoría -> notas por sección en Docs del cerebro; "
                    "procedimiento ejecutable -> skill en ~/.atlasgeo/skills/. NOTA: subir el "
                    "archivo desde la WebUI o `atlasgeo ingest` ya hace esto sin gastar tokens."
                ),
                inputSchema=INGEST_DOCUMENT_SCHEMA,
            ),
            lambda args: _handle_ingest_document(knowledge, args),
        ),
        (
            Tool(
                name="distill_document",
                description=(
                    "Extrae SOLO lo relevante de un documento grande (norma, informe, paper): lo convierte a "
                    "Markdown en local y conserva tablas con cifras, requisitos, definiciones, parámetros y "
                    "procedimientos, descartando índices, agradecimientos y relleno. Por defecto devuelve el "
                    "destilado SIN guardar para que lo revises y lo vuelques con save_to_brain."
                ),
                inputSchema=DISTILL_DOCUMENT_SCHEMA,
            ),
            lambda args: _handle_distill_document(args),
        ),
        (
            Tool(
                name="save_to_brain",
                description=(
                    "Guarda en el cerebro de APRENDIZAJE un conocimiento ya curado (nota, lección, doc o "
                    "concepto) con etiquetas y fuente. Úsala tras distill_document o al sintetizar un documento."
                ),
                inputSchema=SAVE_TO_BRAIN_SCHEMA,
            ),
            lambda args: _handle_save_to_brain(args),
        ),
        (
            Tool(
                name="read_memory",
                description=(
                    "Devuelve la memoria del agente entre sesiones: las ultimas lecciones y errores del cerebro y "
                    "las fichas de scripts recientes."
                ),
                inputSchema=READ_MEMORY_SCHEMA,
            ),
            lambda args: _handle_read_memory(knowledge, args),
        ),
        (
            Tool(
                name="gateway_health",
                description=(
                    "Salud del gateway: estado por backend (up/down/degraded), nº de "
                    "llamadas, tasa de error, latencia media y estado del circuit breaker. "
                    "Úsala para diagnosticar 'algo no responde' antes de asumir que es un bug tuyo."
                ),
                inputSchema=GATEWAY_HEALTH_SCHEMA,
            ),
            lambda args: _handle_gateway_health(router, args),
        ),
        (
            Tool(
                name="run_generated_script",
                description=(
                    "REUTILIZA un script ya validado por su id, SIN reenviar el código (ahorra tokens): "
                    "se carga de la carpeta de scripts de la Biblioteca o de los cerebros (aprendizaje/base), pasa la inspección "
                    "de seguridad y corre en el sandbox. Encuentra el id con list_generated_scripts(query=...)."
                ),
                inputSchema=RUN_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"reusar_script:{args.get('script_id', '?')}",
                lambda job: _handle_run_script(router, sandbox, knowledge, args, orchestrator, job),
            ),
        ),
        (
            Tool(
                name="learning_stats",
                description="Métrica del ciclo de aprendizaje: scripts creados, reutilizados y % de reutilización.",
                inputSchema={"type": "object", "properties": {}},
            ),
            lambda args: _handle_learning_stats(args),
        ),
        (
            Tool(
                name="find_tool_for_task",
                description=(
                    "PRIMER PASO antes de programar: dada una tarea GIS/teledetección en lenguaje natural mira "
                    "primero el CEREBRO: si ya existe una tool, script, analisis o workflow que la resuelve (cubre "
                    "el 75% de la tarea) la devuelve en `reutilizar`, con `ejecutar` y sus `entradas`: ejecutala de "
                    "frente. `parecidas` (hasta 5, con su % de relacion) son candidatas: úsalas solo si hacen lo que "
                    "pide la tarea. Con `programa` solo busca en ese programa. Los algoritmos nativos se buscan "
                    "EN INGLES con `nativo` (los que ya usaste vuelven en `nativos`, listos para ejecutar). Si no "
                    "existe, devuelve la tool MCP "
                    "nativa que la resuelve (con el algoritmo/parámetro a usar). Ej. "
                    "'buscar escenas Sentinel-2' -> remote_sensing.search_stac; 'buffer' -> qgis.run_processing "
                    "(native:buffer). Si status='gap' aún no existe herramienta y sí conviene programarla."
                ),
                inputSchema=FIND_TOOL_SCHEMA,
            ),
            lambda args: _handle_find_tool(args, router),
        ),
        (
            Tool(
                name="atlas_servers",
                description="Servidores MCP activos y cuántas tools tiene cada uno (sin listarlas). Úsala para orientarte.",
                inputSchema=ATLAS_SERVERS_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_servers(router, args),
        ),
        (
            Tool(
                name="atlas_describe",
                description="Schema completo de una tool no listada (name/names) o de todas las de un servidor (server).",
                inputSchema=ATLAS_DESCRIBE_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_describe(router, args),
        ),
        (
            Tool(
                name="atlas_call",
                description=(
                    "Ejecuta por nombre una tool no listada. Pide antes su schema (find_tool_for_task o atlas_describe). "
                    "No sirve para las destructivas/de código: esas se llaman directo."
                ),
                inputSchema=ATLAS_CALL_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_call(router, args),
        ),
        (
            Tool(
                name="search_memory",
                description=(
                    "Búsqueda léxica RANKEADA por relevancia, multi-fuente, sobre AtlasGeo AI/Scripts, "
                    "AtlasGeo AI/Logs, AtlasGeo AI/Memoria, AtlasGeo AI/Docs y el cerebro de aprendizaje a la vez, "
                    "con snippet de contexto por resultado. Úsala cuando 'buscar_en_cerebro' (solo "
                    "memoria/aprendizaje) o 'read_memory' (solo los últimos N, sin relevancia) no "
                    "basten, p. ej. para encontrar en qué log/script se tocó algo concreto."
                ),
                inputSchema=MEMORY_SEARCH_SCHEMA,
            ),
            lambda args: _handle_memory_search(args),
        ),
        (
            Tool(
                name="buscar_en_cerebro",
                description=(
                    "Busca notas por palabras clave en el cerebro de AtlasGeo (base = conocimiento "
                    "del desarrollador, incrustado en el paquete en producción; learning = "
                    "aprendizaje del usuario). PRIMER PASO ante cualquier pregunta técnica: "
                    "devuelve SOLO títulos y extractos (eficiencia de contexto), no el contenido "
                    "completo. Luego usa leer_nota_cerebro solo para la(s) nota(s) relevante(s)."
                ),
                inputSchema=BRAIN_SEARCH_SCHEMA,
            ),
            lambda args: _handle_brain_search(args),
        ),
        (
            Tool(
                name="leer_nota_cerebro",
                description=(
                    "Lee el contenido COMPLETO de una nota concreta del cerebro (base o learning). "
                    "ÚSALA SOLO después de buscar_en_cerebro y solo para la(s) nota(s) "
                    "estrictamente relevante(s): no cargues todo el conocimiento de golpe."
                ),
                inputSchema=BRAIN_READ_SCHEMA,
            ),
            lambda args: _handle_brain_read(args),
        ),
        (
            Tool(
                name="listar_notas_cerebro",
                description=(
                    "Lista los títulos de las notas disponibles en cada cerebro (base y learning) "
                    "sin contenido. Útil para orientarse cuando no se sabe qué nota buscar."
                ),
                inputSchema=BRAIN_LIST_SCHEMA,
            ),
            lambda args: _handle_brain_list(args),
        ),
        (
            Tool(
                name="spatial_db_list",
                description=(
                    "Lista las bases de datos espaciales registradas (atlasgeo_config.json -> spatial_dbs) "
                    "con su ruta, existencia, tablas y capas vectoriales (columna geom + SRID). "
                    "Paso 1 para analizar una o varias BDs espaciales."
                ),
                inputSchema=SPATIAL_DB_LIST_SCHEMA,
            ),
            lambda args: _handle_spatial_dbs(args),
        ),
        (
            Tool(
                name="spatial_db_schema",
                description=(
                    "Inspecciona una BD espacial por NOMBRE registrado o RUTA directa: con 'table' "
                    "devuelve las columnas y tipos (PRAGMA table_info); sin 'table' devuelve todas "
                    "las tablas y sus capas vectoriales con SRID."
                ),
                inputSchema=SPATIAL_DB_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_spatial_db_schema(args),
        ),
        (
            Tool(
                name="spatial_db_write",
                description=(
                    "ESCRIBE en una BD espacial (SpatiaLite/GeoPackage) por NOMBRE registrado o RUTA: crea tablas e indices, "
                    "inserta y actualiza. Antes de escribir dile al usuario que vas a cambiar. BORRAR o sobrescribir "
                    "(DROP, DELETE, TRUNCATE, REPLACE, UPDATE sin WHERE) se rechaza hasta repetir con confirm_destructive=true "
                    "tras la confirmacion explicita del usuario. Una BD GLOBAL (fuera de los workspaces activos) no se "
                    "modifica salvo que el usuario lo pida: entonces confirm_global_write=true. Para leer usa spatial_db_query."
                ),
                inputSchema=SPATIAL_DB_WRITE_SCHEMA,
            ),
            lambda args: _handle_spatial_db_write(args),
        ),
        (
            Tool(
                name="spatial_db_query",
                description=(
                    "Ejecuta una consulta de LECTURA sobre una BD espacial (SpatiaLite/GeoPackage)"
                    " por NOMBRE registrado o RUTA directa. Habilita funciones ST_* si "
                    "mod_spatialite está disponible. Para geometrías usa ST_AsGeoJSON(geom) o "
                    "ST_AsText(geom). Solo SELECT/WITH/PRAGMA (nunca escribe). El límite se aplica "
                    "en SQL (nunca trae la tabla entera a memoria): seguro para tablas grandes. Usa "
                    "'attach' para JOIN entre varias BDs registradas en una sola consulta."
                ),
                inputSchema=SPATIAL_DB_QUERY_SCHEMA,
            ),
            lambda args: _handle_spatial_db_query(args),
        ),
        (
            Tool(
                name="spatial_db_create_index",
                description=(
                    "Crea un índice sobre una tabla de una BD espacial (por NOMBRE registrado o RUTA). "
                    "spatial=false: índice B-Tree normal para WHERE/JOIN/ORDER BY (columnas "
                    "alfanuméricas). spatial=true: índice espacial R-Tree sobre una columna de "
                    "geometría -- IMPRESCINDIBLE antes de correr ST_Intersects/ST_Contains/etc. sobre "
                    "tablas de miles o millones de registros, si no ya existe. Operación segura "
                    "(IF NOT EXISTS, no toca datos, reversible con DROP INDEX)."
                ),
                inputSchema=SPATIAL_DB_CREATE_INDEX_SCHEMA,
            ),
            lambda args: _handle_spatial_db_create_index(args),
        ),
        (
            Tool(
                name="spatial_db_extent",
                description=(
                    "Calcula el bounding box (extent) de una capa de una BD espacial: WKT y "
                    "[minx, miny, maxx, maxy]. Útil para conocer el área de un dataset antes de "
                    "cruzarlo con otro, definir un zoom/mapa, o validar que una carga de datos cayó "
                    "en el lugar esperado."
                ),
                inputSchema=SPATIAL_DB_EXTENT_SCHEMA,
            ),
            lambda args: _handle_spatial_db_extent(args),
        ),
        (
            Tool(
                name="geometry_preflight",
                description=(
                    "VERIFICACION PREVIA (solo lectura) antes de intersectar/unir/disolver/buffer: valida las geometrias "
                    "del SUBCONJUNTO que vas a usar ('where'; la tabla entera solo si el usuario lo pide con "
                    "tabla_completa=true) y comprueba si hay indice espacial. Devuelve filas, invalidas, motivos, "
                    "vertices maximos, indices y recomendaciones. NO repara ni crea nada: si hay invalidas usa "
                    "ST_MakeValid dentro de tu consulta; si falta el indice propon crearlo y espera la confirmacion. "
                    "Indica 'conn' (PostGIS/Supabase) o 'db' (SpatiaLite/GeoPackage). No hace falta para areas, "
                    "conteos o consultas por atributos."
                ),
                inputSchema=GEOMETRY_PREFLIGHT_SCHEMA,
            ),
            lambda args: _handle_geometry_preflight(args),
        ),
        (
            Tool(
                name="db_extract_layer",
                description=(
                    "Extrae un SUBCONJUNTO de una tabla de una base registrada (local SpatiaLite/GeoPackage con 'db', "
                    "o PostGIS/Supabase con 'conn') a un GeoPackage en outputs/ del workspace, reproyectado a su UTM: "
                    "filtro por atributo ('where') y/o espacial ('intersects' = ruta de un AOI). La base no se "
                    "modifica. Devuelve path, features y epsg para usar la capa en otras tools o recetas."
                ),
                inputSchema=DB_EXTRACT_LAYER_SCHEMA,
            ),
            lambda args: _handle_db_extract_layer(args),
        ),
        (
            Tool(
                name="db_create",
                description=(
                    "Crea una base de datos espacial NUEVA en outputs/ del workspace, sin abrir ningun programa: "
                    "GeoPackage (format=gpkg), SpatiaLite (spatialite) o Geodatabase de archivo (gdb). La registra para "
                    "usarla luego (la .gdb, al guardarle su primera capa). Si ya existe, la reutiliza. Guarda capas en "
                    "ella con db_save_layers."
                ),
                inputSchema=DB_CREATE_SCHEMA,
            ),
            lambda args: _handle_db_create(args),
        ),
        (
            Tool(
                name="db_save_layers",
                description=(
                    "Guarda capas vectoriales (archivos o resultados de otros pasos) como TABLAS de una base del "
                    "workspace (.gpkg, .sqlite o .gdb; la crea si no existe). Solo bases dentro del workspace: las "
                    "globales son de solo lectura. Reemplazar una tabla existente se rechaza hasta que el usuario "
                    "confirme (confirm_destructive=true)."
                ),
                inputSchema=DB_SAVE_LAYERS_SCHEMA,
            ),
            lambda args: _handle_db_save_layers(args),
        ),
        (
            Tool(
                name="postgis_conn_list",
                description=(
                    "Lista las conexiones PostGIS registradas (atlasgeo_config.json -> postgis_conns) "
                    "con host, puerto, usuario y base de datos (sin contraseñas). Si no hay ninguna, "
                    "indica cómo configurarlas: atlasgeo add-postgis o la Web UI."
                ),
                inputSchema=POSTGIS_LIST_SCHEMA,
            ),
            lambda args: _handle_postgis_list(args),
        ),
        (
            Tool(
                name="postgis_conn_schema",
                description=(
                    "Inspecciona una conexión PostGIS por NOMBRE registrado: con 'table' devuelve "
                    "las columnas y tipos; sin 'table' devuelve todas las tablas y las capas "
                    "vectoriales con SRID (geometry_columns)."
                ),
                inputSchema=POSTGIS_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_postgis_schema(args),
        ),
        (
            Tool(
                name="postgis_conn_query",
                description=(
                    "Ejecuta una consulta de LECTURA (SELECT/WITH) sobre una conexión PostGIS "
                    "registrada por NOMBRE. Habilita funciones ST_* (ST_Intersects, ST_Buffer, "
                    "ST_AsGeoJSON). Solo SELECT/WITH (nunca escribe)."
                ),
                inputSchema=POSTGIS_QUERY_SCHEMA,
            ),
            lambda args: _handle_postgis_query(args),
        ),
        (
            Tool(
                name="db_migrate",
                description=(
                    "Migra una BD espacial REGISTRADA (SpatiaLite/GeoPackage o PostGIS) a una conexion PostGIS de destino "
                    "(p. ej. un proyecto Supabase configurado en la WebUI) o, en sentido inverso, a un archivo .gpkg "
                    "(target = ruta .gpkg de una BD registrada o dentro de un workspace), en Python y por lotes: las filas no pasan por "
                    "el contexto. SIEMPRE primero dry_run=true (plan: tablas, filas, SRID, avisos), muestra el plan al "
                    "usuario y solo con su confirmacion repite con dry_run=false. Crea el esquema atlasgeo_<origen>, la "
                    "extension postgis, indices GIST y RLS. Admite migrar solo una parte: tablas concretas (tables), filas "
                    "filtradas por tabla (where) y columnas elegidas (columns). Referencia origen y destino por NOMBRE; nunca manejes "
                    "contrasenas ni API keys."
                ),
                inputSchema=DB_MIGRATE_SCHEMA,
            ),
            lambda args: _handle_db_migrate(args),
        ),
        (
            Tool(
                name="enable_extension",
                description=(
                    "Instala una extension ESPACIAL de PostgreSQL en una conexion PostGIS, de una LISTA CERRADA: "
                    "postgis_raster (rasters), postgis_topology (topologia), postgis_sfcgal (3D), pgrouting (rutas y "
                    "redes), h3 y h3_postgis (hexagonos). execute_write_query bloquea CREATE EXTENSION: esta es la unica "
                    "via. Sin 'extension' lista el estado de todas (solo lectura). Con 'extension' devuelve el PLAN (SQL) "
                    "sin instalar; instala SOLO con confirm_install=true y despues de que el USUARIO lo confirme en el "
                    "chat. Instala antes los requisitos que falten. Referencia la conexion por NOMBRE; nunca manejes "
                    "contrasenas."
                ),
                inputSchema=ENABLE_EXTENSION_SCHEMA,
            ),
            lambda args: _handle_enable_extension(args),
        ),
        (
            Tool(
                name="atlasgeo_reload",
                description=(
                    "Re-sincroniza los backends MCP del gateway SIN reiniciar AtlasGeo: arranca "
                    "los MCPs integrados que hayan pasado a estar listos, detiene "
                    "los deshabilitados y reconecta los que cambiaron de config/.env. ÚSALA tras "
                    "agregar un skill o MCP, o al editar atlasgeo_config.json. Las skills y las BDs "
                    "espaciales/PostGIS/workspaces ya se releen en cada llamada (no requieren esto). "
                    "Relanza con PID nuevo los backends cuyo proceso murio; `restart` fuerza el reinicio de los "
                    "indicados (p. ej. [\"qgis\"])."
                ),
                inputSchema=RELOAD_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_reload(reload, args),
        ),
        (
            Tool(
                name="atlasgeo_experts",
                description=(
                    "Plantel de agentes EXPERTOS de AtlasGeo (LiDAR, teledetección, SIG, datos, fotogrametría, conocimiento) "
                    "con su estado: libre, ocupado (usa un recurso de sesión única) o degradado (MCP caído), y su uso "
                    "acumulado. ÚSALA para decidir a quién delegar y para no lanzar dos trabajos sobre ENVI/QGIS/ArcGIS/Metashape."
                ),
                inputSchema=ATLASGEO_EXPERTS_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_experts(args),
        ),
        (
            Tool(
                name="atlasgeo_get_paths",
                description=(
                    "Devuelve las rutas FISICAS en disco de AtlasGeo AI: perfil del usuario "
                    "(~/.atlasgeo), cerebros (BASE y APRENDIZAJE), scripts guardados y logs. "
                    "Incluye el cerebro de escritura "
                    "(siempre learning: el BASE solo guarda skills y documentos). ÚSALA cuando necesites saber "
                    "DÓNDE guardar una nota, script o memoria en el cerebro de AtlasGeo."
                ),
                inputSchema=ATLASGEO_PATHS_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_paths(args),
        ),
        (
            Tool(
                name="workspace_list",
                description=(
                    "Lista los workspaces (carpetas de proyecto) cargados con atlasgeo "
                    "add-workspace: ruta, fecha de escaneo, conteo por categoría "
                    "(BDs espaciales, vectores, rasters, proyectos QGIS, scripts, documentos) "
                    "y cuáles están ACTIVOS. Si este proceso define ATLASGEO_WORKSPACE "
                    "(aislamiento por cliente) SOLO verás ese workspace ('foco'). "
                    "PRIMER PASO para saber qué proyecto es TU foco."
                ),
                inputSchema=WORKSPACE_LIST_SCHEMA,
            ),
            lambda args: _handle_workspace_list(args),
        ),
        (
            Tool(
                name="workspace_select",
                description=(
                    "ELIGE el workspace de esta sesión. OBLIGATORIO antes de usar cualquier otra herramienta de AtlasGeo: "
                    "hasta entonces el gateway las rechaza. Pregunta al usuario qué workspace usar (o míralo en su mensaje: "
                    "un token '/nombre' o '//nombre' en cualquier parte del texto es el workspace elegido) y llama "
                    "esta herramienta con ese nombre. Para cambiar de workspace llámala de nuevo."
                ),
                inputSchema=WORKSPACE_SELECT_SCHEMA,
            ),
            lambda args: _handle_workspace_select(args),
        ),
        (
            Tool(
                name="workspace_create",
                description=(
                    "CREA (o mapea una carpeta existente como) un workspace nuevo y lo deja elegido para esta sesión. "
                    "Pide al usuario nombre, zona UTM (p. ej. 18S) y, si quiere, la carpeta; no inventes la zona UTM."
                ),
                inputSchema=WORKSPACE_CREATE_SCHEMA,
            ),
            lambda args: _handle_workspace_create(args),
        ),
        (
            Tool(
                name="workspace_catalog",
                description=(
                    "Devuelve el catálogo completo de un workspace (desde memoria en disco, sin "
                    "re-escanear): rutas ABSOLUTAS de cada archivo por categoría. Usa estas rutas "
                    "directamente en spatial_db_query, run_processing (QGIS) o validate_script. "
                    "Si omites 'workspace' usa TU FOCO (ATLASGEO_WORKSPACE o el primer activo). "
                    "Filtra con 'category' y acota con 'max_files' para no saturar el contexto."
                ),
                inputSchema=WORKSPACE_CATALOG_SCHEMA,
            ),
            lambda args: _handle_workspace_catalog(args),
        ),
        (
            Tool(
                name="workspace_refresh",
                description=(
                    "Re-escanea un workspace en disco y actualiza su catálogo (determinista, sin "
                    "LLM). Útil cuando se añaden o quitan archivos. El conteo también se refleja "
                    "en workspace_list y spatial_db_list."
                ),
                inputSchema=WORKSPACE_REFRESH_SCHEMA,
            ),
            lambda args: _handle_workspace_refresh(args),
        ),
        (
            Tool(
                name="biblioteca_list",
                description=(
                    "Carpetas de la Biblioteca global (datos que sirven a cualquier workspace: imagenes "
                    "satelitales, DEM, vectores base, workflows...), cada una con el nombre que le puso el "
                    "usuario (p. ej. por lugar) y cuantos archivos de cada tipo tiene. SOLO LECTURA."
                ),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_biblioteca_list(args),
        ),
        (
            Tool(
                name="biblioteca_find",
                description=(
                    "Busca archivos en la Biblioteca global por texto, tipo (rasters, elevacion, vectores, "
                    "workflows, metashape...) y/o AOI (bbox WGS84 [minlon, minlat, maxlon, maxlat]): devuelve "
                    "rutas absolutas con CRS, extension y resolucion. Usalo ANTES de descargar datos que quiza ya "
                    "existen. Los archivos son de SOLO LECTURA: los productos van al workspace."
                ),
                inputSchema=BIBLIOTECA_FIND_SCHEMA,
            ),
            lambda args: _handle_biblioteca_find(args),
        ),
        (
            Tool(
                name="resolve_resource",
                description=(
                    "Encuentra un archivo por su nombre: primero en el workspace en foco y despues en la "
                    "Biblioteca global (lo del workspace gana si hay uno con el mismo nombre)."
                ),
                inputSchema=RESOLVE_RESOURCE_SCHEMA,
            ),
            lambda args: _handle_resolve_resource(args),
        ),
        (
            Tool(
                name="workflow_list",
                description=(
                    "Workflows (recetas de procesamiento) que registro el usuario: Batch Process de Metashape, modelos "
                    "de QGIS, cajas de herramientas de ArcGIS Pro, modelos de ENVI Modeler y recetas de AtlasGeo "
                    "(software 'atlas': encadenan tools de varios programas). Cada uno con su programa, version y "
                    "pasos. Buscalos ANTES de armar un procesamiento a mano: si existe una receta para el caso, usala "
                    "tal cual."
                ),
                inputSchema=WORKFLOW_LIST_SCHEMA,
            ),
            lambda args: _handle_workflow_list(args),
        ),
        (
            Tool(
                name="workflow_info",
                description=("Pasos de un workflow registrado en orden, con sus parametros, programa y version, y las "
                             "entradas que pide (QGIS/ArcGIS/ENVI y recetas: pasalas en parameters de "
                             "workflow_run)."),
                inputSchema=WORKFLOW_INFO_SCHEMA,
            ),
            lambda args: _handle_workflow_info(args),
        ),
        (
            Tool(
                name="workflow_validate",
                description=(
                    "Revisa un workflow ANTES de ejecutarlo. Metashape: orden y dependencias de sus pasos (p. ej. "
                    "textura sin malla, ortomosaico sin DEM ni malla); `estado` = lo que ya tiene el proyecto y "
                    "workflow_run(validate_only=true) valida contra el proyecto real. QGIS/ArcGIS/ENVI: que se lea y "
                    "las entradas obligatorias que faltan en `parameters`."
                ),
                inputSchema=WORKFLOW_VALIDATE_SCHEMA,
            ),
            lambda args: _handle_workflow_validate(args, router),
        ),
        (
            Tool(
                name="workflow_run",
                description=(
                    "Ejecuta un workflow del usuario TAL CUAL (sin cambiar sus parametros) con el adaptador de su "
                    "programa. Metashape: job fase por fase que guarda tras cada paso y deja el reporte junto al "
                    "proyecto (tras un error, retoma con from_step; despues llama job_watch(job_id); si AlignPhotos "
                    "falla por deriva de la focal, relanza con fixed_calibration=true). QGIS, ArcGIS "
                    "Pro y ENVI: ejecuta el modelo con `parameters` y responde al terminar. Recetas de AtlasGeo: job "
                    "en segundo plano que el gateway ejecuta paso a paso sin el LLM (job_watch / workflow_job; tras "
                    "un error, from_step). Valida antes. Si el "
                    "workspace pide confirmacion y la ultima corrida fallo, solo relanza con una propuesta aprobada "
                    "(job_confirmation)."
                ),
                inputSchema=WORKFLOW_RUN_SCHEMA,
            ),
            lambda args: _handle_workflow_run(router, args),
        ),
        (
            Tool(
                name="workflow_save",
                description=(
                    "Guarda como receta de AtlasGeo (.atlas.json) un procesamiento que YA salio bien, para repetirlo "
                    "con workflow_run sin volver a razonar cada paso (cero tokens). Solo si el usuario lo pidio y NO "
                    "tiene el editor de workflows abierto: para crear o editar una receta usa workflow_canvas (en vivo). Se "
                    "guarda en la carpeta de workflows del usuario (subcarpeta atlas); si aun no la eligio, pidele "
                    "que la elija. "
                    "Usa las tools y argumentos EXACTOS que funcionaron; lo que cambia entre corridas (rutas de "
                    "entrada, AOI, EPSG) va en inputs y se referencia con ${inputs.x}; el resultado de un paso con "
                    "${steps.<id>.<campo de su respuesta>} y la carpeta del workspace con ${workspace.path}. Llaves "
                    "en ingles: inputs, steps (id, tool, server, arguments, wait, timeout_min, control, expression, count), outputs y layout. "
                    "if/elif tienen dos salidas (layout.links [origen,destino,output_1=Sí/output_2=No]); else toma la rama restante. "
                    "for usa count 1-100 y dos salidas (cuerpo/salida); expression admite AND/OR/NOT/EQ/NE/GT/GTE/LT/LTE. "
                    "Puedes editar una receta AtlasGeo existente enviando la definicion completa con el mismo name y overwrite=true, "
                    "solo cuando el usuario pidio editarla o confirmo reemplazarla. Sin codigo "
                    "libre, borrados ni confirmaciones."
                ),
                inputSchema=WORKFLOW_SAVE_SCHEMA,
            ),
            lambda args: _handle_workflow_save(args),
        ),
        (
            Tool(
                name="workflow_canvas",
                description=(
                    "LA forma de crear o EDITAR un workflow: en vivo, en el lienzo del editor AtlasGeo que el usuario "
                    "tiene abierto, para que vea cada caja que agregas. Si el editor no esta abierto (action=open), pidele "
                    "que lo abra en la WebUI (Workflows) antes de seguir. "
                    "action=open dice que receta tiene abierta (con sus cambios sin guardar). action=begin con name: "
                    "si es la receta abierta o una guardada, devuelve su `recipe` actual como punto de partida; si no, "
                    "una nueva. Luego envia snapshots COMPLETOS con action=update cada vez que agregues, cambies o "
                    "conectes cajas (el usuario lo ve y la validacion se actualiza). action=validate revisa y "
                    "action=save guarda cuando este valida y el usuario lo pidio (overwrite=true para una existente). "
                    "action=finish cierra la sesion. No ejecuta los pasos."
                ),
                inputSchema=WORKFLOW_CANVAS_SCHEMA,
            ),
            lambda args: _handle_workflow_canvas(router, args),
        ),
        (
            Tool(
                name="workflow_job",
                description=("Avance de una receta de AtlasGeo lanzada con workflow_run (estado, paso en curso, "
                             "paso_fallido, productos) o, con action='cancel', la detiene (solo si el usuario lo "
                             "pidio). Sin job_id lista las ultimas corridas."),
                inputSchema=WORKFLOW_JOB_SCHEMA,
            ),
            lambda args: _handle_workflow_job(args),
        ),
        (
            Tool(
                name="workspace_settings",
                description=("Automatizacion del workspace en foco: errores = resolver (corriges y retomas solo) o "
                             "confirmar (esperas al usuario) y si el modo vigilante esta activo. Consultalo ANTES de "
                             "reintentar un proceso que fallo."),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_workspace_settings(args),
        ),
        (
            Tool(
                name="job_watch",
                description=("Tras lanzar un proceso largo (workflow_run, process_photos, metashape_run_stage): si el "
                             "workspace tiene el modo vigilante, devuelve el comando del vigilante para dejarlo en "
                             "segundo plano; te despierta solo ante un error o al terminar (cero tokens mientras)."),
                inputSchema=JOB_WATCH_SCHEMA,
            ),
            lambda args: _handle_job_watch(args),
        ),
        (
            Tool(
                name="job_events",
                description=("Eventos pendientes del vigilante en el workspace (errores, atascos, fin) que aun nadie "
                             "atendio, p. ej. si la sesion estaba cerrada cuando termino el proceso."),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_job_events(args),
        ),
        (
            Tool(
                name="job_confirmation",
                description=("Politica 'pedir confirmacion' del workspace: tras un fallo, PROPON el arreglo (que fallo, "
                             "que cambias y los argumentos del reintento en retry) y espera a que el usuario lo apruebe; "
                             "workflow_run no relanza ese workflow hasta entonces. aprobar/rechazar solo si el "
                             "usuario lo dijo en el chat; estado lista las propuestas pendientes."),
                inputSchema=JOB_CONFIRMATION_SCHEMA,
            ),
            lambda args: _handle_job_confirmation(args),
        ),
    ]
