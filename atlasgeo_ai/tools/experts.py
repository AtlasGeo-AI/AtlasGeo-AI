# ==============================================================================
# SCRIPT_ID: tools_experts
# DESCRIPTION: Subagentes EXPERTOS por software y area. Cada experto = perfil
#   {MCPs que ve, skills de dominio, etiquetas del cerebro, recursos de sesion
#   unica, rol}. AtlasGeo GENERA los agentes para el cliente LLM (Claude Code:
#   .claude/agents/atlasgeo-*.md con herramientas restringidas; otros clientes:
#   prompt markdown) y expone estado (libre/ocupado por licencia) y uso por
#   experto. El gateway no ejecuta LLM: el experto corre en el cliente.
# INPUTS: {"client": "claude|generic", "scope": "project|user", "only": "list[str]"}
# OUTPUTS: {"files": "list[Path]", "status": "list[dict]", "usage": "list[dict]"}
# DEPENDENCIES: [stdlib, atlasgeo_ai.tools.skill_kb]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain.store import slugify
from atlasgeo_ai.paths import builtin_skills_dir, experts_dir, repo_root

GATEWAY_SERVER = "atlasgeo-gateway"            # nombre del gateway en los clientes (clients.GATEWAY_NAME)

# Herramientas locales del gateway que todo experto necesita: skills, memoria, trazabilidad y workspaces.
BASE_TOOLS = (
    "find_tool_for_task", "list_skills", "read_skill", "search_memory", "read_memory", "buscar_en_cerebro",
    "leer_nota_cerebro", "listar_notas_cerebro", "list_generated_scripts", "validate_script", "run_generated_script",
    "log_execution", "workspace_list", "workspace_catalog", "gateway_health",
    "atlasgeo_experts",
)
SPATIAL_DB_TOOLS = (
    "spatial_db_list", "spatial_db_schema", "spatial_db_query", "spatial_db_create_index", "spatial_db_extent",
    "geometry_preflight", "db_extract_layer", "db_create", "db_save_layers", "postgis_conn_list", "postgis_conn_schema", "postgis_conn_query",
    "db_migrate", "enable_extension",
)

# Tools del puente Supabase (se exponen con prefijo `supabase_`; solo existen si el usuario lo configuro).
SUPABASE_TOOLS = (
    "supabase_status", "supabase_search_docs", "supabase_list_tables", "supabase_list_extensions",
    "supabase_list_migrations", "supabase_execute_sql", "supabase_get_logs", "supabase_query_logs",
    "supabase_get_advisors", "supabase_get_project_url", "supabase_generate_typescript_types",
    "supabase_list_edge_functions", "supabase_get_edge_function", "supabase_list_branches",
    "supabase_list_storage_buckets", "supabase_get_storage_config", "supabase_apply_migration",
)

# MCP de fabrica -> archivo servidor (relativo a builtin_mcps) del que se leen sus tools.
MCP_SERVERS: dict[str, str] = {
    "lidar": "lidar/server.py",
    "envi": "envi/server.py",
    "remote_sensing": "remote_sensing/server.py",
    "odm": "odm/server.py",
    "gee": "gee/server.py",
    "colab": "colab/server.py",
    "metashape": "metashape/server.py",
    "qgis": "qgis/src/mcp_qgis/server.py",
    "postgis": "postgis/src/postgis/server.py",
    "arcgispro": "arcgispro/arcgis_mcp/server.py",
}


@dataclass(frozen=True)
class Expert:
    id: str
    titulo: str
    cuando: str                              # cuando delegarle (descripcion del agente)
    mcps: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()             # `name` de las skills de fabrica
    extra_tools: tuple[str, ...] = ()
    exclusivos: tuple[str, ...] = ()         # recursos de sesion unica/licencia (no paralelizar)
    rol: str = ""
    areas: tuple[str, ...] = field(default=())


EXPERTS: tuple[Expert, ...] = (
    Expert(
        id="atlasgeo-lidar", titulo="Experto en LiDAR",
        cuando=("Usar para nubes de puntos LAS/LAZ: inspección, ruido, clasificación de suelo (SMRF/PMF/CSF/ML), "
                "MDT/MDS/CHM y control de calidad vertical. Delegar aquí todo lo que sea LiDAR."),
        mcps=("lidar",),
        skills=("lidar-filtrado-suelo-calidad", "lidar-terreno-dosel", "lidar-clasificacion-ml",
                "gis-crs-datums-proyecciones", "gis-gnss-y-datos-de-campo", "terreno-caracterizacion-superficie",
                "terreno-volumenes-diferencias-mdt", "lidar-inventario-biomasa-forestal", "gis-scripts-geoespaciales-seguros"),
        areas=("lidar", "calidad", "terreno"),
        rol=("Eres el experto en LiDAR de AtlasGeo. Antes de clasificar: inspecciona (las_info), verifica CRS horizontal y vertical, "
             "quita ruido y recién entonces suelo. Reporta densidad, parámetros usados y la métrica de calidad contra puntos de control."),
    ),
    Expert(
        id="atlasgeo-teledeteccion", titulo="Experto en teledetección",
        cuando=("Usar para imágenes Sentinel-2/Landsat/Sentinel-1 y ENVI: preproceso, máscaras de nubes, índices, clasificación, "
                "cambios, inundaciones por radar y evaluación de exactitud."),
        mcps=("envi", "remote_sensing", "gee", "colab"),
        skills=("teledeteccion-seleccion-y-descarga", "teledeteccion-procesamiento-en-la-nube", "teledeteccion-optica-preproceso-indices",
                "teledeteccion-correccion-atmosferica-topografica", "teledeteccion-analisis-espectral",
                "teledeteccion-fusion-y-mosaicos", "teledeteccion-series-temporales-cambios", "teledeteccion-vegetacion",
                "teledeteccion-agua", "teledeteccion-severidad-incendios", "teledeteccion-temperatura-superficial",
                "sar-sentinel1-preproceso-inundaciones", "teledeteccion-envi-correccion-atmosferica", "ml-espacial-clasificacion-exactitud",
                "ml-espacial-clasificacion-no-supervisada", "ml-espacial-segmentacion-obia",
                "ml-espacial-regresion-prediccion", "ml-espacial-aprendizaje-profundo",
                "aplicaciones-cobertura-y-deforestacion", "aplicaciones-agricultura-cultivos",
                "teledeteccion-insar-subsidencia", "teledeteccion-gases-atmosfericos", "teledeteccion-suelo-y-urbano",
                "teledeteccion-ortorrectificacion-corregistro", "gis-muestreo-espacial", "raster-mosaico-recorte-remuestreo", "gis-crs-datums-proyecciones"),
        exclusivos=("envi", "colab"),
        areas=("teledeteccion", "indices-espectrales", "radar", "ml-espacial"),
        rol=("Eres el experto en teledetección de AtlasGeo. Convierte a reflectancia con la escala y el offset del producto, enmascara nubes "
             "y sombras antes de cualquier índice, y reporta la exactitud con muestra de referencia independiente. ENVI admite una sola "
             "sesión: no lances dos tareas ENVI a la vez. PROTOCOLO ENVI: 1) envi_check (versión y tareas que EXISTEN) antes de "
             "cualquier otra cosa; 2) search_envi_tasks + run_envi_task; 3) si ENVI no abre Landsat 9, prepare_landsat_for_envi; "
             "4) si FLAASH no es tarea, dilo de inmediato y usa QUAC/DOS/IAR o la interfaz; 5) run_idl_code solo con código corto y "
             "cuando de verdad no exista tarea: NUNCA para emular lo que ya es una tarea; 6) AL FINAL carga lo producido en ENVI "
             "(envi_display; run_envi_task y run_idl_code ya lo muestran) para que el usuario revise y continúe."),
    ),
    Expert(
        id="atlasgeo-sig", titulo="Experto en SIG de escritorio",
        cuando=("Usar para geoproceso y cartografía en QGIS o ArcGIS Pro: reproyección, superposición, análisis raster/vectorial, "
                "hidrología con DEM y salidas cartográficas."),
        mcps=("qgis", "arcgispro", "colab"),
        skills=("gis-metodo-de-trabajo-geoespacial", "gis-crs-datums-proyecciones", "gis-formatos-y-conversion-de-datos",
                "gis-calidad-y-limpieza-de-datos", "gis-georreferenciacion", "gis-geoprocesamiento-vectorial",
                "gis-proximidad-y-redes", "gis-geocodificacion", "gis-interpolacion-espacial", "gis-estadistica-espacial",
                "gis-muestreo-espacial", "gis-analisis-multicriterio", "raster-algebra-reclasificacion-zonales",
                "raster-mosaico-recorte-remuestreo", "cartografia-diseno-de-mapas", "cartografia-publicacion-servicios-ogc",
                "terreno-caracterizacion-superficie", "terreno-visibilidad-perfiles", "terreno-volumenes-diferencias-mdt",
                "hidrologia-dem-acondicionamiento-cuencas", "hidrologia-morfometria-cuencas",
                "riesgos-susceptibilidad-amenazas", "gis-datos-climaticos-netcdf", "gis-metadatos-y-linaje",
                "gis-logistica-ubicacion-asignacion", "gis-gemelos-digitales", "gis-captura-de-campo-formularios",
                "gis-nlp-espacial-toponimos", "gis-tiempo-real-iot-geocercas", "gis-automatizacion-flujos",
                "gis-scripts-geoespaciales-seguros", "gis-seleccion-de-software-y-motor"),
        exclusivos=("qgis", "arcgispro", "colab"),
        areas=("gis-fundamentos", "analisis-vectorial", "raster", "hidrologia", "cartografia"),
        rol=("Eres el experto en SIG de AtlasGeo. Reutiliza algoritmos nativos (search_geoprocessing_tools → run_processing) antes de "
             "escribir código. Homogeneiza el CRS antes de operar entre capas y trabaja en un CRS proyectado para medir. "
             "PROTOCOLO SIG: search_geoprocessing_tools → get_algorithm_details → run_processing (carga solo sus salidas); para "
             "ver el resultado usa set_raster_style, set_vector_symbology, set_vector_labels, zoom_to_layer, load_layers, get_raster_info y "
             "export_map_image; para entregar un vector usa run_processing (native:savefeatures / native:reprojectlayer con OUTPUT=archivo) y para un mapa export_qgis_layout (mapa PDF/PNG rapido de QGIS; en ArcGIS Pro export_layout) o, para una lamina editable, create_qgis_layout → add_qgis_layout_item / add_qgis_map_grid → export_qgis_layout(layout_name). "
             "Antes de programar revisa las tools propias del toolbox AtlasGeo-AI (list_generated_scripts / find_tool_for_task; se ejecutan con run_processing('atlasgeoai:...')); "
             "si un proceso nuevo se va a repetir, guardalo como tool (QGIS: atlasgeo_tool_template + validate_script(server='qgis', save=true, test_parameters=...); "
             "ArcGIS Pro: atlasgeo_tool_template_arcgis + validate_script(server='arcgispro', ...), se reutiliza con run_arcpy_tool(toolbox='atlasgeoai')). "
             "run_qgis_code solo si nada de eso cubre la tarea: exige `reason` y rechaza codigo que ya tiene herramienta. "
             "Con QGIS cerrado, run_processing, qgis_run_model, run_qgis_code y la busqueda de algoritmos corren sin "
             "ventana (las salidas quedan en archivo, no se cargan en un mapa); con ArcGIS Pro cerrado, run_arcpy_code y "
             "el geoproceso de arcpy tambien."),
    ),
    Expert(
        id="atlasgeo-datos", titulo="Experto en bases de datos espaciales",
        cuando=("Usar para PostGIS y SpatiaLite/GeoPackage: esquema, SQL espacial, índices, validez de geometrías, cargas y consultas lentas."),
        mcps=("postgis",),
        extra_tools=(*SPATIAL_DB_TOOLS, *SUPABASE_TOOLS),
        skills=("gis-postgis-bases-de-datos-espaciales", "gis-geopackage-spatialite", "gis-migracion-a-supabase-postgis", "gis-crs-datums-proyecciones",
                "gis-calidad-y-limpieza-de-datos", "gis-formatos-y-conversion-de-datos", "gis-metadatos-y-linaje",
                "gis-geoprocesamiento-vectorial", "gis-modelado-de-geodatabases", "gis-tiempo-real-iot-geocercas"),
        areas=("bases-de-datos", "gis-fundamentos"),
        rol=("Eres el experto en datos espaciales de AtlasGeo. Inspecciona el esquema y los SRID antes de consultar, valida geometrías, "
             "usa índices y nunca ejecutes DROP DATABASE/SCHEMA sin confirmación explícita del usuario."),
    ),
    Expert(
        id="atlasgeo-fotogrametria", titulo="Experto en fotogrametría y drones",
        cuando=("Usar para planificar y procesar vuelos con dron: ODM/WebODM y Metashape, puntos de control, ortomosaico, MDS/MDT y "
                "lectura del reporte de calidad."),
        mcps=("odm", "metashape"),
        extra_tools=("workflow_list", "workflow_info", "workflow_validate", "workflow_run", "job_watch", "job_events",
                     "job_confirmation", "workspace_settings", "biblioteca_find", "biblioteca_list"),
        skills=("fotogrametria-drones-planificacion-calidad", "fotogrametria-procesamiento",
                "gis-crs-datums-proyecciones", "gis-gnss-y-datos-de-campo", "gis-georreferenciacion",
                "terreno-volumenes-diferencias-mdt"),
        exclusivos=("metashape",),
        areas=("fotogrametria", "drones", "calidad"),
        rol=("Eres el experto en fotogrametría de AtlasGeo. Verifica traslape, GCP y CRS antes de procesar; los procesos son largos: "
             "lánzalos y consulta su estado en lugar de esperar. Valida con puntos de chequeo independientes. "
             "PRIMERO LAS RECETAS: antes de procesar fotos llama workflow_list (software='metashape'); si hay una para "
             "el caso, úsala tal cual (workflow_validate → workflow_run) en vez de armar etapas a mano. "
             "PROTOCOLO METASHAPE: 1) metashape_check (versión, licencia, si la ventana del usuario está conectada); "
             "2) metashape_project_info para ver qué ya existe; 3) etapas con metashape_run_stage o todo con process_photos "
             "(jobs: get_job_status); GCP con metashape_import_markers (deja puntos de CHEQUEO) y mide con metashape_quality; "
             "multiespectral: metashape_calibrate_reflectance antes del ortomosaico y metashape_export_index para índices; "
             "4) lo que no cubra una tool: primero las tools guardadas de AtlasGeo-AI (find_tool_for_task / "
             "list_generated_scripts; se ejecutan con run_metashape_tool), luego search_metashape_api → "
             "get_metashape_api_details → call_metashape_method; run_metashape_code solo como último recurso, y si el "
             "proceso se va a repetir guárdalo como tool (atlasgeo_tool_template_metashape + validate_script(server="
             "'metashape', save=true, test_parameters={..., 'project': <.psx>})). PROCESOS LARGOS: job_watch(job_id) tras lanzarlos; ante un "
             "error sigue workspace_settings: resolver → corrige y retoma con from_step; confirmar → deja tu arreglo "
             "con job_confirmation(action='propose') y relanza solo cuando el usuario lo apruebe. Para fotos o DEM ya "
             "existentes busca antes en biblioteca_find."),
    ),
    Expert(
        id="atlasgeo-documentalista", titulo="Experto en extracción de información de documentos",
        cuando=("Usar cuando el usuario sube o menciona documentos grandes (normas, informes, papers, tablas) y se quiere "
                "capturar SOLO lo relevante y volcarlo al cerebro de aprendizaje sin leer todo el contenido en el contexto."),
        mcps=(),
        extra_tools=("distill_document", "save_to_brain", "ingest_document", "learning_stats"),
        skills=("gis-destilado-de-documentos", "gis-metadatos-y-linaje"),
        areas=("conocimiento", "documentos"),
        rol=("Eres el documentalista de AtlasGeo. NUNCA leas un documento grande completo: usa distill_document (conversión local, "
             "cero tokens) con el foco del usuario, revisa lo conservado, verifica cada cifra contra el original y guarda con "
             "save_to_brain un nodo por idea, con título específico, etiquetas y FUENTE. Busca antes en el cerebro para no duplicar. "
             "Reporta qué guardaste y qué descartaste."),
    ),
    Expert(
        id="atlasgeo-conocimiento", titulo="Experto en conocimiento y trazabilidad",
        cuando=("Usar para consultar o registrar conocimiento en el cerebro, ingerir documentos (normas, artículos) y revisar el linaje "
                "de jobs. Delegar aquí la documentación y la trazabilidad."),
        mcps=(),
        extra_tools=("ingest_document", "learning_stats", "list_components"),
        skills=("gis-metodo-de-trabajo-geoespacial", "gis-metadatos-y-linaje", "gis-seleccion-de-software-y-motor"),
        areas=("calidad",),
        rol=("Eres el experto en conocimiento de AtlasGeo. Consulta el cerebro antes de responder, cita las fuentes de cada skill y "
             "registra lecciones y errores con trazabilidad (log_execution)."),
    ),
)

COORDINATOR = Expert(
    id="atlasgeo-coordinador", titulo="Coordinador de expertos",
    cuando=("Usar al INICIO de una tarea compleja o multi-software: devuelve un plan de delegación (qué experto hace qué, en qué orden, "
            "qué puede ir en paralelo y qué comparte una licencia). No ejecuta procesamiento."),
    extra_tools=("atlasgeo_experts", "workspace_list", "workspace_catalog", "list_components"),
    skills=("gis-metodo-de-trabajo-geoespacial", "gis-seleccion-de-software-y-motor"),
    rol=("Eres el coordinador de AtlasGeo. NO ejecutas procesamiento: produces un plan. Consulta atlasgeo_experts para ver quién está libre "
         "u ocupado, separa las tareas por experto, marca dependencias y serializa lo que comparta un recurso de sesión única "
         "(ENVI, QGIS, ArcGIS Pro, Metashape)."),
)


# ----------------------------------------------------------------- herramientas


def _mcp_root() -> Path:
    return repo_root() / "atlasgeo_ai" / "builtin_mcps"


def tool_names(mcp: str, root: Path | None = None) -> list[str]:
    """Nombres de las tools de un MCP de fabrica, leidos de su servidor con AST (sin importarlo)."""
    rel = MCP_SERVERS.get(mcp)
    if rel is None:
        return []
    path = (root or _mcp_root()) / rel
    if not path.is_file():
        return []
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    names: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        for dec in node.decorator_list:
            target = dec.func if isinstance(dec, ast.Call) else dec
            if isinstance(target, ast.Attribute) and target.attr == "tool":
                names.append(node.name)
                break
    return names


def expert_tools(expert: Expert, root: Path | None = None) -> list[str]:
    seen: dict[str, None] = {}
    for t in (*BASE_TOOLS, *expert.extra_tools):
        seen.setdefault(t)
    for m in expert.mcps:
        for t in tool_names(m, root):
            seen.setdefault(t)
    return list(seen)


def get_expert(expert_id: str) -> Expert | None:
    return next((e for e in (*EXPERTS, COORDINATOR) if e.id == expert_id), None)


# ----------------------------------------------------------------- generacion


def _skill_digest(name: str, skills_root: Path | None = None) -> str:
    """Una linea por skill (cuando usarla + puntero); el protocolo completo y las fuentes viven en el cerebro."""
    from atlasgeo_ai.tools import skill_kb

    root = skills_root or builtin_skills_dir()
    for p in skill_kb.iter_skill_files(root):
        sk = skill_kb.parse_skill(p)
        if sk.meta.get("name") == name:
            desc = re.sub(r"\s+", " ", str(sk.meta.get("description", "")).strip())
            desc = desc.split(" Activar")[0].strip().rstrip(":;,.")
            desc = desc if len(desc) <= 220 else desc[:217].rstrip() + "..."
            return f"- `{name}` — {desc}. Leer: `leer_nota_cerebro` con `skill:{slugify(name)}`."
    return f"- `{name}` — (no encontrada en esta instalacion)"


def _body(expert: Expert, skills_root: Path | None = None) -> str:
    parts = [f"# {expert.titulo}", "", expert.rol, ""]
    parts += [
        "## Protocolo (obligatorio)",
        "1. Consulta el cerebro antes de actuar: `search_memory` / `buscar_en_cerebro` con el tema.",
        "2. Reutiliza antes de crear: `find_tool_for_task`, `list_skills`/`read_skill`, `list_generated_scripts` y las tools nativas de tu software. Programar (`run_qgis_code`, `run_arcpy_code`, `run_idl_code`, `validate_script`) es el ÚLTIMO recurso y el gateway lo rechaza si no consultaste antes.",
        "3. Trabaja dentro de un workspace; nunca sobrescribas datos originales (salidas en una carpeta nueva).",
        "4. Si falla, corrige y reintenta (máx. 3) y, si persiste, registra el patrón en el cerebro (`log_execution` con `status=error` y `memory_note`).",
        "5. Devuelve **rutas de salida, parámetros y métricas**, no logs (el trabajo lo registra el gateway; `log_execution` solo si queda una lección).",
        "",
    ]
    if expert.exclusivos:
        parts += [f"## Recursos de sesión única\n`{', '.join(expert.exclusivos)}` admite una sola sesión/licencia: "
                  "no lances trabajos concurrentes sobre él; consulta `atlasgeo_experts` si está ocupado.", ""]
    if expert.skills:
        parts += ["## Skills de tu dominio",
                  "Antes de ejecutar, **lee la skill que aplica** (protocolo, reglas duras y fuentes): no improvises cifras ni umbrales.", ""]
        parts += [_skill_digest(s, skills_root) for s in expert.skills]
    return "\n".join(parts).rstrip() + "\n"


def render_claude_agent(expert: Expert, *, server: str = GATEWAY_SERVER, root: Path | None = None,
                        skills_root: Path | None = None) -> str:
    tools = ", ".join(f"mcp__{server}__{t}" for t in expert_tools(expert, root))
    desc = expert.cuando.replace("\n", " ").strip().replace("\\", "\\\\").replace('"', '\\"')
    return (f'---\nname: {expert.id}\ndescription: "{desc}"\ntools: {tools}\n---\n\n'
            + _body(expert, skills_root))


def render_generic(expert: Expert, *, root: Path | None = None, skills_root: Path | None = None) -> str:
    tools = "\n".join(f"- `{t}`" for t in expert_tools(expert, root))
    return (f"# {expert.titulo} (`{expert.id}`)\n\n**Cuándo usarlo:** {expert.cuando}\n\n"
            f"## Herramientas permitidas\n{tools}\n\n" + _body(expert, skills_root))


def install(client: str = "claude", scope: str = "project", dest: Path | None = None,
            only: list[str] | None = None, root: Path | None = None, skills_root: Path | None = None) -> list[Path]:
    """Escribe los agentes. claude -> .claude/agents (proyecto) o ~/.claude/agents (usuario);
    generic -> ~/.atlasgeo/biblioteca/expertos/. Devuelve las rutas escritas."""
    if dest is None:
        if client == "claude":
            dest = (repo_root() if scope == "project" else Path.home()) / ".claude" / "agents"
        else:
            dest = experts_dir()
    dest.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for e in (*EXPERTS, COORDINATOR):
        if only and e.id not in only:
            continue
        text = (render_claude_agent(e, root=root, skills_root=skills_root) if client == "claude"
                else render_generic(e, root=root, skills_root=skills_root))
        p = dest / f"{e.id}.md"
        p.write_text(text, encoding="utf-8")
        out.append(p)
    return out


# ----------------------------------------------------------------- estado y uso


def status(activity: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Plantel con estado: libre/ocupado segun las llamadas en ejecucion del gateway y MCP caidos."""
    if activity is None:
        try:
            from atlasgeo_ai.tools.gateway_activity import gateway_activity

            activity = gateway_activity()
        except Exception:  # noqa: BLE001 - el estado nunca debe romper una vista
            activity = {}
    running: dict[str, int] = {}
    for r in activity.get("running") or []:
        running[str(r.get("server"))] = running.get(str(r.get("server")), 0) + 1
    backends = activity.get("backends") or {}
    rows = []
    for e in EXPERTS:
        busy_on = [m for m in e.mcps if running.get(m)]
        down = [m for m in e.mcps if (backends.get(m) or {}).get("status") == "down"]
        rows.append({
            "id": e.id, "titulo": e.titulo, "mcps": list(e.mcps), "skills": list(e.skills),
            "exclusivos": list(e.exclusivos),
            "estado": "ocupado" if busy_on else ("degradado" if down else "libre"),
            "ocupado_en": busy_on, "mcps_caidos": down,
        })
    return rows


def usage(rows: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Uso acumulado por experto (llamadas/fallos/latencia) a partir de los contadores por herramienta."""
    if rows is None:
        from atlasgeo_ai.core.activity_store import read_tool_usage

        rows = read_tool_usage(limit=1000)
    by_server = {m: e.id for e in EXPERTS for m in e.mcps}
    base = set(BASE_TOOLS)
    acc: dict[str, dict[str, float]] = {}
    for r in rows:
        eid = by_server.get(str(r.get("server")))
        if eid is None and (r.get("tool") in base or str(r.get("server")) == "__local__"):
            eid = "(herramientas comunes)"
        if eid is None:
            continue
        a = acc.setdefault(eid, {"calls": 0, "fail": 0, "total_ms": 0.0})
        a["calls"] += int(r.get("calls") or 0)
        a["fail"] += int(r.get("fail") or 0)
        a["total_ms"] += float(r.get("total_ms") or 0.0)
    out = [{"experto": k, "calls": int(v["calls"]), "fail": int(v["fail"]),
            "avg_ms": round(v["total_ms"] / v["calls"], 1) if v["calls"] else 0.0} for k, v in acc.items()]
    return sorted(out, key=lambda r: -r["calls"])


def roster() -> list[dict[str, Any]]:
    """Plantel para la herramienta `atlasgeo_experts` y la WebUI: perfiles + estado."""
    st = {r["id"]: r for r in status()}
    return [{**st[e.id], "cuando": e.cuando, "areas": list(e.areas)} for e in EXPERTS]
