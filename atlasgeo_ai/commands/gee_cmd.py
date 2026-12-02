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

from typing import Any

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


def _ee_or_fail() -> Any:
    from atlasgeo_ai.tools import gee_exports

    ee, err = gee_exports.init_ee()
    if err:
        _fail({"error": err})
    return ee


def cmd_tools(args) -> None:
    """Sube o actualiza las tools de AtlasGeo-AI (preproceso/nubes, escenas/buscar, mosaicos/cobertura) en tu
    repositorio de tools del Code Editor, para importarlas con require en tus scripts."""
    from atlasgeo_ai.tools import gee_lib, gee_scripts_repo

    repo = gee_scripts_repo.tools_repo()
    if not repo:
        _fail({"error": gee_scripts_repo.USER_HINT})
    res = gee_lib.sync(_ee_or_fail(), repo)
    if "error" in res:
        _fail(res)
    changed = res["updated"] + res["deleted"]
    print(f"Tools en {repo}: " + (", ".join(changed) + " actualizadas" if changed else "ya estaban al dia"))
    for name, path in gee_lib.require_paths(repo).items():
        print(f"  {name}: require('{path}')")


def cmd_scripts(args) -> None:
    """Tus repositorios del Code Editor; con una ruta, sus scripts o el codigo de uno."""
    from atlasgeo_ai.tools import gee_scripts_repo

    res = gee_scripts_repo.browse(_ee_or_fail(), args.ruta)
    if "error" in res:
        _fail(res)
    if "repos" in res:
        for r in res["repos"]:
            print(f"  {r['name']:<30} {'(tools de AtlasGeo-AI)' if r['tools'] else ''}")
    elif "code" in res:
        print(res["code"])
    else:
        for s in res["scripts"]:
            print(f"  {s['ref']}")
        print(f"  {res['count']} script(s)")


def cmd_move(args) -> None:
    from atlasgeo_ai.tools import gee_scripts_repo

    res = gee_scripts_repo.move_script(_ee_or_fail(), args.origen, args.destino, args.overwrite)
    if "error" in res:
        _fail(res)
    print(f"Movido {res['moved']} -> {res['to']}")


def cmd_delete(args) -> None:
    from atlasgeo_ai.tools import gee_scripts_repo
    from atlasgeo_ai.views.cli import ux

    if not args.yes and not ux.confirm(f"Borrar {args.ruta} del Code Editor? (queda en el historial git)"):
        print("Cancelado.")
        return
    res = gee_scripts_repo.delete_script(_ee_or_fail(), args.ruta)
    if "error" in res:
        _fail(res)
    print(f"Borrado {res['deleted']}")


def cmd_logout(args) -> None:
    res = gee_auth.logout()
    if "error" in res:
        _fail(res)
    print("Sesion local de Earth Engine cerrada.")


def cmd_sync(args) -> None:
    """Rastrea los repositorios (propios y seguidos) y registra en el cerebro lo nuevo o cambiado."""
    from atlasgeo_ai.tools import gee_tracker

    res = gee_tracker.track(_ee_or_fail(), force=args.force)
    if res.get("status") == "reciente":
        print("Ya se reviso hace poco (usa --force para revisar ahora).")
        return
    if res.get("status") == "en_curso":
        print("Hay una revision en curso.")
        return
    print(f"{res['repos']} repositorio(s), {res['scripts']} script(s); leidos (nuevos o cambiados): {res['read']}")
    for err in res["errors"]:
        print(f"  error: {err}")


def cmd_follow(args) -> None:
    """Registra un repositorio compartido por un colega con su modo; sin argumento, lista los registrados."""
    from atlasgeo_ai.tools import gee_scripts_repo, gee_tracker

    if not args.repo:
        repos = gee_scripts_repo.followed()
        print("\n".join(f"  {r}  ({'escritura' if w else 'lectura'})" for r, w in repos.items())
              if repos else "No registraste repositorios compartidos.")
        return
    ee = _ee_or_fail()
    res = gee_scripts_repo.follow_repo(ee, args.repo, args.write)
    if "error" in res:
        _fail(res)
    tracked = gee_tracker.track(ee, force=True)
    print(f"Registrado {res['followed']} ({'escritura' if res['write'] else 'lectura'}). "
          f"Scripts leidos: {tracked.get('read', 0)}")


def cmd_unfollow(args) -> None:
    from atlasgeo_ai.tools import gee_scripts_repo

    res = gee_scripts_repo.unfollow_repo(args.repo)
    if "error" in res:
        _fail(res)
    print(f"Dejaste de seguir {res['unfollowed']}")
