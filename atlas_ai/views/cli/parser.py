# ==============================================================================
# SCRIPT_ID: views_cli_parser
# DESCRIPTION: Construccion del parser argparse de la vista CLI de AtlasAI.
#   Centraliza todos los subcomandos, sus opciones y ayuda. Sin logica de
#   dominio.
# INPUTS: {}
# OUTPUTS: {"argparse.ArgumentParser": "parser raiz de `atlas-ai`"}
# DEPENDENCIES: [argparse]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="atlas-ai", description="AtlasAI determinista (sin LLM)")
    sub = p.add_subparsers(dest="command", required=False)

    sub.add_parser("detect", help="Detecta clientes LLM instalados y sus configs")

    inst = sub.add_parser("install", help="Instala uv, dependencias y configura Obsidian")
    inst.add_argument("--yes", action="store_true", help="Aceptar todo sin preguntar")
    inst.add_argument("--no-obsidian", action="store_true", help="No pedir URL/token de Obsidian")

    setup = sub.add_parser("setup", help="Configura cliente(s) LLM con el JSON MCP del gateway")
    setup.add_argument("--client", choices=["claude", "opencode", "cursor", "antigravity"],
                       help="Solo este cliente (default: todos los detectados)")
    setup.add_argument("--runner", choices=["venv", "uv"], default="venv")
    setup.add_argument("--target", help="Ruta concreta del archivo de config")
    setup.add_argument("--auto", action="store_true", help="Escribir en el archivo detectado")
    setup.add_argument("--manual", action="store_true", help="Solo mostrar JSON o generar atlas_config.json")

    am = sub.add_parser("add-mcp", help="Instala y registra un MCP (URL GitHub o ruta local)")
    am.add_argument("source", help="https://github.com/... o /ruta/local")
    am.add_argument("--name", default=None, help="Nombre del MCP (default: del origen)")
    am.add_argument("--yes", action="store_true", help="Auto-confirmar")

    rm = sub.add_parser("rm-mcp", help="Des-registra (y opcionalmente borra) un MCP")
    rm.add_argument("name")
    rm.add_argument("--delete", action="store_true", help="Borrar también la carpeta")
    rm.add_argument("--yes", action="store_true", help="Auto-confirmar")

    um = sub.add_parser("update-mcp", help="Actualiza un MCP instalado (git pull)")
    um.add_argument("name")

    sdb = sub.add_parser("add-spatial-db", help="Registra una BD espacial (SpatiaLite/GeoPackage) para el LLM")
    sdb.add_argument("name", help="Nombre corto (lo verá el LLM)")
    sdb.add_argument("path", help="Ruta al archivo .sqlite/.db/.gpkg (absoluta o relativa al repo)")

    sub.add_parser("list-spatial-dbs", help="Lista las BDs espaciales registradas")

    rmsdb = sub.add_parser("rm-spatial-db", help="Des-registra una BD espacial")
    rmsdb.add_argument("name")

    apg = sub.add_parser("add-postgis", help="Registra una conexión PostGIS (host + credenciales) para el LLM")
    apg.add_argument("name", help="Nombre corto (lo verá el LLM)")
    apg.add_argument("--host", default="localhost", help="Host del servidor PostgreSQL")
    apg.add_argument("--port", type=int, default=5432, help="Puerto (default 5432)")
    apg.add_argument("--user", default="postgres", help="Usuario (default postgres)")
    apg.add_argument("--password", default="", help="Contraseña")
    apg.add_argument("--dbname", default="postgis_db", help="Base de datos a la que conectar")

    sub.add_parser("list-postgis", help="Lista las conexiones PostGIS registradas")

    rmpg = sub.add_parser("rm-postgis", help="Des-registra una conexión PostGIS")
    rmpg.add_argument("name")

    ws = sub.add_parser("add-workspace", help="Carga una carpeta de proyecto: escanea y cataloga BDs/vectores/rasters")
    ws.add_argument("name", help="Nombre del workspace (lo verá el LLM)")
    ws.add_argument("path", help="Ruta de la carpeta de trabajo (absoluta o relativa al repo)")
    ws.add_argument("--create", action="store_true", help="Crea la carpeta si no existe (+ .atlas/)")

    sub.add_parser("list-workspaces", help="Lista los workspaces cargados con su catálogo resumido")

    rws = sub.add_parser("rescan-workspace", help="Re-escanea una carpeta de proyecto (actualiza el catálogo)")
    rws.add_argument("name")

    rmws = sub.add_parser("rm-workspace", help="Des-registra un workspace")
    rmws.add_argument("name")

    prj = sub.add_parser("project", help="Gestiona proyectos registrados (lista y retoma sin recargar)")
    prj_sub = prj.add_subparsers(dest="action", required=True)
    prj_sub.add_parser("list", help="Lista proyectos registrados (registro de workspaces)")
    prj_r = prj_sub.add_parser("resume", help="Muestra el mapa .atlas/ATLAS.md de un proyecto")
    prj_r.add_argument("name")
    prj_rm = prj_sub.add_parser("rm", help="Quita un proyecto del registro maestro")
    prj_rm.add_argument("name")

    use = sub.add_parser("use", help="Activa MCPs en el gateway: use mcp <nombres...|all>")
    use.add_argument("resource", choices=["mcp"])
    use.add_argument("names", nargs="+")

    gf = sub.add_parser(
        "graphify",
        help="Gestiona el frontend de conocimiento graphify: install/uninstall/list/update",
    )
    gf_sub = gf.add_subparsers(dest="action", required=True)
    gf_inst = gf_sub.add_parser("install", help="Instala el skill de graphify en clientes LLM")
    gf_inst.add_argument("platforms", nargs="*", help="claude, antigravity, opencode, kimi, ... (default: todos)")
    gf_rm = gf_sub.add_parser("rm", help="Desinstala el skill de graphify de clientes LLM")
    gf_rm.add_argument("platforms", nargs="*", help="claude, antigravity, opencode, kimi, ...")
    gf_sub.add_parser("list", help="Lista plataformas con graphify instalado")
    gf_sub.add_parser("update", help="Actualiza el grafo de conocimiento (graphify update .)")

    sk = sub.add_parser("add-skill", help="Registra/copia un skill")
    sk.add_argument("name_or_path", help="Nombre (de skills/) o ruta con SKILL.md")
    sk.add_argument("--yes", action="store_true")

    ls = sub.add_parser("list", help="Lista skills o mcps")
    ls.add_argument("what", choices=["skills", "mcps"])

    rms = sub.add_parser("rm", help="Elimina un skill")
    rms.add_argument("what", choices=["skill"])
    rms.add_argument("name")
    rms.add_argument("--yes", action="store_true")

    ui = sub.add_parser("ui", help="Abre el panel FastAPI de administración (dashboard + consola en vivo)")
    ui.add_argument("--port", type=int, default=8787)

    return p


__all__ = ["build_parser"]