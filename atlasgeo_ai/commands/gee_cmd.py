"""Comandos `atlasgeo gee status|login|project|verify|logout`: conexion con Google Earth Engine. `login` abre la
pagina de Google la primera vez."""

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
    from atlasgeo_ai.tools import gee_auth

    ee, err = gee_auth.initialize_ee()
    if err:
        _fail({"error": err})
    return ee


def cmd_tools(args) -> None:
    """Sube o actualiza las tools de AtlasGeo-AI (preproceso/nubes, escenas/buscar, mosaicos/cobertura) en tu
    repositorio de tools del Code Editor, para importarlas con require en tus scripts."""
    from atlasgeo_ai.tools import gee_lib, gee_refs, gee_scripts_repo

    repo = gee_scripts_repo.tools_repo()
    if not repo:
        _fail({"error": gee_refs.USER_HINT})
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
    from atlasgeo_ai.core import ux
    from atlasgeo_ai.tools import gee_scripts_repo

    if not args.yes and not ux.confirm(f"Borrar {args.ruta} del Code Editor? (queda en el historial git)"):
        print("Cancelado.")
        return
    res = gee_scripts_repo.delete_script(_ee_or_fail(), args.ruta)
    if "error" in res:
        _fail(res)
    print(f"Borrado {res['deleted']}")


def _project() -> str:
    return gee_auth.status().get("project") or ""


def cmd_assets(args) -> None:
    """Tus assets de Earth Engine: list | upload | delete (los mismos servicios que la vista Earth Engine)."""
    from atlasgeo_ai.core import ux
    from atlasgeo_ai.tools import gee_asset_upload, gee_assets

    ee = _ee_or_fail()
    if args.assets_action == "list":
        res = gee_assets.list_assets(ee, _project(), args.parent)
        if "error" in res:
            _fail(res)
        for a in res["assets"]:
            print(f"  {a['kind']:<12} {a['id']}  {a['updated']}")
        print(f"  {res['count']} asset(s)" + (" (lista truncada: usa --parent)" if res["truncated"] else ""))
        for w in res.get("warnings", []):
            print(f"  aviso: {w}")
        return
    if args.assets_action == "upload":
        res = gee_asset_upload.upload_asset(ee, _project(), args.archivo, args.nombre, args.bucket)
        if "error" in res:
            _fail(res)
        print(f"Subiendo {res['asset_id']}" + (f" (tarea {res['task_id']})" if res.get("task_id") else ""))
        print(f"  {res['note']}")
        return
    if not args.yes and not ux.confirm(f"Borrar el asset {args.id} de Earth Engine? (no se puede deshacer)"):
        print("Cancelado.")
        return
    res = gee_asset_upload.delete_asset(ee, _project(), args.id)
    if "error" in res:
        _fail(res)
    print(f"Borrado {res.get('deleted') or args.id}")


def cmd_aoi(args) -> None:
    """Area activa de Earth Engine de un workspace: la que usa el LLM como region (igual que la vista Earth Engine)."""
    from pathlib import Path

    from atlasgeo_ai.tools import gee_inputs
    from atlasgeo_ai.workspaces.pathguard import within_workspace

    if gee_inputs.context_path(args.workspace) is None:
        _fail({"error": f"workspace no registrado: {args.workspace} (atlasgeo workspace list)"})
    try:
        if args.aoi_action == "set":
            path = Path(args.archivo).expanduser().resolve()
            if not path.is_file() or not within_workspace(path):
                _fail({"error": "el archivo debe existir dentro de un workspace registrado"})
            gee_inputs.set_aoi_from_file(str(path), args.filtro, args.workspace)
        elif args.aoi_action == "clear":
            gee_inputs.clear_aoi(args.workspace)
            print(f"Sin area activa en '{args.workspace}'.")
            return
    except ValueError as exc:
        _fail({"error": str(exc)})
    aoi = gee_inputs.load_context(args.workspace).get("aoi")
    if not aoi:
        print(f"'{args.workspace}' no tiene area activa (atlasgeo gee aoi set <archivo> --workspace {args.workspace}).")
        return
    print(f"Area activa de '{args.workspace}': {aoi.get('name')}  ({aoi.get('area_km2')} km2, "
          f"{aoi.get('features')} poligono(s))")
    print(f"  origen: {aoi.get('path') or 'dibujada en la WebUI'}")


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
