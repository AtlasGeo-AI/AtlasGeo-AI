"""Construccion del parser argparse de la vista CLI de AtlasGeo AI. Centraliza todos los subcomandos, sus
opciones y ayuda. Sin logica de dominio."""

from __future__ import annotations

import argparse

from atlasgeo_ai import __version__
from atlasgeo_ai.tools.clients import CLIENT_NAMES
from atlasgeo_ai.tools.process_control import KILLABLE
from atlasgeo_ai.core.config_store import PG_DEFAULT_HOST, PG_DEFAULT_PORT
from atlasgeo_ai.views.webui import WEBUI_DEFAULT_PORT

_CLIENTS = list(CLIENT_NAMES)


def _port(value: str) -> int:
    """Puerto TCP 1-65535 (argparse reporta el error con exit 2 y mensaje claro)."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"puerto no válido: {value!r}") from None
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError(f"puerto fuera de rango (1-65535): {number}")
    return number


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"se esperaba un entero positivo: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"debe ser >= 1: {number}")
    return number


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="atlasgeo", description="AtlasGeo AI determinista (sin LLM)")
    p.add_argument("-V", "--version", action="version", version=f"atlasgeo-ai {__version__}")
    sub = p.add_subparsers(dest="command", required=False)

    sub.add_parser("detect", help="Detecta clientes LLM instalados y sus configs")

    inst = sub.add_parser(
        "install",
        help="Instala un componente suelto (deps|extras|spatialite|postgis|arcgis|rustgis|all) para completar lo que omitiste en init",
    )
    inst.add_argument("-y", "--yes", action="store_true", help="Aceptar todo sin preguntar")
    inst_sub = inst.add_subparsers(dest="action", required=False)
    for _name, _help in (
        ("deps", "Instala las dependencias del repo (uv sync / pip install -e .)"),
        ("spatialite", "Instala/activa mod_spatialite (SpatiaLite) para SQLite"),
        ("postgis", "Activa PostGIS en un PostgreSQL local (pide credenciales)"),
        ("arcgis", "Detecta ArcGIS Pro y configura ARCPY_PYTHON_PATH en .env"),
        ("rustgis", "Detecta rustgis-cli (RustGIS) y registra su MCP en ~/.atlasgeo/.env"),
        ("all", "Todo lo anterior (equivalente al install clásico)"),
    ):
        _sp = inst_sub.add_parser(_name, help=_help)
        # default=SUPPRESS: si no se pasa -y aquí, no pisa el -y del padre.
        _sp.add_argument("-y", "--yes", action="store_true", default=argparse.SUPPRESS,
                         help="Aceptar todo sin preguntar")

    _ex = inst_sub.add_parser(
        "extras",
        help="Instala dependencias opcionales (lidar, lidar-pdal, geo, remote_sensing); sin argumentos las lista",
    )
    _ex.add_argument("nombres", nargs="*", help="Extras a instalar, separados por espacio o coma (p. ej. lidar geo)")
    _ex.add_argument("--all", action="store_true", help="Todos los extras excepto lidar-pdal (necesita libpdal nativo)")
    _ex.add_argument("--list", action="store_true", help="Lista los extras y qué falta en este entorno")
    _ex.add_argument("--dry-run", action="store_true", help="Solo muestra el comando, no instala")

    init = sub.add_parser(
        "init",
        help="Asistente de instalación: revisa tu equipo, eliges componentes y datos opcionales (Enter omite)",
    )
    init.add_argument("--default", action="store_true", dest="default_flag",
                      help="Sin preguntas: perfil, cerebros, clientes LLM detectados y "
                           "spatialite; lo demás queda pendiente con su comando")

    setup = sub.add_parser("setup", help="Gestiona clientes LLM: list | --auto escribe | --remove quita | muestra JSON")
    setup_sub = setup.add_subparsers(dest="action", required=False)
    setup_sub.add_parser("list", help="Lista clientes LLM y su config")
    setup.add_argument("--client", choices=_CLIENTS,
                       help="Solo este cliente (default: todos)")
    setup.add_argument("--runner", choices=["venv", "uv"], default="venv",
                       help="Cómo lanzar el gateway: venv = python del venv (default) | uv = uv run main.py")
    setup.add_argument("--target", help="Ruta concreta del archivo de config (solo con --auto/--remove)")
    setup.add_argument("--auto", action="store_true",
                       help="ESCRIBIR el MCP en la config del cliente detectado (no solo mostrarlo)")
    setup.add_argument("--remove", nargs="?", const=True, choices=_CLIENTS,
                       help="QUITAR el MCP atlasgeo-gateway de la config del cliente (o de todos con --all)")
    setup.add_argument("--all", action="store_true",
                       help="Con --remove: quita atlasgeo-gateway de TODOS los clientes LLM a la vez")
    setup.add_argument("--manual", nargs="?", const=True, choices=_CLIENTS,
                       help="Solo mostrar el JSON exacto por cliente (default). Opcional: cliente concreto")

    mc = sub.add_parser("mcp", help="Gestiona MCPs: list/connect/disconnect/connections")
    mc_sub = mc.add_subparsers(dest="action", required=True)
    mc_sub.add_parser("list", help="Muestra MCPs nativos y del usuario")
    mc_cn = mc_sub.add_parser(
        "connect", help="Conecta el MCP oficial de Supabase a un cliente LLM (pega su JSON de conexion)")
    mc_cn.add_argument("client", help="Cliente LLM: claude | cursor | opencode | gemini | ... (ver `atlasgeo setup list`)")
    mc_src = mc_cn.add_mutually_exclusive_group(required=True)
    mc_src.add_argument("--json", dest="json_text", default=None, help="El JSON de conexion (entre comillas)")
    mc_src.add_argument("--file", default=None, help="Archivo .json con la conexion (o - para leer de la entrada)")
    mc_cn.add_argument("--name", default=None, help="Nombre del servidor (default: el del JSON, p. ej. supabase)")
    mc_dc = mc_sub.add_parser("disconnect", help="Quita una conexion MCP de Supabase (de los clientes y de AtlasGeo)")
    mc_dc.add_argument("name")
    mc_dc.add_argument("--client", default=None, help="Solo de este cliente (default: de todos)")
    mc_sub.add_parser("connections", help="Lista las conexiones MCP guardadas en AtlasGeo (sin secretos)")

    sk = sub.add_parser("skill", help="Skills: list/remove/validate/sync-brain (agregar una: atlasgeo ingest --destino skill)")
    sk_sub = sk.add_subparsers(dest="action", required=True)
    sk_sub.add_parser("list", help="Muestra skills de fábrica y personalizadas")
    sk_val = sk_sub.add_parser("validate", help="Valida las skills de fabrica (fuentes, fechas, cifras citadas)")
    sk_val.add_argument("path", nargs="?", default=None, help="Carpeta de skills (default: builtin_skills)")
    sk_sub.add_parser("sync-brain", help="Sube las skills validas al cerebro BASE (solo desde un checkout del código)")
    sk_rm = sk_sub.add_parser("remove", help="Quita una skill personalizada del perfil y del cerebro")
    sk_rm.add_argument("name")

    ex = sub.add_parser("experts", help="Agentes expertos por software/area: list | install | show")
    ex_sub = ex.add_subparsers(dest="action", required=True)
    ex_sub.add_parser("list", help="Plantel de expertos con estado y MCPs/skills")
    ex_show = ex_sub.add_parser("show", help="Muestra el agente generado de un experto")
    ex_show.add_argument("id", help="p. ej. atlasgeo-lidar")
    ex_inst = ex_sub.add_parser("install", help="Genera los agentes para el cliente LLM")
    ex_inst.add_argument("--client", choices=["claude", "generic"], default="claude")
    ex_inst.add_argument("--scope", choices=["project", "user"], default="project",
                         help="claude: .claude/agents del repo (project) o ~/.claude/agents (user)")
    ex_inst.add_argument("--only", default=None, help="ids separados por coma")

    ge = sub.add_parser("gee", help="Google Earth Engine: status | login | project | verify | logout | install-js | tools | "
                                    "scripts | move | delete | assets | aoi")
    ge_sub = ge.add_subparsers(dest="action", required=True)
    ge_sub.add_parser("status", help="Estado de la conexion y siguiente paso")
    ge_login = ge_sub.add_parser("login", help="Abre la pagina de Google para iniciar sesion (primera vez)")
    ge_login.add_argument("--force", action="store_true", help="Volver a iniciar sesion / cambiar de cuenta")
    ge_proj = ge_sub.add_parser("project", help="Guarda el ID del proyecto de Google Cloud")
    ge_proj.add_argument("project")
    ge_ver = ge_sub.add_parser("verify", help="Comprueba la conexion con los servidores de Earth Engine")
    ge_ver.add_argument("--project", default="", help="ID de proyecto (por defecto el guardado)")
    ge_sub.add_parser("logout", help="Borra la sesion local de Earth Engine")
    ge_sub.add_parser("install-js", help="Instala el cliente JS (@google/earthengine) para lang='js' (requiere Node)")
    ge_sub.add_parser("tools", help="Sube o actualiza las tools de AtlasGeo-AI en tu repositorio de tools del Code Editor "
                                    "y muestra como importarlas")
    ge_scr = ge_sub.add_parser("scripts", help="Tus repositorios del Code Editor; con una ruta, sus scripts o el codigo")
    ge_scr.add_argument("ruta", nargs="?", default="", help="<repo>, <repo>/<carpeta> o <repo>/<carpeta>/<script>")
    ge_mv = ge_sub.add_parser("move", help="Mueve o renombra un script (tambien a otra carpeta o repositorio)")
    ge_mv.add_argument("origen", help="<repo>/<carpeta>/<script>")
    ge_mv.add_argument("destino", help="<repo>/<carpeta>/<script> (la carpeta se crea si no existe)")
    ge_mv.add_argument("--overwrite", action="store_true", help="Reemplaza el destino si ya existe")
    ge_del = ge_sub.add_parser("delete", help="Borra un script del Code Editor (queda en el historial git)")
    ge_del.add_argument("ruta", help="<repo>/<carpeta>/<script>")
    ge_del.add_argument("--yes", action="store_true", help="No pedir confirmacion")
    ge_sync = ge_sub.add_parser("sync", help="Rastrea tus repositorios del Code Editor (y los que sigues) y actualiza "
                                             "el cerebro con los scripts y tools nuevos o cambiados")
    ge_sync.add_argument("--force", action="store_true", help="Ignora el intervalo minimo entre revisiones")
    ge_fol = ge_sub.add_parser("follow", help="Sigue un repositorio que un colega te compartio (solo lectura); sin "
                                              "argumento, lista los que sigues")
    ge_fol.add_argument("repo", nargs="?", default="", help="users/<u>/<repo> o el enlace accept_repo del Code Editor")
    ge_fol.add_argument("--write", action="store_true", help="Te lo compartieron con escritura (AtlasGeo puede guardar ahi)")
    ge_unf = ge_sub.add_parser("unfollow", help="Deja de seguir un repositorio y quita sus referencias del cerebro")
    ge_unf.add_argument("repo", help="users/<u>/<repo>")
    ge_as = ge_sub.add_parser("assets", help="Tus assets de Earth Engine: list | upload | delete")
    ge_as_sub = ge_as.add_subparsers(dest="assets_action", required=True)
    ge_as_ls = ge_as_sub.add_parser("list", help="Lista tus assets (2 niveles de carpetas desde tus raices)")
    ge_as_ls.add_argument("--parent", default="", help="Solo el contenido de esta carpeta (id del asset)")
    ge_as_up = ge_as_sub.add_parser("upload", help="Sube un vector (.geojson/.shp/.gpkg/.kml/.csv) o un GeoTIFF como asset")
    ge_as_up.add_argument("archivo", help="Archivo a subir (un .shp necesita sus .dbf/.shx/.prj al lado)")
    ge_as_up.add_argument("--nombre", default="", help="Nombre del asset (por defecto el del archivo); nunca sobrescribe")
    ge_as_up.add_argument("--bucket", default="", help="GeoTIFF: bucket de Cloud Storage para la ingestion")
    ge_as_del = ge_as_sub.add_parser("delete", help="Borra un asset (imagen, tabla o coleccion; no carpetas)")
    ge_as_del.add_argument("id", help="Id del asset (projects/<p>/assets/... o solo el nombre)")
    ge_as_del.add_argument("--yes", action="store_true", help="No pedir confirmacion")
    ge_aoi = ge_sub.add_parser("aoi", help="Area activa de un workspace (la region que usa el LLM): show | set | clear")
    ge_aoi_sub = ge_aoi.add_subparsers(dest="aoi_action", required=True)
    for action, text in (("show", "Muestra el area activa"), ("set", "Usa un archivo de poligonos del workspace como area"),
                         ("clear", "Quita el area activa")):
        p_aoi = ge_aoi_sub.add_parser(action, help=text)
        if action == "set":
            p_aoi.add_argument("archivo", help=".shp, .geojson, .gpkg, .kml, .kmz o .zip dentro del workspace")
            p_aoi.add_argument("--filtro", default="", help="Texto de un atributo para quedarse con esos poligonos "
                                                            "(p. ej. Chontabamba)")
        p_aoi.add_argument("--workspace", required=True, help="Workspace registrado")

    cb = sub.add_parser("colab", help="Google Colab: Python en tu maquina gratuita de Colab (misma sesion que la WebUI y el LLM)")
    cb_sub = cb.add_subparsers(dest="action", required=True)
    cb_sub.add_parser("status", help="Sesion de Google, proyecto, maquina encendida y siguiente paso")
    cb_login = cb_sub.add_parser("login", help="Abre la pagina de Google para iniciar sesion en Colab")
    cb_login.add_argument("--force", action="store_true", help="Volver a iniciar sesion / cambiar de cuenta")
    cb_sub.add_parser("logout", help="Revoca y borra la sesion de Colab")
    cb_sub.add_parser("enable-api", help="Habilita las APIs de Colab y Drive en el proyecto de cuota")
    cb_cfg = cb_sub.add_parser("config", help="Muestra o cambia los ajustes de Colab")
    cb_cfg.add_argument("--project", default=None, help="Proyecto de Google Cloud de cuota (vacio = el de Earth Engine)")
    cb_cfg.add_argument("--idle-minutes", type=int, default=None, help="Minutos sin uso antes de apagar la maquina")
    cb_cfg.add_argument("--llm-accelerators", choices=["si", "no"], default=None, help="Permitir que el LLM use GPU/TPU")
    cb_cfg.add_argument("--drive-autosave", choices=["si", "no"], default=None,
                        help="Guardar la carpeta de trabajo en Drive antes de apagar la maquina")
    cb_cfg.add_argument("--geo-checks", choices=["si", "no"], default=None,
                        help="Avisos geoespaciales al terminar cada celda (CRS distintos, grados, geometrias invalidas)")
    cb_sub.add_parser("machines", help="Maquinas que tu cuenta puede usar (CPU, T4...) y tu suscripcion")
    cb_con = cb_sub.add_parser("connect", help="Enciende (o reutiliza) la maquina de Colab")
    cb_con.add_argument("--accelerator", default="CPU", help="CPU (por defecto), T4, V5E1... (ver `colab machines`)")
    cb_sub.add_parser("stop", help="Apaga y borra la maquina (deja de gastar cuota)")
    cb_sub.add_parser("interrupt", help="Interrumpe la ejecucion en curso")
    cb_sub.add_parser("restart", help="Reinicia el kernel (se pierden las variables)")
    cb_run = cb_sub.add_parser("run", help="Ejecuta un archivo .py (o las celdas de un .ipynb) en la maquina")
    cb_run.add_argument("archivo", help="Ruta del .py o .ipynb")
    cb_run.add_argument("--timeout", type=int, default=0, help="Segundos maximos sin mensajes del kernel (0 = sin limite)")
    cb_his = cb_sub.add_parser("history", help="Ultimas ejecuciones (tuyas, del LLM y de workflows)")
    cb_his.add_argument("--limit", type=int, default=20, help="Cuantas mostrar")
    cb_fil = cb_sub.add_parser("files", help="Lista la carpeta de trabajo de la maquina (/content/atlasgeo)")
    cb_fil.add_argument("ruta", nargs="?", default="", help="Subcarpeta relativa")
    cb_up = cb_sub.add_parser("upload", help="Sube un archivo a la carpeta de trabajo de la maquina")
    cb_up.add_argument("archivo", help="Archivo local")
    cb_up.add_argument("--remote", default="", help="Ruta relativa de destino (por defecto, su nombre)")
    cb_dw = cb_sub.add_parser("download", help="Baja un archivo de la maquina a <workspace>/outputs/colab/ (sin sobrescribir)")
    cb_dw.add_argument("remoto", help="Ruta relativa en la maquina")
    cb_dw.add_argument("--workspace", required=True, help="Workspace de destino")
    cb_dr = cb_sub.add_parser("drive", help="Carpeta de Drive de AtlasGeo: lo guardado sobrevive al apagado de la maquina")
    cb_dr_sub = cb_dr.add_subparsers(dest="drive_action", required=True)
    cb_dr_sub.add_parser("list", help="Archivos guardados en Mi unidad/AtlasGeo-AI/colab")
    cb_dr_save = cb_dr_sub.add_parser("save", help="Guarda en Drive archivos o carpetas de la maquina")
    cb_dr_save.add_argument("rutas", nargs="*", help="Rutas relativas a /content/atlasgeo (sin rutas: toda la carpeta)")
    cb_dr_load = cb_dr_sub.add_parser("load", help="Trae archivos de Drive a la maquina encendida")
    cb_dr_load.add_argument("rutas", nargs="+", help="Rutas de `colab drive list` (una carpeta trae todo)")
    cb_dr_get = cb_dr_sub.add_parser("download", help="Baja un archivo de Drive a <workspace>/outputs/colab/")
    cb_dr_get.add_argument("ruta", help="Ruta de `colab drive list`")
    cb_dr_get.add_argument("--workspace", required=True, help="Workspace de destino")
    cb_dr_hide = cb_dr_sub.add_parser("hide", help="Oculta una carpeta de Drive en AtlasGeo (en Drive no cambia nada)")
    cb_dr_hide.add_argument("carpeta", help="Ruta de la carpeta (ver `colab drive list`)")
    cb_dr_show = cb_dr_sub.add_parser("show", help="Vuelve a mostrar una carpeta de Drive oculta")
    cb_dr_show.add_argument("carpeta", help="Ruta de la carpeta oculta")
    cb_nb = cb_sub.add_parser("notebook", help="Guarda ejecuciones como cuaderno .ipynb en tu Drive (y da el enlace de Colab)")
    cb_nb.add_argument("nombre", help="Nombre del cuaderno")
    cb_nb.add_argument("--ids", nargs="*", default=None, help="Ejecuciones a incluir (ver `colab history`)")
    cb_nb.add_argument("--ultimas", type=int, default=10, help="Sin --ids: las ultimas N ejecuciones terminadas")
    cb_ly = cb_sub.add_parser("layer", help="Capas: enviar a la maquina, listar las del kernel y bajarlas al workspace o al SIG")
    cb_ly_sub = cb_ly.add_subparsers(dest="layer_action", required=True)
    cb_ly_send = cb_ly_sub.add_parser("send", help="Abre una capa o tabla en el kernel como variable (celda con su linaje)")
    cb_ly_send.add_argument("origen", choices=["spatial_db", "postgis", "file"], help="Base local, PostGIS/Supabase o archivo")
    cb_ly_send.add_argument("--name", default="", help="Base registrada (spatial_db o postgis)")
    cb_ly_send.add_argument("--table", default="", help="Tabla o capa de la base")
    cb_ly_send.add_argument("--schema", default="public", help="Esquema (postgis)")
    cb_ly_send.add_argument("--path", default="", help="Capa, CSV, Excel o Parquet de un workspace o de la biblioteca (file)")
    cb_ly_send.add_argument("--where", default="", help="Filtro del subconjunto (solo viaja lo que cumple)")
    cb_ly_send.add_argument("--workspace", default="", help="Reproyecta al UTM de este workspace")
    cb_ly_send.add_argument("--variable", default="", help="Nombre de la variable en el kernel")
    cb_ly_send.add_argument("--sheet", default="", help="Hoja del Excel (nombre o numero; por defecto la primera)")
    cb_ly_send.add_argument("--x", default="", help="Columna X/longitud de una tabla con coordenadas")
    cb_ly_send.add_argument("--y", default="", help="Columna Y/latitud de una tabla con coordenadas")
    cb_ly_send.add_argument("--crs", default="", help="CRS de las columnas X/Y (p. ej. EPSG:4326)")
    cb_ly_tab = cb_ly_sub.add_parser("tables", help="Tablas de una base registrada (con o sin geometria)")
    cb_ly_tab.add_argument("origen", choices=["spatial_db", "postgis"], help="Base local o PostGIS/Supabase")
    cb_ly_tab.add_argument("--name", required=True, help="Base registrada")
    cb_ly_tab.add_argument("--schema", default="", help="Solo este esquema (postgis; por defecto todos los del usuario)")
    cb_ly_sub.add_parser("list", help="Capas del kernel y archivos espaciales de la carpeta de trabajo")
    cb_ly_get = cb_ly_sub.add_parser("get", help="Baja una capa del kernel o un archivo espacial a <workspace>/outputs/colab/")
    cb_ly_get.add_argument("--workspace", required=True, help="Workspace de destino")
    cb_ly_get.add_argument("--variable", default="", help="Capa del kernel (se guarda como GeoPackage)")
    cb_ly_get.add_argument("--path", default="", help="Archivo de la carpeta de trabajo")
    cb_ly_get.add_argument("--open", choices=["qgis", "arcgispro"], default=None, help="Ademas, abrirla en el SIG")
    cb_rep = cb_sub.add_parser("report", help="Informe HTML (resultados y linaje) en <workspace>/outputs/colab/informes/")
    cb_rep.add_argument("titulo", help="Titulo del informe")
    cb_rep.add_argument("--workspace", required=True, help="Workspace de destino")
    cb_rep.add_argument("--ids", nargs="*", default=None, help="Ejecuciones a incluir (ver `colab history`)")
    cb_rep.add_argument("--ultimas", type=int, default=10, help="Sin --ids: las ultimas N ejecuciones terminadas")
    cb_rep.add_argument("--no-code", action="store_true", help="Sin el codigo: solo resultados")
    cb_sc = cb_sub.add_parser("script", help="Tools reutilizables de Colab (hechas desde el cuaderno, con PARAMS) en ~/.atlasgeo/tools/colab")
    cb_sc_sub = cb_sc.add_subparsers(dest="script_action", required=True)
    cb_sc_sub.add_parser("list", help="Tools de Colab guardadas y sus parametros")
    cb_sc_save = cb_sc_sub.add_parser("save", help="Guarda ejecuciones que funcionaron como tool (requiere PARAMS = {...})")
    cb_sc_save.add_argument("script_id", help="Nombre de la tool")
    cb_sc_save.add_argument("--description", required=True, help="Que hace (una frase)")
    cb_sc_save.add_argument("--ids", nargs="*", default=None, help="Ejecuciones a incluir (ver `colab history`)")
    cb_sc_save.add_argument("--ultimas", type=int, default=10, help="Sin --ids: las ultimas N ejecuciones terminadas")
    cb_sc_run = cb_sc_sub.add_parser("run", help="Ejecuta una tool guardada con otros valores")
    cb_sc_run.add_argument("script_id", help="Nombre de la tool")
    cb_sc_run.add_argument("--param", action="append", default=[], help="clave=valor (repetible; el valor se lee como JSON si puede)")
    cb_sc_rm = cb_sc_sub.add_parser("remove", help="Quita una tool (codigo archivado, ficha y referencia del cerebro borradas)")
    cb_sc_rm.add_argument("script_id", help="Nombre de la tool")

    sp = sub.add_parser("spatialite", help="Gestiona bases en archivo (SpatiaLite/GeoPackage/Geodatabase): add/list/remove/tables")
    sp_sub = sp.add_subparsers(dest="action", required=True)
    sp_add = sp_sub.add_parser("add", help="Registra una base en archivo (.sqlite/.sqlite3/.db/.spatialite/.gpkg) o una carpeta .gdb")
    sp_add.add_argument("path", help="Ruta al archivo, o a la carpeta .gdb de una Geodatabase")
    sp_add.add_argument("--alias", required=True, help="Nombre corto (lo verá el LLM)")
    sp_sub.add_parser("list", help="Lista los archivos SpatiaLite registrados")
    sp_rm = sp_sub.add_parser("remove", help="Des-registra un archivo SpatiaLite")
    sp_rm.add_argument("alias")
    sp_tb = sp_sub.add_parser("tables", help="Lista las tablas de una base espacial registrada")
    sp_tb.add_argument("alias")
    sp_cr = sp_sub.add_parser("create", help="Crea una base nueva (GeoPackage, SpatiaLite o Geodatabase) en un workspace")
    sp_cr.add_argument("nombre", help="Nombre de la base (archivo en outputs/ del workspace)")
    sp_cr.add_argument("--formato", choices=["gpkg", "spatialite", "gdb"], default="gpkg", help="Tipo de base (default gpkg)")
    sp_cr.add_argument("--workspace", required=True, help="Workspace donde se crea")
    sp_sv = sp_sub.add_parser("save", help="Guarda capas vectoriales como tablas de una base del workspace")
    sp_sv.add_argument("base", help="Base de destino: nombre registrado o ruta (.gpkg, .sqlite o .gdb)")
    sp_sv.add_argument("--capa", action="append", required=True,
                       help="Capa a guardar: ruta o ruta=nombre_tabla (repetible)")
    sp_sv.add_argument("--workspace", required=True, help="Workspace al que pertenece la base")
    sp_sv.add_argument("--reemplazar", action="store_true", help="Reemplaza las tablas que ya existen")
    sp_ex = sp_sub.add_parser("extract", help="Extrae un subconjunto filtrado de una tabla a un GeoPackage del workspace")
    sp_ex.add_argument("alias", help="Base registrada")
    sp_ex.add_argument("--tabla", required=True, help="Tabla o capa con geometria")
    sp_ex.add_argument("--where", default="", help="Filtro por atributo, p. ej. \"NOMBDIST = 'OXAPAMPA'\"")
    sp_ex.add_argument("--intersects", default="", help="Ruta de una capa (AOI): solo las entidades que la intersectan")
    sp_ex.add_argument("--workspace", required=True, help="Workspace donde se guarda el GeoPackage (en outputs/)")
    sp_ex.add_argument("--nombre", default="", help="Nombre del GeoPackage (por defecto el de la tabla)")
    sp_ex.add_argument("--reemplazar", action="store_true", help="Reemplaza el GeoPackage si ya existe")

    pg = sub.add_parser("postgis", help="Gestiona conexiones PostGIS: add/list/remove/enable/extensions/schemas/tables")
    pg_sub = pg.add_subparsers(dest="action", required=True)
    pg_add = pg_sub.add_parser("add", help="Almacena credenciales de una conexión PostGIS")
    pg_add.add_argument("--alias", required=True, help="Nombre corto (lo verá el LLM)")
    pg_add.add_argument("--host", default=PG_DEFAULT_HOST, help="Host del servidor PostgreSQL")
    pg_add.add_argument("--port", type=_port, default=PG_DEFAULT_PORT, help=f"Puerto (default {PG_DEFAULT_PORT})")
    pg_add.add_argument("--user", default="postgres", help="Usuario (default postgres)")
    pg_add.add_argument("--password", default="", help="Contraseña")
    pg_add.add_argument("--dbname", default="postgis_db", help="Base de datos a la que conectar")
    pg_sub.add_parser("list", help="Muestra las conexiones PostGIS (oculta contraseñas)")
    pg_rm = pg_sub.add_parser("remove", help="Elimina el registro de una conexión PostGIS")
    pg_rm.add_argument("alias")
    pg_sc = pg_sub.add_parser("schemas", help="Lista los esquemas con tablas espaciales de una conexión")
    pg_sc.add_argument("alias", help="Nombre de la conexión PostGIS registrada")
    pg_tb = pg_sub.add_parser("tables", help="Lista las tablas con geometría de un esquema")
    pg_tb.add_argument("alias", help="Nombre de la conexión PostGIS registrada")
    pg_tb.add_argument("--esquema", default="public", help="Esquema a listar (default public)")
    pg_xt = pg_sub.add_parser("extract", help="Extrae un subconjunto filtrado de una tabla a un GeoPackage del workspace")
    pg_xt.add_argument("alias", help="Nombre de la conexión PostGIS registrada")
    pg_xt.add_argument("--esquema", default="public", help="Esquema de la tabla (default public)")
    pg_xt.add_argument("--tabla", required=True, help="Tabla o capa con geometria")
    pg_xt.add_argument("--where", default="", help="Filtro por atributo, p. ej. \"NOMBDIST = 'OXAPAMPA'\"")
    pg_xt.add_argument("--intersects", default="", help="Ruta de una capa (AOI): solo las entidades que la intersectan")
    pg_xt.add_argument("--workspace", required=True, help="Workspace donde se guarda el GeoPackage (en outputs/)")
    pg_xt.add_argument("--nombre", default="", help="Nombre del GeoPackage (por defecto el de la tabla)")
    pg_xt.add_argument("--reemplazar", action="store_true", help="Reemplaza el GeoPackage si ya existe")
    pg_en = pg_sub.add_parser(
        "enable", help="Instala la extensión PostGIS en el servidor de una conexión (requisito para migrar a Supabase)")
    pg_en.add_argument("alias", help="Nombre de la conexión PostGIS registrada")
    pg_en.add_argument("--check", action="store_true", help="Solo comprueba si PostGIS está instalado; no instala nada")
    pg_ex = pg_sub.add_parser(
        "extensions",
        help="Extensiones espaciales (raster, topología, 3D, rutas, H3): lista y marca las que quieras instalar")
    pg_ex.add_argument("alias", help="Nombre de la conexión PostGIS registrada")
    pg_ex.add_argument("--install", action="append", default=[], metavar="EXT",
                       help="Instala esa extensión sin preguntar (repetible). Lista cerrada: postgis_raster, "
                            "postgis_topology, postgis_sfcgal, pgrouting, h3, h3_postgis")
    pg_ex.add_argument("--check", action="store_true", help="Solo muestra el estado; no instala ni pregunta")

    sbp = sub.add_parser("supabase", help="MCP de Supabase a traves de AtlasGeo: status | connect | test | disconnect")
    sb_sub = sbp.add_subparsers(dest="action", required=True)
    sb_sub.add_parser("status", help="Estado de la conexion (sin mostrar el token)")
    sb_c = sb_sub.add_parser("connect", help="Guarda token + proyecto y recarga el gateway")
    sb_c.add_argument("--project-ref", required=True, help="ID del proyecto de Supabase (20 caracteres)")
    sb_c.add_argument("--token-env", default=None, help="Nombre de una variable de entorno con el token (recomendado)")
    sb_c.add_argument("--token", default=None, help="El token (queda en el historial del shell; mejor --token-env o el prompt)")
    sb_c.add_argument("--allow-write", action="store_true",
                      help="Permite escritura (apply_migration, edge functions...); por defecto solo lectura")
    sb_c.add_argument("--features", default="", help="Grupos de tools separados por coma (default database,docs,debugging,development)")
    sb_sub.add_parser("test", help="Comprueba el token y lista cuantas herramientas quedan disponibles")
    sb_sub.add_parser("disconnect", help="Borra token y proyecto de AtlasGeo y recarga el gateway")

    pf = sub.add_parser(
        "preflight",
        help="Antes de un analisis espacial: valida las geometrias del subconjunto e informa los indices (solo lectura)")
    pf.add_argument("base", help="BD espacial o conexion PostGIS registrada (spatialite list / postgis list)")
    pf.add_argument("tabla", help="Tabla o capa que vas a usar")
    pf.add_argument("--esquema", default="public", help="Esquema de la tabla si es PostGIS (default public)")
    pf.add_argument("--geom", default="geom", help="Columna de geometria (default geom)")
    pf.add_argument("--donde", default="", help="Condicion SQL del subconjunto a validar (lo que va despues de WHERE)")
    pf.add_argument("--tabla-completa", action="store_true",
                    help="Valida la tabla entera (obligatorio en tablas grandes si no das --donde; usalo solo si vas a usarla toda)")

    mg = sub.add_parser(
        "migrate",
        help="Migra una BD espacial o conexion PostGIS a una conexion PostGIS (p. ej. Supabase) o a un GeoPackage (.gpkg)")
    mg.add_argument("origen", help="Nombre de la BD espacial o conexion PostGIS de origen (spatialite list / postgis list)")
    mg.add_argument("destino", help="Conexion PostGIS de destino (p. ej. tu proyecto Supabase) o ruta de un GeoPackage .gpkg "
                                     "(en cualquier carpeta; se crea si no existe)")
    mg.add_argument("--tablas", default="", help="Tablas separadas por coma (por defecto todas)")
    mg.add_argument("--esquema", default="", help="Esquema destino (por defecto atlasgeo_<origen>)")
    mg.add_argument("--origen-esquema", default="public", help="Esquema de origen si es PostGIS (default public)")
    mg.add_argument("--if-exists", choices=["fail", "append", "replace"], default="fail",
                    help="Si la tabla ya existe en destino (default fail)")
    mg.add_argument("--ejecutar", action="store_true", help="Ejecuta la migracion (sin esto solo muestra el plan)")
    mg.add_argument("--confirmar-reemplazo", action="store_true", help="Necesario con --if-exists replace (borra la tabla destino)")
    mg.add_argument("--sin-rls", action="store_true", help="No activar Row Level Security en las tablas nuevas")
    mg.add_argument("--donde", action="append", default=[], metavar="TABLA=CONDICION",
                    help="Migra solo las filas que cumplan la condicion SQL (repetible), p. ej. --donde \"predios=area > 500\"")
    mg.add_argument("--columnas", action="append", default=[], metavar="TABLA=col1,col2",
                    help="Migra solo esas columnas de la tabla (repetible)")
    mg.add_argument("--limite-filas", type=int, default=None, help="Solo prueba: copia como maximo N filas por tabla")
    mg.add_argument("--instalar-postgis", action="store_true",
                    help="Instala la extension PostGIS en el destino si falta (requisito de la migracion)")

    ws = sub.add_parser("add-workspace", help="Alias de 'workspace add' (o 'workspace create' con --create)")
    ws.add_argument("name", help="Nombre del workspace (lo verá el LLM)")
    ws.add_argument("path", help="Ruta de la carpeta de trabajo (absoluta o relativa al repo)")
    ws.add_argument("--create", action="store_true", help="Crea la carpeta si no existe (+ .atlasgeo/)")
    ws.add_argument("--utm", default="", help="Zona UTM de trabajo OBLIGATORIA (18S, 17N o EPSG:32718); "
                    "opcional si la carpeta ya trae .atlasgeo/workspace.json")

    sub.add_parser("list-workspaces", help="Alias de 'workspace list'")

    rws = sub.add_parser("rescan-workspace", help="Alias de 'workspace rescan'")
    rws.add_argument("name")

    rmws = sub.add_parser("rm-workspace", help="Alias de 'workspace remove' (sin --delete: solo des-registra)")
    rmws.add_argument("name")

    arc = sub.add_parser("arcgis", help="ArcGIS Pro: instala el puente en vivo (add-in) y muestra su estado")
    arc_sub = arc.add_subparsers(dest="action", required=True)
    arc_sub.add_parser("install-addin", help="Instala el add-in 'AtlasGeo AI Bridge' (elige la variante segun tu Pro)")
    arc_sub.add_parser("uninstall-addin", help="Quita el add-in")
    arc_sub.add_parser("status", help="Version de Pro, add-in instalado y si el puente esta activo ahora")

    envi_p = sub.add_parser("envi", help="ENVI: instala la extension 'AtlasGeo Bridge' (trabajar en tu ventana) y muestra su estado")
    envi_sub = envi_p.add_subparsers(dest="action", required=True)
    envi_sub.add_parser("install-extension", help="Instala la extension en tu carpeta de extensiones de ENVI (reinicia ENVI)")
    envi_sub.add_parser("uninstall-extension", help="Quita la extension")
    envi_sub.add_parser("status", help="Version de ENVI, extension instalada y si el puente esta activo ahora")

    ms_p = sub.add_parser("metashape", help="Metashape: instala 'AtlasGeo Bridge' (trabajar en tu ventana), estado y catalogo de la API")
    ms_sub = ms_p.add_subparsers(dest="action", required=True)
    ms_sub.add_parser("install-bridge", help="Instala el puente en la carpeta de scripts de Metashape (reinicia Metashape)")
    ms_sub.add_parser("uninstall-bridge", help="Quita el puente")
    ms_sub.add_parser("status", help="Ejecutable, puente instalado y si tu ventana esta conectada ahora")
    ms_sub.add_parser("catalog", help="Regenera el catalogo de la API de Metashape instalada (search_metashape_api)")

    rg_p = sub.add_parser("rustgis", help="RustGIS: instala el plugin 'AtlasGeo-AI' (tus tools en su caja de herramientas) y su estado")
    rg_sub = rg_p.add_subparsers(dest="action", required=True)
    rg_sub.add_parser("install-plugin", help="Registra el plugin AtlasGeo-AI en RustGIS (una vez; reinicia RustGIS si esta abierto)")
    rg_sub.add_parser("uninstall-plugin", help="Quita el plugin de RustGIS (tus tools siguen en su carpeta)")
    rg_sub.add_parser("status", help="Si el plugin esta instalado, desde que carpeta y con que tools")

    bib = sub.add_parser("biblioteca", help="Biblioteca global: carpetas de datos que usa cualquier workspace")
    bib_sub = bib.add_subparsers(dest="action", required=True)
    bib_add = bib_sub.add_parser("add", help="Registra una carpeta con tu nombre (p. ej. por lugar) y la escanea")
    bib_add.add_argument("ruta", help="Carpeta con los datos (no se copia ni se modifica)")
    bib_add.add_argument("--nombre", default="",
                         help="Alias que veras tu y el LLM (p. ej. Oxapampa); por defecto, el nombre de la carpeta")
    bib_add.add_argument("--crs", required=True,
                         help="Sistema de coordenadas de la carpeta: EPSG:4326 o zona UTM (18S, EPSG:32718)")
    bib_sub.add_parser("list", help="Carpetas registradas con su contenido por tipo")
    bib_rm = bib_sub.add_parser("remove", help="Quita la carpeta del registro (no borra archivos)")
    bib_rm.add_argument("nombre")
    bib_rs = bib_sub.add_parser("rescan", help="Vuelve a escanear una carpeta (tras agregar o quitar archivos)")
    bib_rs.add_argument("nombre")
    bib_sc = bib_sub.add_parser("scripts", help="Elige la carpeta de la Biblioteca donde se guardan los scripts que pidas guardar")
    bib_sc.add_argument("nombre", nargs="?", default=None, help="Carpeta registrada; sin nombre muestra la actual")
    bib_sc.add_argument("--quitar", action="store_true", help="Deja de usar una carpeta de scripts (no borra nada)")

    tl = sub.add_parser("tools", help="Tools reutilizables del toolbox AtlasGeo-AI de cada programa: list | show | remove | import")
    tl_sub = tl.add_subparsers(dest="action", required=True)
    tl_list = tl_sub.add_parser("list", help="Tools instaladas (de todos los programas o de uno)")
    tl_list.add_argument("--server", default=None, help="Solo las de un programa (p. ej. qgis)")
    tl_show = tl_sub.add_parser("show", help="Ficha de una tool: que hace, parametros y como ejecutarla")
    tl_show.add_argument("nombre", help="Nombre (area_poligonos) o id (atlasgeoai:area_poligonos)")
    tl_show.add_argument("--server", default=None, help="Programa, si dos tienen una tool con el mismo nombre")
    tl_rm = tl_sub.add_parser("remove", help="Quita una tool del toolbox (su codigo queda archivado en _versions/)")
    tl_rm.add_argument("nombre", help="Nombre (area_poligonos) o id (atlasgeoai:area_poligonos)")
    tl_rm.add_argument("--server", default=None, help="Programa, si dos tienen una tool con el mismo nombre")
    tl_rm.add_argument("--yes", action="store_true", help="No pedir confirmacion")
    tl_imp = tl_sub.add_parser("import", help="Importa una tool (.py) a la caja AtlasGeo-AI de su programa: la prueba "
                                              "con tus datos y solo la guarda si funciona")
    tl_imp.add_argument("archivo", help="El .py de la tool, llamado como la tool (p. ej. area_por_clase.py)")
    tl_imp.add_argument("--server", default=None, choices=["qgis", "arcgispro", "metashape", "rustgis"],
                        help="Programa de la tool (por defecto se reconoce por su codigo)")
    tl_imp.add_argument("--test", action="append", default=[], metavar="CLAVE=VALOR",
                        help="Dato de prueba de un parametro (repetible), p. ej. --test capa=C:/datos/distritos.gpkg")
    tl_imp.add_argument("--overwrite", action="store_true", help="Reemplaza una tool con ese nombre (se archiva)")
    tl_imp.add_argument("--yes", action="store_true", help="No pedir confirmacion")
    tl_nat = tl_sub.add_parser("nativos", help="Algoritmos nativos de cada programa que usas: los que funcionaron varias "
                                               "veces estan en el cerebro, listos para ejecutar sin buscarlos")
    tl_nat.add_argument("--server", default=None, help="Solo los de un programa (p. ej. qgis)")
    tl_nat.add_argument("--quitar", default=None, metavar="ID",
                        help="Quita uno de la lista y del cerebro (p. ej. native:dissolve; requiere --server)")

    wf = sub.add_parser("workflow", help="Workflows: recetas de procesamiento (Metashape, QGIS, ArcGIS Pro, ENVI y "
                                         "recetas de AtlasGeo)")
    wf_sub = wf.add_subparsers(dest="action", required=True)
    wf_add = wf_sub.add_parser("add", help="Registra el archivo de una receta (queda en su lugar; editala en su programa)")
    wf_add.add_argument("archivo", help="Batch Process de Metashape (.xml), modelo de QGIS (.model3), caja de ArcGIS "
                                        "Pro (.atbx/.tbx), modelo de ENVI Modeler (.model) o receta de AtlasGeo "
                                        "(.atlas.json)")
    wf_add.add_argument("--nombre", default="", help="Alias (por defecto, el nombre del archivo)")
    wf_add.add_argument("--copiar", action="store_true",
                        help="Copia el archivo a la subcarpeta de su programa en tu carpeta de workflows")
    wf_sub.add_parser("list", help="Workflows registrados con su programa, version y pasos")
    wf_show = wf_sub.add_parser("show", help="Pasos de un workflow con sus parametros")
    wf_show.add_argument("nombre")
    wf_rm = wf_sub.add_parser("remove", help="Quita el workflow del registro (no borra el archivo)")
    wf_rm.add_argument("nombre")
    wf_val = wf_sub.add_parser("validate", help="Revisa el workflow antes de ejecutar (pasos, dependencias, entradas)")
    wf_val.add_argument("nombre")
    wf_val.add_argument("--param", action="append", default=[], metavar="NOMBRE=VALOR",
                        help="QGIS/ArcGIS/ENVI: valor de una entrada del modelo (repetible)")
    wf_val.add_argument("--herramienta", default=None, help="ArcGIS: herramienta de la caja (si tiene varias)")
    wf_run = wf_sub.add_parser("run", help="Ejecuta el workflow tal cual (Metashape: job fase por fase; ENVI: modelo)")
    wf_run.add_argument("nombre")
    wf_run.add_argument("--project", default=None, help="Metashape: proyecto (.psx)")
    wf_run.add_argument("--desde-paso", type=int, default=1, help="Metashape: retomar desde este paso (el que fallo)")
    wf_run.add_argument("--target", choices=["auto", "live", "headless"], default="headless",
                        help="Metashape: live = tu ventana, headless = invisible (default), auto = la ventana si esta conectada")
    wf_run.add_argument("--param", action="append", default=[], metavar="NOMBRE=VALOR",
                        help="ENVI: valor de una entrada del modelo (repetible)")
    wf_run.add_argument("--output-dir", default=None, help="ENVI: carpeta de salidas")
    wf_dir = wf_sub.add_parser("carpeta", help="Carpeta de workflows (una subcarpeta por programa): sin ruta, la "
                                                "muestra")
    wf_dir.add_argument("ruta", nargs="?", default=None)
    wf_dir.add_argument("--mover", action="store_true",
                        help="Mueve tambien los workflows de la carpeta anterior (los del perfil se mueven siempre)")
    wf_ed = wf_sub.add_parser("editor", help="Editor para abrir las recetas de AtlasGeo (code, antigravity...): sin "
                                             "comando, lo muestra")
    wf_ed.add_argument("comando", nargs="?", default=None)
    wf_ed.add_argument("--sistema", action="store_true", help="Vuelve a la aplicacion asociada del sistema")
    wf_open = wf_sub.add_parser("abrir", help="Abre un workflow para editarlo (o su carpeta con --carpeta)")
    wf_open.add_argument("nombre", nargs="?", default="")
    wf_open.add_argument("--carpeta", action="store_true",
                         help="Muestra el archivo en su carpeta (sin nombre: la carpeta de workflows)")
    wf_tpl = wf_sub.add_parser("template", help="Escribe una receta de AtlasGeo de ejemplo (.atlas.json) para editarla")
    wf_tpl.add_argument("archivo", help="Ruta del archivo a crear (no sobrescribe uno existente)")
    wf_job = wf_sub.add_parser("job", help="Avance de las recetas de AtlasGeo lanzadas (sin id: las ultimas)")
    wf_job.add_argument("job_id", nargs="?", default=None)
    wf_job.add_argument("--cancelar", action="store_true", help="Detiene la receta en el siguiente control")

    conf = sub.add_parser("confirmacion", help="Propuestas del LLM que esperan tu decision (workspaces con "
                                               "errores=confirmar)")
    conf_sub = conf.add_subparsers(dest="action", required=True)
    conf_ls = conf_sub.add_parser("list", help="Propuestas pendientes (de un workspace o de todos)")
    conf_ls.add_argument("--workspace", default=None)
    for name, desc in (("aprobar", "Aprueba la propuesta: el LLM puede relanzar el workflow"),
                       ("rechazar", "Rechaza la propuesta: el workflow no se relanza")):
        c = conf_sub.add_parser(name, help=desc)
        c.add_argument("id", help="Id de la propuesta (atlasgeo confirmacion list)")
        c.add_argument("--workspace", required=True)

    ws = sub.add_parser("workspace", help="Gestiona workspaces: create/add/rescan/list/remove")
    ws_sub = ws.add_subparsers(dest="action", required=True)
    ws_create = ws_sub.add_parser("create", help="Crea un directorio de trabajo físico y lo registra")
    ws_create.add_argument("nombre", help="Nombre del workspace (alias que verá el LLM)")
    ws_create.add_argument("--path", required=True, help="Carpeta tuya donde crear el directorio "
                          "(nunca dentro de ~/.atlasgeo)")
    ws_create.add_argument("--utm", default="", help="Zona UTM de trabajo (WGS84): 18S, 17N o EPSG:32718")
    ws_add = ws_sub.add_parser("add", help="Mapea un directorio existente del sistema como workspace")
    ws_add.add_argument("ruta_local", help="Ruta del directorio existente a mapear")
    ws_add.add_argument("--alias", default=None, help="Nombre corto (default: nombre de la carpeta)")
    ws_add.add_argument("--utm", default="", help="Zona UTM de trabajo (WGS84): 18S, 17N o EPSG:32718")
    ws_rescan = ws_sub.add_parser("rescan", help="Re-escanea el workspace activo (o el indicado)")
    ws_rescan.add_argument("alias", nargs="?", default=None, help="Workspace a re-escanear (default: activo)")
    ws_sub.add_parser("list", help="Lista workspaces creados y mapeados con su estado")
    ws_put = ws_sub.add_parser("put", help="Copia archivos/carpetas (LiDAR, shp, raster, docs...) a un workspace")
    ws_put.add_argument("alias", help="Workspace destino")
    ws_put.add_argument("paths", nargs="+", help="Archivos o carpetas a copiar")
    ws_put.add_argument("--force", action="store_true", help="Sobrescribir archivos existentes")
    ws_put.add_argument("--no-ingest", dest="no_ingest", action="store_true",
                        help="No convertir documentos (Word/PDF) a Markdown")
    ws_files = ws_sub.add_parser("files", help="Lista los archivos catalogados de un workspace")
    ws_files.add_argument("alias")
    ws_files.add_argument("--categoria", default=None,
                          help="nubes_puntos | rasters | vectores | documentos | bases_datos_espaciales | ...")
    ws_rm = ws_sub.add_parser("remove", help="Des-registra un workspace (sin borrar datos externos)")
    ws_rm.add_argument("alias")
    ws_rm.add_argument("--delete", action="store_true",
                       help="Eliminar también la carpeta física SOLO si AtlasGeo la creó "
                            "(un directorio mapeado externo nunca se borra)")
    ws_cfg = ws_sub.add_parser("config", help="Configuracion del workspace: automatizacion y fotogrametria")
    ws_cfg.add_argument("alias")
    ws_cfg.add_argument("--errores", choices=["resolver", "confirmar"], default=None,
                        help="resolver: el LLM corrige y retoma solo; confirmar: propone y espera al usuario")
    ws_cfg.add_argument("--vigilante", choices=["on", "off"], default=None,
                        help="on: un script vigila los procesos largos y despierta al LLM solo ante error o al terminar")
    ws_cfg.add_argument("--geoide", choices=["EGM2008", "ninguno"], default=None,
                        help="EGM2008: las fotos traen altura elipsoidal y se pasa a sobre el nivel del mar; "
                             "ninguno: solo UTM, las alturas quedan como vienen en las fotos")
    ws_cfg.add_argument("--calibracion-fija", dest="calibracion_fija", choices=["on", "off"], default=None,
                        help="on: fija la calibracion del EXIF al alinear (vuelos solo nadir sin GCP)")

    vig = sub.add_parser("vigilante", help="Vigila un proceso largo; termina solo ante error, atasco o fin")
    vig.add_argument("job", nargs="?", default=None, help="job_id (list_jobs) o carpeta del job")
    vig.add_argument("--intervalo", type=float, default=15, help="segundos entre lecturas (default 15)")
    vig.add_argument("--atascado-min", type=float, default=30, help="minutos sin avance = atascado (default 30)")
    vig.add_argument("--confirmacion", default=None, help="En vez de un job: espera tu decision sobre esta propuesta")
    vig.add_argument("--workspace", default=None, help="Workspace de la propuesta (con --confirmacion)")

    prj = sub.add_parser("project", help="Gestiona proyectos registrados (lista y retoma sin recargar)")
    prj_sub = prj.add_subparsers(dest="action", required=True)
    prj_sub.add_parser("list", help="Lista proyectos registrados (registro de workspaces)")
    prj_r = prj_sub.add_parser("resume", help="Muestra el mapa .atlasgeo/ATLASGEO.md de un proyecto")
    prj_r.add_argument("name")
    prj_rm = prj_sub.add_parser("rm", help="Quita un proyecto del registro maestro")
    prj_rm.add_argument("name")

    br = sub.add_parser("brains", help="Gestiona los dos cerebros: base (dev) y aprendizaje (usuario)")
    br_sub = br.add_subparsers(dest="action", required=True)
    br_sub.add_parser("status", help="Estado de ambos cerebros")
    br_sub.add_parser("list", help="Lista las tools, scripts, analisis y workflows que el cerebro conoce")
    br_sub.add_parser("stats", help="Métrica de aprendizaje: scripts creados vs reutilizados")
    br_sub.add_parser("sync", help="Pone el cerebro al dia con las tools, scripts y workflows del equipo")
    br_cp = br_sub.add_parser("compact", help="Reescribe el grafo sin versiones viejas ni borrados (ocupa menos)")
    br_cp.add_argument("--base", action="store_true",
                       help="Compacta el cerebro BASE (solo desde un checkout del codigo; antes de commitearlo)")
    br_re = br_sub.add_parser("reindex", help="Migra el cerebro viejo a referencias (sin --aplicar solo informa)")
    br_re.add_argument("--aplicar", action="store_true",
                       help="Quita los nodos viejos y las copias de codigo de brain_learning/scripts")
    br_exp = br_sub.add_parser("export", help="Exporta el cerebro BASE entrenado a un .zip (para subir a producción)")
    br_exp.add_argument("destino", help="Ruta del .zip de salida (ej. brain_base.zip)")
    br_imp = br_sub.add_parser("import", help="Importa un cerebro BASE entrenado (.zip) a este entorno")
    br_imp.add_argument("origen", help="Ruta del .zip a importar")

    ui = sub.add_parser("ui", help="Abre el panel FastAPI de administración (dashboard + consola en vivo)")
    ui.add_argument("--port", type=_port, default=WEBUI_DEFAULT_PORT)

    mem = sub.add_parser("memory", help="Busca y guarda notas en el cerebro de AtlasGeo AI")
    mem_sub = mem.add_subparsers(dest="action", required=True)
    mem_search = mem_sub.add_parser("search", help="Busca en la memoria (scripts/logs/memoria/docs/skills/learning)")
    mem_search.add_argument("query", help="Texto a buscar")
    mem_search.add_argument("--sources", default=None,
                            help="Fuentes separadas por coma: scripts,logs,memoria,docs,skills,learning (default: todas)")
    mem_search.add_argument("--limit", type=_positive_int, default=10, help="Número máximo de resultados (default 10)")
    mem_save = mem_sub.add_parser("save", help="Guarda una leccion en el cerebro de aprendizaje")
    mem_save.add_argument("nota", help="Texto de la nota")
    mem_save.add_argument("--topic", default=None,
                          help="Tema/título de la nota (default: primeras palabras de la nota)")
    mem_save.add_argument("--tags", default=None, help="Tags separados por coma")
    mem_save.add_argument("--sobre", default=None,
                          help="Tool, script, analisis, workflow o programa (gee, qgis...) del que trata: queda conectada a el")

    sub.add_parser("doctor", help="Diagnóstico rápido de salud del sistema (servidores, deps, binarios, cerebro)")
    lim = sub.add_parser("limpiar", help="Borra los temporales de AtlasGeo y lo que lleva tiempo en la papelera")
    lim.add_argument("--horas", type=float, default=24, help="Conserva lo usado en las ultimas N horas (default 24)")

    ing = sub.add_parser(
        "ingest",
        help="Convierte documentos (Word/PDF/Excel/PPT/HTML) a Markdown con MarkItDown, sin LLM",
    )
    ing.add_argument("paths", nargs="+", help="Archivo(s) o carpeta(s) a convertir (las carpetas se recorren enteras)")
    ing.add_argument("--modo", choices=["cerebro", "convertir", "destilar"], default="cerebro",
                     help="cerebro (default) lo guarda en el cerebro; convertir solo deja el Markdown en la Biblioteca "
                          "(documentos); destilar guarda solo lo relevante en el cerebro de APRENDIZAJE")
    ing.add_argument("--foco", default="", help="destilar: temas de interes (p. ej. 'pendientes, retiros')")
    ing.add_argument("--destino", choices=["auto", "docs", "skill"], default="auto",
                     help="auto clasifica solo (default); docs = normas/teoría; skill = procedimiento")
    ing.add_argument("--nombre", default=None, help="Nombre de salida (solo con un archivo)")
    ing.add_argument("--allow-risky", dest="allow_risky", action="store_true",
                     help="Guardar aunque la revisión encuentre frases sospechosas de prompt-injection (solo si confías en el origen)")
    ing.add_argument("--base", action="store_true",
                     help="Solo desde un checkout del código: guarda el documento en el cerebro BASE (se distribuye); sin esto va a APRENDIZAJE")

    cp = sub.add_parser("capabilities", help="Qué tareas GIS cubren las tools de AtlasGeo (sin programar) y qué falta")
    cp.add_argument("query", nargs="*", help="Tarea a buscar (ej. 'calcular ndvi'); vacío = resumen de cobertura")
    cp.add_argument("--gaps", action="store_true", help="Lista solo las tareas sin tool (hoja de ruta)")

    ld = sub.add_parser("lidar", help="Nubes de puntos LAS/LAZ: clasificar (ML sin calibrar), entrenar modelos, info, MDT y guardar o descartar la vista previa")
    ld_sub = ld.add_subparsers(dest="action", required=True)
    ld_c = ld_sub.add_parser("classify", help="Clasifica una nube (ML auto-entrenado por defecto; escribe un LAS/LAZ nuevo)")
    ld_c.add_argument("input", help="Nube .las/.laz")
    ld_c.add_argument("-o", "--output", default="", help="Salida (default: <nube>_ml.las junto al original)")
    ld_c.add_argument("--method", choices=["ml", "ground", "noise", "vegetation", "complete"], default="ml",
                      help="complete: con el suelo ya clasificado, añade ruido (7), edificios (6), vegetación (3/4/5) y el resto 1")
    ld_c.add_argument("--model", default="auto", help="'auto' (aprende de la propia nube) o el nombre de un modelo guardado")
    ld_c.add_argument("--save-model", default="", help="Guarda el modelo auto-entrenado con este nombre para reutilizarlo en otras hojas")
    ld_c.add_argument("--min-building-height", type=float, default=2.5, help="Altura mínima de un edificio en m (default 2.5)")
    ld_c.add_argument("--no-smooth", action="store_true", help="Sin suavizado por vecinos")
    ld_c.add_argument("--only-unclassified", action="store_true", help="Solo toca los puntos sin clasificar (0/1)")
    ld_c.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto", help="auto: GPU si funciona, si no (o si falta VRAM) la CPU/RAM del equipo")
    ld_c.add_argument("--preview", action="store_true", help="Escribe en vista_previa_lidar/ junto a la nube (sin nombre fijo); guárdalo con lidar commit o descártalo con lidar discard (o en la WebUI)")
    ld_t = ld_sub.add_parser("train", help="Entrena un modelo con nubes YA clasificadas (etiquetas reales)")
    ld_t.add_argument("inputs", nargs="+", help="Nubes .las/.laz con clasificación ASPRS")
    ld_t.add_argument("--name", required=True, help="Nombre del modelo (si ya existe, se le AÑADEN las nubes)")
    ld_t.add_argument("--replace", action="store_true", help="Reemplaza el modelo existente desde cero en vez de acumular")
    ld_t.add_argument("--device", choices=["auto", "gpu", "cpu"], default="auto")
    ld_sub.add_parser("models", help="Lista los modelos ML guardados y el dispositivo (GPU/CPU) disponible")
    ld_i = ld_sub.add_parser("info", help="Puntos, CRS y clases de una nube")
    ld_i.add_argument("input")
    ld_d = ld_sub.add_parser("dem", help="MDT (o DSM) GeoTIFF de una nube con el suelo clasificado (malla TIN con huecos en suave)")
    ld_d.add_argument("input", help="Nube .las/.laz con suelo (clase 2)")
    ld_d.add_argument("-o", "--output", default="", help="Salida .tif (default: <nube>_dtm.tif junto a la nube, sin pisar nada)")
    ld_d.add_argument("--resolution", type=float, default=1.0, help="Tamaño de celda en m (default 1.0)")
    ld_d.add_argument("--surface", choices=["dtm", "dsm"], default="dtm")
    ld_d.add_argument("--sin-relleno", action="store_true", help="No rellenar en suave los huecos sin suelo (deja los planos del TIN)")
    ld_d.add_argument("--sin-huellas", action="store_true", help="No alisar las huellas de edificios")
    ld_com = ld_sub.add_parser("commit", help="Guarda un resultado de vista_previa_lidar/ junto a su nube original")
    ld_com.add_argument("path", help="Resultado en vista_previa_lidar/")
    ld_com.add_argument("--nombre", default="", help="Nombre del archivo guardado (por defecto el del resultado)")
    ld_dis = ld_sub.add_parser("discard", help="Borra un resultado de vista_previa_lidar/ (la nube original no se toca)")
    ld_dis.add_argument("path", help="Resultado en vista_previa_lidar/")

    gw = sub.add_parser("gateway", help="Gateway: status | start | stop [--all] | restart | reload | logs | running | cancel | kill")
    gw_sub = gw.add_subparsers(dest="gateway_cmd", required=True)
    gw_sub.add_parser("status", help="Daemon compartido (vivo/clientes) + backends up/down + últimas llamadas")
    gw_stop = gw_sub.add_parser("stop", help="Apaga el daemon compartido del gateway (y sus backends)")
    gw_stop.add_argument("--all", action="store_true",
                         help="Cierra tambien los procesos atlasgeo-gateway que lanzaron los clientes LLM (relays/autonomos)")
    gw_sub.add_parser("start", help="Levanta el daemon compartido si no hay uno")
    gw_sub.add_parser("restart", help="Reinicia el daemon compartido (stop + start)")
    gw_sub.add_parser("reload", help="Recarga en caliente MCPs/config del daemon sin cortar las ventanas conectadas")
    gw_logs = gw_sub.add_parser("logs", help="Registro centralizado (system, gateway y cada servidor), como la consola "
                                             "de la WebUI")
    gw_logs.add_argument("--lines", type=int, default=100, help="Lineas recientes a mostrar (default 100)")
    gw_logs.add_argument("-f", "--follow", action="store_true", help="Sigue mostrando las nuevas hasta Ctrl+C")
    gw_logs.add_argument("--server", default="", help="Solo el log de este servidor (p. ej. qgis, gateway, system)")
    gw_sub.add_parser("running", help="Llamadas a tools en ejecucion (con su id para 'gateway cancel')")
    gw_can = gw_sub.add_parser("cancel", help="Descarta llamadas que quedaron 'en ejecucion' (no toca el proceso real)")
    gw_can.add_argument("call_id", nargs="?", default="", help="Id de la llamada (gateway running); sin id, todas")
    gw_can.add_argument("--server", default="", help="Solo las de este servidor (p. ej. envi)")
    gw_kill = gw_sub.add_parser("kill", help="Cierra un programa trabado y descarta sus llamadas: envi | qgis | "
                                            "metashape | arcgispro")
    gw_kill.add_argument("programa", choices=sorted(KILLABLE))
    gw_kill.add_argument("--todas", action="store_true",
                         help="Tambien las instancias que abriste tu (por defecto solo las que abrio AtlasGeo)")
    gw_kill.add_argument("--yes", action="store_true", help="No pedir confirmacion")

    sub.add_parser("uninstall", help="Quita AtlasGeo de los clientes LLM, cierra el gateway y sus procesos y desinstala atlasgeo-ai (uv tool)")

    return p


__all__ = ["build_parser"]