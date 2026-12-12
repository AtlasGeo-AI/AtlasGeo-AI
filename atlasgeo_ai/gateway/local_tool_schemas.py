# ==============================================================================
# SCRIPT_ID: gateway_local_tool_schemas
# DESCRIPTION: JSON Schemas de las herramientas locales del gateway (validate_script,
#   log_execution, spatial_db_*, postgis_*, workspace_*, ...). Extraido de
#   local_tools.py para separar contratos (datos) de handlers (logica).
# INPUTS: {}
# OUTPUTS: {"*_SCHEMA": "dict JSON Schema"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.gateway import workspace
from atlasgeo_ai.tools import recipes

ALLOWED_SERVERS = ("qgis", "arcgispro", "metashape", "rustgis", "spatialite", "postgis", "executor")

# ---------------------------------------------------------------------------
# Schemas JSON de las herramientas locales
# ---------------------------------------------------------------------------

VALIDATE_SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "script": {
            "type": "string",
            "description": "Código Python completo a validar en el sandbox.",
        },
        "script_id": {
            "type": "string",
            "description": "Identificador snake_case del script (ej. ndvi_landsat).",
            "pattern": r"^[A-Za-z0-9_\-]+$",
            "maxLength": 80,
        },
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "default": "executor",
            "description": "Servidor destino. 'qgis', 'arcgispro', 'metashape' y 'rustgis' validan en su programa (abierto o sin ventana).",
        },
        "timeout": {
            "type": "integer",
            "minimum": 1,
            "maximum": 300,
            "default": 60,
            "description": "Tiempo máximo de ejecución en segundos.",
        },
        "args": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Argumentos de línea de comandos para sys.argv.",
        },
        "env": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Variables de entorno extra para el subproceso (no acepta secrets).",
        },
        "save": {
            "type": "boolean",
            "default": False,
            "description": (
                "Guarda lo que funciono para reutilizarlo. server='qgis', 'arcgispro', 'metashape' o 'rustgis': SOLO una tool de la caja "
                "AtlasGeo-AI del programa, que se ejecuta con `test_parameters` y solo se instala si funciona. QGIS: "
                "clase QgsProcessingAlgorithm cuyo name() es `script_id` (plantilla: atlasgeo_tool_template), se "
                "reutiliza con run_processing('atlasgeoai:<script_id>'). ArcGIS Pro: clase llamada `script_id` con "
                "getParameterInfo y execute (plantilla: atlasgeo_tool_template_arcgis), se reutiliza con "
                "run_arcpy_tool(toolbox='atlasgeoai', tool_name='<script_id>'). Metashape: clase llamada `script_id` "
                "con parameters y execute(self, ctx, params) (plantilla: atlasgeo_tool_template_metashape), se "
                "reutiliza con run_metashape_tool(tool='<script_id>'). RustGIS: clase llamada `script_id` con "
                "parameters (cada uno con su kind) y execute(self, ctx, params) (plantilla: "
                "atlasgeo_tool_template_rustgis), se reutiliza con run_rustgis_tool(tool='<script_id>'). El codigo "
                "suelto no se guarda. Los parametros se declaran con la forma estandar de la plantilla (AtlasGeo los lee "
                "del codigo sin ejecutarlo; si no puede, no se guarda). Grupo opcional, un solo nivel (AtlasGeo-AI > Tema): QGIS con group()/groupId(); "
                "ArcGIS Pro y Metashape con el atributo group = 'Tema' (RustGIS no admite grupos). Otros "
                "servidores: solo si el usuario pidio guardarlo y exit_code == 0, persiste el script en la carpeta de scripts de su Biblioteca (<carpeta>/<server>/)."
            ),
        },
        "test_parameters": {
            "type": "object",
            "description": "server='qgis', 'arcgispro', 'metashape' o 'rustgis' con save=true: parametros de prueba de la tool, "
                           "con los nombres que declara (p. ej. {\"INPUT\": \"C:/datos/parcelas.gpkg\"}). Una salida "
                           "sin valor se escribe en una temporal. Metashape: 'project' (.psx) y 'chunk' indican donde "
                           "probarla; se abre en solo lectura y no cambia. RustGIS: una capa se da por la ruta de un "
                           "archivo (o 'project' con un .rgis y el nombre de la capa); 'data' carga archivos extra.",
        },
        "overwrite": {
            "type": "boolean",
            "default": False,
            "description": "server='qgis', 'arcgispro', 'metashape' o 'rustgis': reemplaza una tool que ya existe con ese nombre (la anterior se archiva).",
        },
        "keep_sandbox": {
            "type": "boolean",
            "default": False,
            "description": "Conserva el directorio temporal del sandbox para inspección (default: se limpia).",
        },
    },
    "required": ["script", "script_id"],
}

RUN_SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "script_id": {"type": "string", "description": "Id del script guardado (ver list_generated_scripts)."},
        "server": {"type": "string", "enum": list(ALLOWED_SERVERS), "description": "Opcional: servidor donde se guardó."},
        "args": {"type": "array", "items": {"type": "string"}, "description": "Argumentos de línea de comandos del script."},
        "timeout": {"type": "number", "minimum": 1, "maximum": 300, "description": "Segundos máximos (default del sandbox, máx. 300)."},
        "env": {"type": "object", "additionalProperties": {"type": "string"}, "description": "Variables de entorno extra (sin secretos)."},
    },
    "required": ["script_id"],
}

FIND_TOOL_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": ("La OPERACION en lenguaje natural y en terminos genericos: que se calcula y sobre que tipo "
                            "de dato, sin nombres de tus capas, campos ni lugares y sin valores (distancias, EPSG, "
                            "fechas: son parametros) (ej. 'ranking por un campo numerico', no 'ranking de los "
                            "distritos por poblacion'; 'buffer', no 'buffer de 500 m'; 'calcular NDVI', 'recortar nube "
                            "LiDAR')."),
        },
        "nativo": {
            "type": "string",
            "description": ("Opcional, EN INGLES: el algoritmo nativo que harias servir, como lo llama su programa "
                            "(ej. 'dissolve', 'pairwise dissolve', 'zonal statistics', 'build dem'). Busca entre los "
                            "nativos que ya usaste y devuelve en `nativos` como ejecutarlos sin volver a buscarlos."),
        },
        "programa": {
            "type": "string",
            "description": ("Opcional: solo lo de ese programa (qgis, arcgispro, rustgis, metashape, gee, workflows...). "
                            "Si alli no existe pero si en otro, lo indica en `en_otro_programa`."),
        },
        "limit": {"type": "integer", "minimum": 1, "maximum": 15, "default": 5},
    },
    "required": ["query"],
}

ATLAS_SERVERS_SCHEMA = {"type": "object", "properties": {}}

ATLAS_DESCRIBE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Nombre de la tool (ej. 'run_processing')."},
        "names": {"type": "array", "items": {"type": "string"}, "description": "Varias tools a la vez."},
        "server": {"type": "string", "description": "Todas las tools de un servidor (ver atlas_servers)."},
    },
}

ATLAS_CALL_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Nombre de la tool a ejecutar."},
        "arguments": {"type": "object", "description": "Argumentos segun el schema de esa tool."},
    },
    "required": ["name"],
}

LIST_SCRIPTS_SCHEMA = {
    "type": "object",
    "properties": {
        "server": {
            "type": "string",
            "enum": list(ALLOWED_SERVERS),
            "description": "Filtrar por servidor. Si se omite, lista todos.",
        },
        "query": {
            "type": "string",
            "description": (
                "Palabras clave (check-first): devuelve solo scripts cuyo id, descripción, "
                "entradas o dependencias las contengan, ordenados por coincidencia."
            ),
        },
    },
}

LIST_COMPONENTS_SCHEMA = {
    "type": "object",
    "properties": {
        "tipo": {
            "type": "string",
            "enum": ["mcps", "skills", "todos"],
            "default": "todos",
            "description": "Tipo de componente a listar. 'todos' devuelve ambos.",
        },
        "origen": {
            "type": "string",
            "enum": ["builtin", "user", "todos"],
            "default": "todos",
            "description": "Filtrar por origen: fábrica (builtin) o usuario (user).",
        },
    },
}

LIST_SKILLS_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}

READ_SKILL_SCHEMA = {
    "type": "object",
    "properties": {
        "skill_path": {
            "type": "string",
            "minLength": 1,
            "description": "Ruta relativa (`path`) o `name` de una skill devuelta por list_skills.",
        },
    },
    "required": ["skill_path"],
    "additionalProperties": False,
}

LOG_EXECUTION_SCHEMA = {
    "type": "object",
    "properties": {
        "task": {
            "type": "string",
            "description": "Nombre corto de la tarea ejecutada (ej. ndvi_landsat).",
        },
        "status": {
            "type": "string",
            "enum": ["ok", "error", "en_progreso"],
            "default": "ok",
            "description": "Estado final de la ejecución.",
        },
        "summary": {
            "type": "string",
            "description": "Resumen de lo realizado: entradas, procesamiento y resultado.",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Archivos y fuentes de origen utilizados (lineage).",
        },
        "params": {
            "type": "object",
            "additionalProperties": {},
            "description": "Parámetros aplicados (buffers, umbrales, bandas, EPSG, ...).",
        },
        "script": {
            "type": "string",
            "description": "Script o consulta SQL exacta ejecutada.",
        },
        "duration_seconds": {
            "type": "number",
            "description": "Tiempo total de procesamiento en segundos.",
        },
        "tags": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Etiquetas para categorizar la ejecución.",
        },
        "memory_note": {
            "type": "string",
            "description": "Lección a recordar entre sesiones (1-3 frases, sin código).",
        },
        "script_id": {
            "type": "string",
            "description": "De qué trata la lección o el error: la tool, script, análisis o workflow (p. ej. "
                           "'KriptomGis/Analisis/ndvi') y queda conectado a él en el cerebro.",
        },
        "server": {
            "type": "string",
            "description": "Programa del que trata (gee, qgis, arcgispro...) si no es de una tool o script concreto.",
        },
    },
    "required": ["task", "summary"],
}

INGEST_DOCUMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "file_path": {
            "type": "string",
            "description": "Ruta absoluta (o relativa al repo) del documento a ingerir.",
        },
        "doc_name": {
            "type": "string",
            "description": "Nombre opcional del documento (default: nombre del archivo).",
        },
        "destino": {
            "type": "string",
            "enum": ["auto", "docs", "skill"],
            "default": "auto",
            "description": (
                "auto (recomendado): clasifica solo — procedimiento ejecutable -> skill, "
                "normas/teoría -> Docs del cerebro. También puedes forzar docs o skill."
            ),
        },
    },
    "required": ["file_path"],
}

DISTILL_DOCUMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "file_path": {"type": "string", "description": "Ruta del documento (PDF, DOCX, XLSX, PPTX, HTML, CSV...)."},
        "focus": {"type": "string", "description": "Temas de interés separados por coma (sube la relevancia de esos bloques)."},
        "max_chars": {"type": "integer", "description": "Tope de caracteres del destilado (default: 30% del documento, 1500-8000)."},
        "save": {
            "type": "boolean", "default": False,
            "description": "False (default): devuelve el destilado para que lo revises; True: lo guarda tal cual en el cerebro de aprendizaje.",
        },
    },
    "required": ["file_path"],
}

SAVE_TO_BRAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "Título corto y específico del conocimiento."},
        "body": {"type": "string", "description": "Contenido en Markdown: solo lo relevante (cifras, requisitos, definiciones, pasos)."},
        "type": {"type": "string", "enum": ["note", "lesson", "doc", "concept"], "default": "note"},
        "tags": {"type": "array", "items": {"type": "string"}, "description": "Etiquetas para buscarlo después."},
        "source": {"type": "string", "description": "Documento o URL de origen (para trazabilidad)."},
        "related": {"type": "array", "items": {"type": "string"}, "description": "IDs de nodos relacionados (opcional)."},
    },
    "required": ["title", "body"],
}

ENSURE_VAULT_SCHEMA = {"type": "object"}

READ_MEMORY_SCHEMA = {
    "type": "object",
    "properties": {
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Número máximo de entradas a devolver por índice.",
        },
    },
}

GATEWAY_HEALTH_SCHEMA = {"type": "object", "properties": {}}

MEMORY_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Palabras clave de la consulta (ej. 'reconexion backend circuit breaker').",
        },
        "sources": {
            "type": "array",
            "items": {"type": "string", "enum": ["scripts", "logs", "memoria", "docs", "skills", "learning"]},
            "description": ("Subconjunto de fuentes donde buscar. Omitelo para buscar en todas menos 'logs' (los "
                            "trabajos anteriores, que son historial): pidelos con ['logs'] solo si hace falta."),
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Número máximo de resultados a devolver, ordenados por relevancia.",
        },
    },
    "required": ["query"],
}

BRAIN_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "Palabras clave de la consulta (ej. 'errores frecuentes spatialite').",
        },
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro donde buscar: 'base' (conocimiento del desarrollador, incrustado en producción), 'learning' (aprendizaje del usuario) o 'ambos'.",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 30,
            "default": 10,
            "description": "Número máximo de resultados.",
        },
        "tipos": {
            "type": "array",
            "items": {"type": "string", "enum": ["script", "tool", "skill", "lesson", "error", "doc", "job", "note",
                                                  "workflow", "folder", "concept"]},
            "description": ("Opcional: solo estos tipos de nodo (p. ej. ['script'] para scripts y tools reutilizables). "
                            "Sin el, todos menos 'job' (trabajos anteriores): pidelos con ['job'] solo si hace falta."),
        },
    },
    "required": ["query"],
}

BRAIN_READ_SCHEMA = {
    "type": "object",
    "properties": {
        "nota": {
            "type": "string",
            "description": "`id` del nodo que devuelve buscar_en_cerebro (ej. 'job:2026..._test_gee') o su título.",
        },
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro donde buscar la nota.",
        },
    },
    "required": ["nota"],
}

BRAIN_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "brain": {
            "type": "string",
            "enum": ["base", "learning", "ambos"],
            "default": "ambos",
            "description": "Cerebro cuyas notas listar.",
        },
    },
}

SPATIAL_DB_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "detail": {
            "type": "boolean",
            "default": True,
            "description": "Si true, incluye tablas y capas vectoriales por BD.",
        },
    },
}

SPATIAL_DB_SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {
            "type": "string",
            "description": "Nombre registrado (atlasgeo-cli add-spatial-db) o ruta a la BD.",
        },
        "table": {
            "type": "string",
            "description": "Tabla a inspeccionar. Si se omite, devuelve tablas y capas.",
        },
    },
    "required": ["db"],
}

SPATIAL_DB_WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string", "description": "Nombre registrado o ruta a la BD (SpatiaLite/GeoPackage)."},
        "sql": {
            "type": "string",
            "description": (
                "Sentencias de ESCRITURA/DDL: INSERT, UPDATE ... WHERE, CREATE TABLE/INDEX, ALTER TABLE ... ADD y las "
                "funciones de SpatiaLite (AddGeometryColumn, CreateSpatialIndex...). Hasta 20 sentencias separadas por ';': "
                "TODAS se validan antes de ejecutar la primera."
            ),
        },
        "confirm_destructive": {
            "type": "boolean",
            "default": False,
            "description": (
                "SOLO despues de preguntar al usuario y recibir su confirmacion explicita. Lo exigen DROP, DELETE (con o sin "
                "WHERE), TRUNCATE, REPLACE, ALTER ... DROP y UPDATE sin WHERE."
            ),
        },
        "confirm_global_write": {
            "type": "boolean",
            "default": False,
            "description": (
                "Necesario para ESCRIBIR en una BD GLOBAL (registrada, fuera de los workspaces activos). SOLO si el "
                "usuario pidio modificar esa base y lo confirmo tras decirle cual y que cambiaras. En BDs de un workspace "
                "no hace falta."
            ),
        },
    },
    "required": ["db", "sql"],
}


SPATIAL_DB_QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {
            "type": "string",
            "description": "Nombre registrado o ruta a la BD.",
        },
        "sql": {
            "type": "string",
            "description": (
                "Consulta de LECTURA (SELECT/WITH/PRAGMA). Para geometrias usa "
                "ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible."
            ),
        },
        "params": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Parámetros posicionales de la consulta (todas como texto).",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500,
            "default": 20,
            "description": "Número máximo de filas devueltas (aplicado en SQL, no trae la tabla entera a memoria).",
        },
        "attach": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": (
                "Para JOIN entre varias BDs en una sola consulta: mapa {alias: nombre_registrado_o_ruta}. "
                "Cada BD queda disponible como '<alias>.<tabla>' dentro del SQL. "
                "Ej: attach={'ref': 'catastro'} y luego 'SELECT a.*, r.nombre FROM main.parcelas a "
                "JOIN ref.distritos r ON ST_Intersects(a.geom, r.geom)'."
            ),
        },
    },
    "required": ["db", "sql"],
}

SPATIAL_DB_CREATE_INDEX_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string", "description": "Nombre registrado o ruta a la BD."},
        "table": {"type": "string", "description": "Tabla a indexar."},
        "column": {"type": "string", "description": "Columna a indexar."},
        "confirm_global_write": {
            "type": "boolean",
            "default": False,
            "description": (
                "Necesario para ESCRIBIR en una BD GLOBAL (registrada, fuera de los workspaces activos). SOLO si el "
                "usuario pidio modificar esa base y lo confirmo. Se respalda automaticamente antes."
            ),
        },
        "spatial": {
            "type": "boolean",
            "default": False,
            "description": (
                "Si true, crea un indice espacial R-Tree (critico para ST_Intersects/ST_Contains/etc. "
                "en tablas grandes) sobre 'column' como columna de geometria. Si false, crea un indice "
                "B-Tree normal (para WHERE/JOIN/ORDER BY sobre columnas alfanumericas)."
            ),
        },
    },
    "required": ["db", "table", "column"],
}

SPATIAL_DB_EXTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string", "description": "Nombre registrado o ruta a la BD."},
        "table": {"type": "string", "description": "Tabla/capa a inspeccionar."},
        "geom_column": {
            "type": "string",
            "default": "geom",
            "description": "Columna de geometria (default 'geom').",
        },
    },
    "required": ["db", "table"],
}

DB_CREATE_SCHEMA = {
    "type": "object",
    "properties": {
        "format": {"type": "string", "enum": ["gpkg", "spatialite", "gdb"],
                   "description": "gpkg = GeoPackage, spatialite = SpatiaLite (.sqlite), gdb = Geodatabase de archivo."},
        "name": {"type": "string", "description": "Nombre de la base (archivo en outputs/ del workspace)."},
        "target_workspace": {"type": "string",
                             "description": "Workspace donde se crea (por defecto, el de la sesion o de la receta)."},
    },
    "required": ["format", "name"],
    "additionalProperties": False,
}

DB_SAVE_LAYERS_SCHEMA = {
    "type": "object",
    "properties": {
        "db": {"type": "string",
               "description": "Base de destino del workspace: su nombre registrado o su ruta (p. ej. el path de db_create)."},
        "layers": {"type": "array", "minItems": 1,
                   "items": {"type": "object", "properties": {
                       "path": {"type": "string", "description": "Capa vectorial a guardar (archivo)."},
                       "name": {"type": "string", "description": "Nombre de la tabla en la base."}},
                       "required": ["path"]},
                   "description": "Capas a guardar como tablas."},
        "confirm_destructive": {"type": "boolean", "default": False,
                                "description": "Reemplazar tablas que ya existen. SOLO si el usuario lo confirmo."},
    },
    "required": ["db", "layers"],
    "additionalProperties": False,
}

DB_EXTRACT_LAYER_SCHEMA = {
    "type": "object",
    "properties": {
        "source": {"type": "string", "enum": ["spatial_db", "postgis"],
                   "description": "spatial_db = base local registrada (SpatiaLite/GeoPackage); postgis = PostGIS/Supabase."},
        "db": {"type": "string", "description": "Base local registrada (source=spatial_db)."},
        "conn": {"type": "string", "description": "Conexion PostGIS/Supabase registrada (source=postgis)."},
        "schema": {"type": "string", "default": "public", "description": "Esquema (solo PostGIS)."},
        "table": {"type": "string", "description": "Tabla o capa con geometria."},
        "where": {"type": "string", "description": "Filtro por atributo (lo que va despues de WHERE), p. ej. NOMBDIST = 'OXAPAMPA'."},
        "intersects": {"type": "string",
                       "description": "Filtro espacial: ruta de una capa (AOI); solo las entidades que la intersectan."},
        "output_name": {"type": "string", "description": "Nombre del GeoPackage en outputs/ (por defecto el de la tabla)."},
        "replace": {"type": "boolean", "default": False,
                    "description": "Reemplaza el GeoPackage si ya existe. Solo tras confirmarlo con el usuario."},
    },
    "required": ["source", "table"],
    "additionalProperties": False,
}

GEOMETRY_PREFLIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Conexion PostGIS/Supabase registrada. Indica 'conn' O 'db', no ambos.",
        },
        "db": {
            "type": "string",
            "description": "BD SpatiaLite/GeoPackage (nombre registrado o ruta). Indica 'db' O 'conn', no ambos.",
        },
        "table": {"type": "string", "description": "Tabla/capa que se va a usar en el analisis."},
        "schema": {"type": "string", "default": "public", "description": "Esquema (solo PostGIS)."},
        "geom_column": {"type": "string", "default": "geom", "description": "Columna de geometria."},
        "where": {
            "type": "string",
            "description": (
                "Condicion SQL (solo lo que va despues de WHERE, sin ';') que acota el SUBCONJUNTO a usar. Se valida "
                "solo esa parte. Obligatoria en tablas grandes salvo tabla_completa=true."
            ),
        },
        "tabla_completa": {
            "type": "boolean",
            "default": False,
            "description": "Validar la tabla entera. SOLO si el usuario pidio validar toda la tabla.",
        },
    },
    "required": ["table"],
}

POSTGIS_LIST_SCHEMA = {"type": "object"}

POSTGIS_SCHEMA_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Nombre de la conexión PostGIS registrada (atlasgeo add-postgis).",
        },
        "schema": {
            "type": "string",
            "default": "public",
            "description": "Esquema de Postgres (default public).",
        },
        "table": {
            "type": "string",
            "description": "Tabla a inspeccionar. Si se omite, devuelve tablas y capas vectoriales.",
        },
    },
    "required": ["conn"],
}

POSTGIS_QUERY_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Nombre de la conexión PostGIS registrada (atlasgeo add-postgis).",
        },
        "sql": {
            "type": "string",
            "description": (
                "Consulta de LECTURA (SELECT/WITH). Para geometrias usa "
                "ST_AsGeoJSON(geom) o ST_AsText(geom) para salida legible."
            ),
        },
        "params": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Parámetros posicionales de la consulta (todas como texto).",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 500,
            "default": 20,
            "description": "Número máximo de filas devueltas.",
        },
    },
    "required": ["conn", "sql"],
}

DB_MIGRATE_SCHEMA = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "description": "BD de ORIGEN por NOMBRE registrado: una BD espacial (spatial_db_list: SpatiaLite/GeoPackage) "
                           "o una conexion PostGIS (postgis_conn_list).",
        },
        "target": {
            "type": "string",
            "description": "DESTINO. Una conexion PostGIS por NOMBRE (p. ej. el proyecto Supabase que el usuario registro "
                           "en la WebUI) O la RUTA de un archivo .gpkg de una BD registrada o dentro de un workspace (exporta de PostGIS/SpatiaLite a "
                           "GeoPackage: una capa por tabla; if_exists/where/columns/limit_rows valen igual; `schema`, RLS e "
                           "install_postgis no aplican). Nunca pidas ni escribas contrasenas.",
        },
        "tables": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Tablas a migrar. Si se omite, todas las del origen.",
        },
        "where": {
            "type": "object",
            "additionalProperties": {"type": "string"},
            "description": "Migrar solo PARTE de las filas: {tabla: condicion SQL del origen}, p. ej. "
                           "{\"predios\": \"distrito = 'Yanacancha' AND area > 500\"}. Una sola condicion, sin ';'. "
                           "Las tablas sin entrada se copian completas. El plan (dry_run) muestra cuantas filas pasan.",
        },
        "columns": {
            "type": "object",
            "additionalProperties": {"type": "array", "items": {"type": "string"}},
            "description": "Migrar solo ALGUNAS columnas: {tabla: [columnas]} (incluye la de geometria si la quieres). "
                           "Las tablas sin entrada se copian con todas sus columnas.",
        },
        "schema": {
            "type": "string",
            "description": "Esquema destino. Por defecto atlasgeo_<origen> (nuevo, no pisa nada).",
        },
        "source_schema": {
            "type": "string",
            "default": "public",
            "description": "Esquema de origen (solo si el origen es PostGIS).",
        },
        "if_exists": {
            "type": "string",
            "enum": ["fail", "append", "replace"],
            "default": "fail",
            "description": "Si la tabla ya existe en destino: fail (default), append o replace (requiere confirm_replace).",
        },
        "dry_run": {
            "type": "boolean",
            "default": True,
            "description": "true (default): solo el plan (tablas, filas, SRID, avisos) sin escribir. false: ejecuta. "
                           "Muestra el plan al usuario y pide confirmacion antes de poner false.",
        },
        "confirm_replace": {
            "type": "boolean",
            "default": False,
            "description": "Solo con if_exists=replace y confirmacion explicita del usuario: borra esa tabla destino.",
        },
        "confirm_global_write": {
            "type": "boolean",
            "default": False,
            "description": "Solo si el destino es un GeoPackage GLOBAL (registrado, fuera de los workspaces) y el usuario "
                           "pidio escribir en el: se respalda antes. En un workspace o en PostGIS no hace falta.",
        },
        "enable_rls": {
            "type": "boolean",
            "default": True,
            "description": "Activa Row Level Security en las tablas nuevas (recomendado en Supabase).",
        },
        "detalle_columnas": {
            "type": "boolean",
            "default": False,
            "description": "true devuelve cada columna como objeto (origen/destino/tipo). Por defecto el informe es compacto "
                           "para gastar pocos tokens.",
        },
        "limit_rows": {
            "type": "integer",
            "minimum": 1,
            "description": "Solo para pruebas: copia como maximo N filas por tabla.",
        },
        "install_postgis": {
            "type": "boolean",
            "default": False,
            "description": "Instala la extension PostGIS en el destino si falta (es un REQUISITO). Solo con confirmacion "
                           "explicita del usuario; sin esto, la migracion se detiene si PostGIS no esta instalado.",
        },
    },
    "required": ["source", "target"],
}

ENABLE_EXTENSION_SCHEMA = {
    "type": "object",
    "properties": {
        "conn": {
            "type": "string",
            "description": "Conexion PostGIS registrada por NOMBRE (postgis_conn_list). Nunca pidas contrasenas.",
        },
        "extension": {
            "type": "string",
            "enum": ["postgis_raster", "postgis_topology", "postgis_sfcgal", "pgrouting", "h3", "h3_postgis"],
            "description": "Extension de la lista cerrada. Si se omite, devuelve el estado de todas (instalada/disponible), "
                           "sin cambiar nada.",
        },
        "confirm_install": {
            "type": "boolean",
            "default": False,
            "description": "false (default): solo devuelve el plan (SQL) sin instalar. true: instala; usalo SOLO despues de "
                           "mostrar el plan al usuario y recibir su confirmacion explicita en el chat.",
        },
    },
    "required": ["conn"],
}

ATLASGEO_PATHS_SCHEMA = {"type": "object"}

ATLASGEO_EXPERTS_SCHEMA = {"type": "object", "properties": {}}

RELOAD_SCHEMA = {
    "type": "object",
    "properties": {
        "restart": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Backends a reiniciar aunque esten vivos (p. ej. [\"qgis\"] para descartar su estado).",
        },
    },
}

WORKSPACE_LIST_SCHEMA = {"type": "object"}

WORKSPACE_SELECT_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {
            "type": "string",
            "description": "Nombre del workspace elegido por el usuario (acepta '/nombre' o '//nombre').",
        },
    },
    "required": ["name"],
}

WORKSPACE_CREATE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "Nombre del workspace nuevo."},
        "utm_zone": {
            "type": "string",
            "description": "Zona UTM de trabajo para cálculos métricos (p. ej. '18S'). La da el usuario; no la inventes.",
        },
        "path": {
            "type": "string",
            "description": "Carpeta del proyecto. Opcional: si se omite se crea en ~/.atlasgeo/workspaces/<name>; "
                           "si ya existe se mapea tal cual.",
        },
    },
    "required": ["name", "utm_zone"],
}

BIBLIOTECA_FIND_SCHEMA = {
    "type": "object",
    "properties": {
        "texto": {"type": "string", "maxLength": 200,
                  "description": "Palabras del nombre o ruta del archivo (todas deben aparecer), p. ej. 'sentinel 2026'."},
        "tipo": {"type": "string", "maxLength": 40,
                 "description": "Categoria (rasters, nubes_puntos, imagenes, grupos_fotos, scripts, documentos, otros) "
                                "o subtipo (elevacion, imagen, raster, nube_puntos, foto_gps = foto con GPS en el EXIF, "
                                "grupo_fotos = carpeta de fotos con GPS, p. ej. un vuelo de dron)."},
        "bbox": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                 "description": "AOI [minlon, minlat, maxlon, maxlat] en WGS84 (eje X, eje Y): solo archivos que lo "
                                "intersectan."},
        "carpeta": {"type": "string", "maxLength": 60, "description": "Buscar solo en esa carpeta de la Biblioteca."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
    },
    "additionalProperties": False,
}

WORKFLOW_LIST_SCHEMA = {
    "type": "object",
    "properties": {
        "software": {"type": "string", "enum": ["arcgis", "atlas", "envi", "metashape", "qgis"],
                     "description": "Filtrar por programa (atlas = recetas propias de AtlasGeo, multi-programa)."},
        "text": {"type": "string", "maxLength": 200, "description": "Palabras del alias, ruta o nombres de paso."},
    },
    "additionalProperties": False,
}

WORKFLOW_INFO_SCHEMA = {
    "type": "object",
    "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 60, "description": "Alias del workflow."}},
    "required": ["name"],
    "additionalProperties": False,
}

WORKFLOW_VALIDATE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 60, "description": "Alias del workflow."},
        "state": {"type": "array", "items": {"type": "string", "enum": [
            "fotos", "alineado", "profundidad", "nube", "malla", "uv", "textura", "teselas", "dem", "orto"]},
            "description": "Metashape: productos que YA tiene el proyecto (default: solo fotos)."},
        "parameters": {"type": "object", "description": "QGIS/ArcGIS/ENVI: valores de las entradas del modelo."},
        "tool": {"type": "string", "maxLength": 120,
                        "description": "ArcGIS: herramienta de la caja (si tiene varias)."},
    },
    "required": ["name"],
    "additionalProperties": False,
}

WORKFLOW_RUN_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 60, "description": "Alias del workflow."},
        "project": {"type": "string", "description": "Metashape: proyecto (.psx). Sin el, el abierto en la ventana."},
        "from_step": {"type": "integer", "minimum": 1, "default": 1,
                       "description": ("Metashape y recetas de AtlasGeo: retomar desde este paso (el que fallo), sin "
                                       "repetir los anteriores (la receta reutiliza sus resultados).")},
        "target": {"type": "string", "enum": ["auto", "live", "headless"], "default": "auto"},
        "parameters": {"type": "object",
                       "description": ("QGIS/ArcGIS/ENVI y recetas de AtlasGeo: valores de las entradas ({nombre: "
                                       "valor}; rutas de entrada y de salida). workflow_info lista las entradas.")},
        "confirm_overwrite": {"type": "boolean", "default": False,
                                    "description": ("Recetas de AtlasGeo: permite que sus pasos reemplacen salidas que "
                                                    "ya existen. SOLO si el usuario lo confirmo tras decirle cuales.")},
        "tool": {"type": "string", "maxLength": 120,
                        "description": "ArcGIS: herramienta de la caja .atbx a ejecutar (si tiene varias)."},
        "output_dir": {"type": "string", "description": "ENVI: carpeta de salidas (default: junto a la entrada)."},
        "validate_only": {"type": "boolean", "default": False},
        "force": {"type": "boolean", "default": False,
                   "description": "Lanzar aunque la validacion encuentre problemas."},
        "fixed_calibration": {"type": "boolean", "default": False,
                             "description": ("Metashape: fija la calibracion del EXIF antes de AlignPhotos (vuelos "
                                             "solo nadir sin GCP, donde la autocalibracion aplasta el DEM). Usala "
                                             "si AlignPhotos fallo por deriva de la focal.")},
    },
    "required": ["name"],
    "additionalProperties": False,
}

JOB_CONFIRMATION_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["propose", "status", "approve", "reject"],
                   "description": ("propose: tras un fallo en un workspace con errores=confirmar, deja tu arreglo "
                                   "para que el usuario decida. approve/reject: SOLO si el usuario lo dijo en el "
                                   "chat. status: propuestas pendientes o una concreta.")},
        "workflow": {"type": "string", "maxLength": 60, "description": "Alias del workflow que fallo (propose)."},
        "proposal": {"type": "string", "maxLength": 2000,
                      "description": "Que fallo y que vas a cambiar, en palabras del usuario (propose)."},
        "retry": {"type": "object", "description": ("Argumentos de workflow_run para el reintento (from_step, "
                                                         "parameters, force...).")},
        "id": {"type": "string", "maxLength": 16, "description": "Id de la propuesta (approve/reject/status)."},
    },
    "required": ["action"],
    "additionalProperties": False,
}

_RECIPE_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": ["string", "path", "layer", "number", "integer", "boolean", "object", "array"],
                 "description": ("layer = capa de entrada: una ruta, o un subconjunto de una base {\"source\": "
                                 "\"spatial_db\"|\"postgis\", \"db\"|\"conn\", \"table\", \"where\"} que se "
                                 "extrae al workspace antes de empezar.")},
        "description": {"type": "string", "maxLength": 300},
        "required": {"type": "boolean"},
        "default": {},
    },
    "required": ["type"],
    "additionalProperties": False,
}

_RECIPE_STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$",
               "description": "Id del paso para referenciar su resultado: ${steps.<id>.<campo>}."},
        "tool": {"type": "string", "minLength": 1, "maxLength": 120, "description": "Tool del gateway."},
        "server": {"type": "string", "maxLength": 60, "description": "Servidor de la tool (qgis, metashape...)."},
        "description": {"type": "string", "maxLength": 300},
        "arguments": {"type": "object", "description": "Argumentos EXACTOS que funcionaron, con referencias ${...}."},
        "wait": {"type": "boolean", "default": True,
                 "description": "Esperar el job largo que lance la tool (Metashape, ODM) antes del siguiente paso."},
        "timeout_min": {"type": "number", "exclusiveMinimum": 0},
        "when": {"description": ("Condicion: texto como \"${steps.ndvi.scenes_used} >= 3 and ${inputs.x} == 'a'\" "
                                 "(==, !=, >, >=, <, <=, and, or, not) o el objeto AND/OR/NOT/EQ/NE/GT/GTE/LT/LTE."),
                 "oneOf": [{"type": "boolean"}, {"type": "object"}, {"type": "string"}]},
        "repeat": {"type": "integer", "minimum": 1, "maximum": 100,
                   "description": "Repite el mismo paso N veces (predeterminado 1)."},
        "control": {"type": "string", "enum": sorted(recipes.CONTROL_TYPES),
                    "description": ("Bloque de control (tool='atlas_control'). Decisiones if (switch), and, or, xor "
                                    "(lista de condiciones: todas / alguna / exactamente una) y not: salida 1 = se cumple, "
                                    "salida 2 = no se cumple (sin salida 2 la receta se DETIENE y avisa). notify: aviso en la WebUI "
                                    "y en Windows con 'message'. stop: termina la receta como 'detenida' con 'message'. "
                                    "script ejecuta Python escrito en 'code' o leido de 'file' (.py) en el sandbox de AtlasGeo, "
                                    "tras la revision de seguridad de run_generated_script; recibe 'arguments' como ARGS y la ultima linea JSON "
                                    "que imprime es su resultado. workspace copia un artifact al workspace indicado y devuelve path(s). "
                                    "timer espera segun 'timer' (duracion, hora del dia o archivo) antes de seguir. "
                                    "FOR EACH acepta items con rutas previas; su cuerpo recibe ${loop.item}, ${loop.index}, ${loop.count}. "
                                    "Al salir resume valid_items, invalid_items, unvalidated_items, valid_count, invalid_count, all_valid y any_valid.")},
        "expression": {"description": "Condicion del bloque (mismo formato que 'when').",
                       "oneOf": [{"type": "object"}, {"type": "array"}, {"type": "boolean"}, {"type": "string"}]},
        "count": {"type": "integer", "minimum": 1, "maximum": 100},
        "items": {"type": "array", "minItems": 1, "maxItems": 100, "items": {"type": "string"},
                  "description": "FOR EACH: lista de referencias a resultados previos; el cuerpo recibe ${loop.item}, ${loop.index} (desde 0) y ${loop.count}."},
        "message": {"type": "string", "maxLength": 500,
                    "description": "Texto de notify/stop; admite referencias ${...}."},
        "timer": {"type": "object", "description": ("Caja timer: {\"mode\": \"duration\", \"seconds\": 300} espera ese "
                                                    "tiempo; {\"mode\": \"until\", \"time\": \"22:30\"} hasta esa hora local "
                                                    "(manana si ya paso); {\"mode\": \"file\", \"path\": \"${steps.x.output_path}\", "
                                                    "\"timeout_min\": 60} hasta que el archivo exista y deje de crecer. "
                                                    "Tope: 24 h. Resultado: waited_s (y path en modo file)."),
                  "properties": {"mode": {"type": "string", "enum": list(recipes.TIMER_MODES)},
                                 "seconds": {"type": "number", "exclusiveMinimum": 0, "maximum": recipes.TIMER_MAX_S},
                                 "time": {"type": "string", "pattern": recipes.TIME_PATTERN},
                                 "path": {"type": "string"},
                                 "timeout_min": {"type": "number", "exclusiveMinimum": 0,
                                                 "maximum": recipes.TIMER_MAX_MIN}},
                  "required": ["mode"], "additionalProperties": False},
        "language": {"type": "string", "enum": list(recipes.SCRIPT_LANGUAGES)},
        "code": {"type": "string", "maxLength": 200000, "description": "Codigo del script (control=script); o usa 'file'."},
        "file": {"type": "string", "description": "Ruta de un script .py (control=script); se lee al ejecutar."},
        "artifact": {"type": "string", "description": "Referencia a un archivo de salida anterior, p. ej. ${steps.gee.output_path}."},
        "workspace": {"type": "string", "description": "Nombre del workspace registrado que recibirá el artefacto."},
        "filename": {"type": "string", "description": "Nombre opcional para el archivo transferido."},
        "crs": {"type": "object", "description": ("CRS del paso: {\"mode\": \"input\"|\"previous\"|\"workspace\"|"
                                                  "\"manual\", \"epsg\": 32718}. Las entradas en otro CRS se "
                                                  "reproyectan solas antes de ejecutar la tool. Sin crs: el del workspace."),
                "properties": {"mode": {"type": "string", "enum": ["input", "previous", "workspace", "manual"]},
                               "epsg": {"type": "integer"}},
                "required": ["mode"], "additionalProperties": False},
    },
    "required": ["id", "tool"],
    "additionalProperties": False,
}

WORKFLOW_SAVE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 60, "description": "Alias de la receta."},
        "recipe": {
            "type": "object",
            "properties": {
                "description": {"type": "string", "maxLength": 1000},
                "inputs": {"type": "object", "additionalProperties": _RECIPE_INPUT_SCHEMA},
                "steps": {"type": "array", "minItems": 1, "maxItems": 50, "items": _RECIPE_STEP_SCHEMA},
                "outputs": {"type": "object", "additionalProperties": {"type": "string"},
                            "description": "Productos finales: {nombre: '${steps.<id>.<campo>}'}."},
                "layout": {"type":"object", "properties":{"nodes":{"type":"object"},"links":{"type":"array","items":{"type":"array","items":{"type":["string","number"]}}}},"additionalProperties":False},
            },
            "required": ["steps"],
            "additionalProperties": False,
        },
        "overwrite": {"type": "boolean", "default": False,
                         "description": "Reemplazar una receta guardada con ese nombre: SOLO si el usuario lo confirmo."},
    },
    "required": ["name", "recipe"],
    "additionalProperties": False,
}

WORKFLOW_CANVAS_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["open", "begin", "update", "validate", "save", "finish"]},
        "name": {"type": "string", "minLength": 1, "maxLength": 60,
                 "description": "Receta a crear o editar (begin). Si es la abierta en el editor, se parte de lo que ve."},
        "session_id": {"type": "string", "minLength": 1, "maxLength": 32},
        "recipe": {"type": "object", "description": "Snapshot completo de la receta: inputs, steps, outputs y layout."},
        "overwrite": {"type": "boolean", "default": False},
    },
    "required": ["action"],
    "additionalProperties": False,
}

WORKFLOW_JOB_SCHEMA = {
    "type": "object",
    "properties": {
        "job_id": {"type": "string", "maxLength": 64, "description": "job_id de workflow_run (vacio = ultimas corridas)."},
        "action": {"type": "string", "enum": ["status", "cancel"], "default": "status"},
    },
    "additionalProperties": False,
}

JOB_WATCH_SCHEMA = {
    "type": "object",
    "properties": {"job_id": {"type": "string", "minLength": 1, "maxLength": 64, "description": "job_id del proceso."}},
    "required": ["job_id"],
    "additionalProperties": False,
}

EMPTY_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}

RESOLVE_RESOURCE_SCHEMA = {
    "type": "object",
    "properties": {
        "nombre": {"type": "string", "minLength": 1, "maxLength": 200,
                   "description": "Nombre (o parte) del archivo buscado, p. ej. 'dem_oxapampa'."},
    },
    "required": ["nombre"],
    "additionalProperties": False,
}

WORKSPACE_CATALOG_SCHEMA = {
    "type": "object",
    "properties": {
        "workspace": {
            "type": "string",
            "description": "Nombre del workspace cargado (atlasgeo add-workspace). OPcional: si se omite usa el workspace ACTIVO.",
        },
        "category": {
            "type": "string",
            "enum": list(workspace.CATEGORY_ORDER),
            "description": "Filtrar por categoría (default: todas).",
        },
        "max_files": {
            "type": "integer",
            "minimum": 5,
            "maximum": 2000,
            "default": 200,
            "description": "Máximo de archivos por categoría en la respuesta.",
        },
    },
}

WORKSPACE_REFRESH_SCHEMA = {
    "type": "object",
    "properties": {
        "workspace": {
            "type": "string",
            "description": "Nombre del workspace a re-escanear (catálogo en disco se actualiza).",
        },
    },
    "required": ["workspace"],
}
