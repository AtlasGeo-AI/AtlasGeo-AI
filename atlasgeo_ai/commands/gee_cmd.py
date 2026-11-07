# ==============================================================================
# SCRIPT_ID: commands_gee_cmd
# DESCRIPTION: Comandos `atlasgeo gee status|login|project|verify|logout`: conexion con Google
#   Earth Engine. `login` abre la pagina de Google la primera vez.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "estado / siguiente paso"}
# DEPENDENCIES: [atlasgeo_ai.tools.gee_auth]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.tools import gee_auth


def _si_no(ok: bool) -> str:
    return "si" if ok else "no"


def _show(st: dict) -> None:
    print(f"  earthengine-api instalado : {_si_no(st['installed'])}")
    print(f"  sesion con Google         : {_si_no(st['logged_in'])}")
    print(f"  proyecto                  : {st['project'] or '-'}")
    print(f"  verificado                : {_si_no(st['verified'])}")
    print(f"  -> {st['next_step']}")


def _fail(res: dict) -> None:
    raise SystemExit(f"Error: {res['error']}")


def cmd_status(args) -> None:
    _show(gee_auth.status())


def cmd_login(args) -> None:
    res = gee_auth.login(force=bool(getattr(args, "force", False)))
    if "error" in res:
        _fail(res)
    print(res.get("message") or "Ya hay una sesion de Google iniciada (usa --force para cambiar de cuenta).")


def cmd_project(args) -> None:
    res = gee_auth.set_project(args.project)
    if "error" in res:
        _fail(res)
    _show(gee_auth.status())


def cmd_verify(args) -> None:
    res = gee_auth.verify(getattr(args, "project", "") or "")
    if "error" in res:
        _fail(res)
    print("Conexion con Earth Engine verificada.")
    _show(gee_auth.status())


def cmd_install_js(args) -> None:
    from atlasgeo_ai.tools import gee_runner

    print("Instalando @google/earthengine con npm (descarga de internet)...")
    res = gee_runner.install_js_client()
    if "error" in res:
        _fail(res)
    print(res["message"])


def cmd_logout(args) -> None:
    res = gee_auth.logout()
    if "error" in res:
        _fail(res)
    print("Sesion local de Earth Engine cerrada.")
