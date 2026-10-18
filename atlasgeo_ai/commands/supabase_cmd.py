# ==============================================================================
# SCRIPT_ID: commands_supabase_cmd
# DESCRIPTION: `atlasgeo supabase status|connect|test|disconnect`: conecta el MCP alojado de Supabase A TRAVES de
#   AtlasGeo (token con alcance + ID de proyecto; sin Node). El token se pide por --token-env o por prompt oculto
#   (evita dejarlo en el historial del shell) y vive solo en el perfil local. Tras guardar, recarga el gateway.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "estado sin secretos"}
# DEPENDENCIES: [tools.config_store, tools.supabase_mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import getpass
import sys

from atlasgeo_ai.tools import supabase_mcp as sm
from atlasgeo_ai.tools.config_store import AtlasConfig


def _show(pub: dict) -> None:
    print()
    print(f"  proyecto      : {pub['project_ref'] or '-'}")
    tok = "si" + (f" (variable {pub['token_env']})" if pub["token_env"] else "") if pub["token_set"] else "no"
    print(f"  token guardado: {tok}")
    print(f"  modo          : {'lectura y escritura' if pub['allow_write'] else 'solo lectura'}")
    print(f"  grupos        : {', '.join(pub['features']) or ', '.join(sm.DEFAULT_FEATURES) + ' (por defecto)'}")
    print(f"  listo         : {'si' if pub['ready'] else 'no (falta token o proyecto)'}")
    print()


def _reload_gateway() -> None:
    from atlasgeo_ai.views.cli import handlers

    handlers._print_reload(handlers._request_reload(), announce_missing=False)


def cmd_status(_args) -> None:
    _show(AtlasConfig().get_supabase_mcp_public())


def cmd_connect(args) -> None:
    ref = (args.project_ref or "").strip()
    if not sm._REF_RE.match(ref):
        raise SystemExit("Error: --project-ref no es valido (es el ID de 20 caracteres de tu proyecto, no su nombre)")
    features = None
    if args.features:
        features = list(sm.parse_features(args.features))
        bad = [f for f in features if f not in sm.VALID_FEATURES]
        if bad:
            raise SystemExit(f"Error: grupos no validos: {', '.join(bad)} (validos: {', '.join(sorted(sm.VALID_FEATURES))})")
    cfg = AtlasConfig()
    token = token_env = None
    if args.token_env:
        token_env = args.token_env
    elif args.token:
        token = args.token
    elif not cfg.get_supabase_mcp_public()["token_set"]:
        if not sys.stdin.isatty():
            raise SystemExit("Error: pasa --token-env NOMBRE_VARIABLE (no hay terminal para pedir el token)")
        token = getpass.getpass("Token de acceso de Supabase (no se muestra): ")
        if not token.strip():
            raise SystemExit("Error: token vacio")
    cfg.set_supabase_mcp(token=token, token_env=token_env, project_ref=ref,
                         allow_write=bool(args.allow_write), features=features)
    print("\n  Supabase configurado en AtlasGeo.")
    _show(cfg.get_supabase_mcp_public())
    _reload_gateway()


def cmd_test(_args) -> None:
    cfg = AtlasConfig().get_supabase_mcp()
    s = sm.Settings(token=cfg["token"], project_ref=cfg["project_ref"], allow_write=cfg["allow_write"],
                    features=sm.parse_features(",".join(cfg["features"])))
    try:
        tools = asyncio.run(sm.list_tools(s, use_cache=False))
    except sm.SupabaseMcpError as exc:
        raise SystemExit(f"Error: {exc}") from exc
    print(f"\n  Conexion correcta: {len(tools)} herramientas disponibles para el LLM "
          f"({'lectura y escritura' if s.allow_write else 'solo lectura'}).\n")


def cmd_disconnect(_args) -> None:
    had = AtlasConfig().clear_supabase_mcp()
    print("\n  Configuracion de Supabase borrada de AtlasGeo." if had else "\n  No habia configuracion de Supabase.")
    _reload_gateway()
    print()
