# ==============================================================================
# SCRIPT_ID: commands_colab_cmd
# DESCRIPTION: Comandos `atlasgeo colab ...`: sesion de Google, proyecto de cuota y ajustes, maquina (conectar,
#   detener, interrumpir, reiniciar), ejecutar un archivo .py o .ipynb, historial, archivos de la maquina y cuadernos.
#   Usan la misma sesion que la pestaña Colab y el LLM: lo que se ejecuta aqui tambien se ve en la WebUI.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "estado, salida de la ejecucion o archivo transferido"}
# DEPENDENCIES: [atlasgeo_ai.builtin_mcps.colab.engine]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import functools
import json
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine import auth, drive, geo, notebook, report, runtimes, scripts, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.gateway import gis_open
from atlasgeo_ai.gateway.pathguard import workspace_roots

NOTEBOOK_CELL_SEPARATOR = "\n\n"


def _guard(fn: Callable[[Any], None]) -> Callable[[Any], None]:
    """Un ColabError termina el comando con su mensaje (accionable), sin traceback. Al final suelta el kernel."""
    @functools.wraps(fn)
    def wrapper(args: Any) -> None:
        try:
            fn(args)
        except ColabError as exc:
            raise SystemExit(f"Error: {exc}") from None
        finally:
            session.release_shared()
    return wrapper


def _show_status(st: dict[str, Any]) -> None:
    s = st.get("session") or session.shared().status()
    cfg = settings.read_settings()
    print(f"  sesion de Google   : {'si' if st['logged_in'] else 'no'}{(' (' + st['account'] + ')') if st['account'] else ''}")
    print(f"  proyecto de cuota  : {st['project'] or '-'}")
    print(f"  maquina            : {s['accelerator'] if s['connected'] else 'ninguna'}")
    if s["connected"]:
        print(f"  apagado automatico : en {s['shutdown_in_s'] // 60} min sin uso")
    print(f"  inactividad maxima : {cfg['idle_minutes']} min · GPU/TPU para el LLM: {'si' if cfg['llm_accelerators'] else 'no'}")
    print(f"  Drive al apagar    : {'si' if cfg['drive_autosave'] else 'no'}")
    print(f"  avisos geoespaciales: {'si' if cfg['geo_checks'] else 'no'}")
    print(f"  -> {st['next_step']}")


@_guard
def cmd_status(args) -> None:
    _show_status({**auth.status(), "session": session.shared().status()})


@_guard
def cmd_login(args) -> None:
    res = auth.login(force=bool(args.force))
    print(res.get("message") or "Ya hay una sesion de Colab iniciada (usa --force para cambiar de cuenta).")


@_guard
def cmd_logout(args) -> None:
    auth.logout()
    print("Sesion de Colab cerrada y token revocado.")


@_guard
def cmd_enable_api(args) -> None:
    res = auth.enable_apis()
    for service, state in res["services"].items():
        print(f"  {service}: {state}")


@_guard
def cmd_config(args) -> None:
    changes: dict[str, Any] = {}
    if args.project is not None:
        changes["quota_project"] = args.project
    if args.idle_minutes is not None:
        changes["idle_minutes"] = args.idle_minutes
    if args.llm_accelerators is not None:
        changes["llm_accelerators"] = args.llm_accelerators == "si"
    if args.drive_autosave is not None:
        changes["drive_autosave"] = args.drive_autosave == "si"
    if args.geo_checks is not None:
        changes["geo_checks"] = args.geo_checks == "si"
    cfg = settings.update_settings(**changes) if changes else settings.read_settings()
    for key in settings.EDITABLE:
        print(f"  {key}: {cfg[key]}")


@_guard
def cmd_machines(args) -> None:
    rts = runtimes.Runtimes(auth.authorized_session(), auth.quota_project())
    print(f"  suscripcion: {rts.subscription().get('subscriptionTier', '-')}")
    print(f"  maquinas   : {', '.join(rts.eligible())}")


@_guard
def cmd_connect(args) -> None:
    print(f"Encendiendo una maquina {args.accelerator.upper()} (hasta un minuto)...")
    session.shared().connect(args.accelerator, source="user")
    cmd_status(args)


@_guard
def cmd_stop(args) -> None:
    res = session.shared().stop()
    if res.get("drive"):
        _print_drive(res["drive"], "Guardado en Drive")
    print("Maquina detenida." if res["stopped"] else "No habia una maquina encendida.")


@_guard
def cmd_interrupt(args) -> None:
    session.shared().interrupt()
    print("Ejecucion interrumpida (las variables se conservan).")


@_guard
def cmd_restart(args) -> None:
    session.shared().restart()
    print("Kernel reiniciado: las variables se borraron.")


def _code_of(path: Path) -> str:
    if path.suffix.lower() == notebook.SUFFIX:
        return NOTEBOOK_CELL_SEPARATOR.join(notebook.code_cells(path))
    if not path.is_file():
        raise ColabError(f"No existe el archivo: {path}")
    return path.read_text(encoding="utf-8")


def _print_record(record: dict[str, Any]) -> None:
    for out in record.get("outputs") or []:
        if out["kind"] == "stream":
            print(out["text"], end="")
        elif out["kind"] == "error":
            print("\n".join(out.get("traceback") or [f"{out['ename']}: {out['evalue']}"]))
        elif out["kind"] in ("image", "html"):
            print(f"[{out['kind']}: se ve en la pestaña Colab de la WebUI]")
        else:
            print(out.get("text", ""))
    for key in ("notice", "message"):
        if record.get(key):
            print(record[key])
    print(f"-- {record['status']} · ejecucion {record['id']}")


@_guard
def cmd_run(args) -> None:
    record = session.shared().run(_code_of(Path(args.archivo)), source="user", idle_timeout=args.timeout or None)
    _print_record(record)
    if record["status"] != "ok":
        raise SystemExit(1)


@_guard
def cmd_history(args) -> None:
    for rec in session.list_executions(limit=args.limit):
        first = (rec.get("code") or "").strip().splitlines()[:1]
        print(f"  {rec['id']}  {rec.get('source', '-'):8} {rec.get('status', '-'):8} {first[0][:70] if first else ''}")


@_guard
def cmd_files(args) -> None:
    for item in session.shared().contents().list(args.ruta):
        size = "" if item["type"] == "directory" else f"  {item.get('size') or 0} B"
        print(f"  {'[dir] ' if item['type'] == 'directory' else ''}{item['path']}{size}")


@_guard
def cmd_upload(args) -> None:
    res = session.shared().contents().upload(Path(args.archivo), args.remote)
    print(f"Subido: {res['remote']}")


@_guard
def cmd_download(args) -> None:
    root = settings.workspace_root(workspace_roots(), args.workspace)
    res = session.shared().contents().download(args.remoto, settings.download_dest(root, args.remoto))
    print(f"Guardado en {res['path']}")


def _print_drive(res: dict[str, Any], verb: str) -> None:
    if res.get("skipped"):
        print(f"  No se guardo en Drive: {res['skipped']}")
        return
    for item in res.get("files") or []:
        print(f"  {verb}: {item['path']}" + (f" ({item['status']})" if item.get("status") else ""))
    for item in res.get("errors") or []:
        print(f"  Error en {item['path']}: {item['error']}")


@_guard
def cmd_drive(args) -> None:
    if args.drive_action == "list":
        res = drive.list_saved()
        print(f"  Mi unidad/{res['folder']}")
        hidden = tuple(f"{h}/" for h in res["hidden"])
        for item in (f for f in res["files"] if not f["path"].startswith(hidden)):
            print(f"  {item['path']}  {item['size']} B")
        if not res["files"]:
            print("  (vacia)")
        if res["hidden"]:
            print(f"  Carpetas ocultas en AtlasGeo: {', '.join(res['hidden'])}")
    elif args.drive_action in ("hide", "show"):
        hidden = drive.set_hidden(args.carpeta, args.drive_action == "hide")
        print(f"Carpetas ocultas: {', '.join(hidden) or '(ninguna)'}")
    elif args.drive_action == "save":
        _print_drive(drive.save(session.shared(), args.rutas), "Guardado")
    elif args.drive_action == "load":
        _print_drive(drive.load(session.shared(), args.rutas), "Traido")
    else:
        root = settings.workspace_root(workspace_roots(), args.workspace)
        print(f"Guardado en {drive.download(args.ruta, root)['path']}")


def _exec_ids(args: Any) -> list[str]:
    """--ids, o las ultimas N ejecuciones terminadas (de la mas antigua a la mas reciente)."""
    return args.ids or [r["id"] for r in reversed(session.list_executions(limit=args.ultimas)) if r.get("status") != session.STATUS_RUNNING]


@_guard
def cmd_notebook(args) -> None:
    res = notebook.save_to_drive(_exec_ids(args), args.nombre)
    print(f"Cuaderno {'actualizado' if res['updated'] else 'guardado'} en Drive: {res['drive_path']}")
    print(f"Abrelo en Colab: {res['url']}")


@_guard
def cmd_layer(args) -> None:
    if args.layer_action == "send":
        _print_record(geo.send_layer(session.shared(), args.origen, name=args.name, table=args.table, path=args.path,
                                     where=args.where, schema=args.schema, workspace=args.workspace,
                                     variable=args.variable, sheet=args.sheet, x=args.x, y=args.y, crs=args.crs,
                                     any_path=True))
    elif args.layer_action == "tables":
        for item in geo.db_tables(args.origen, args.name, args.schema):
            print(f"  {item['table']:32} {item['geometry'] or 'sin geometria (DataFrame)'}")
    elif args.layer_action == "list":
        items = geo.spatial_items(session.shared())
        for var in items["variables"]:
            size = f"{var['features']} entidades" if var["kind"] == "vector" else "x".join(map(str, var["size"]))
            print(f"  {var['name']:20} {var['kind']:7} {size:18} {var['crs'] or 'sin CRS'}")
        for item in items["files"]:
            print(f"  {item['path']}  ({item['kind']})")
        if not items["variables"] and not items["files"]:
            print("  (sin capas)")
    else:
        root = settings.workspace_root(workspace_roots(), args.workspace)
        res = geo.fetch(session.shared(), root, remote=args.path, variable=args.variable)
        print(f"Guardado en {res['path']}")
        if args.open:
            opened = asyncio.run(gis_open.ask_daemon(args.open, res["path"]))
            print(f"Error: {opened['error']}" if opened.get("error") else f"Abierto en {opened['program']}")


@_guard
def cmd_report(args) -> None:
    root = settings.workspace_root(workspace_roots(), args.workspace)
    res = report.save([{"exec": i} for i in _exec_ids(args)], root, args.titulo, include_code=not args.no_code)
    print(f"Informe: {res['path']}")


def _param(text: str) -> tuple[str, Any]:
    key, sep, raw = text.partition("=")
    if not sep or not key.strip():
        raise ColabError(f"--param debe ser clave=valor: {text!r}")
    try:
        return key.strip(), json.loads(raw)
    except ValueError:
        return key.strip(), raw


@_guard
def cmd_script(args) -> None:
    if args.script_action == "list":
        saved = scripts.list_saved()
        for item in saved:
            print(f"  {item['script_id']:24} {', '.join(item['params']):30} {item['description']}")
        if not saved:
            print("  (ninguno)")
    elif args.script_action == "save":
        res = scripts.save([{"exec": i} for i in _exec_ids(args)], args.script_id, args.description)
        if res.get("saved") or res.get("unchanged"):
            print(f"Tool {'guardada' if res.get('saved') else 'sin cambios'}: {res['path']}")
            print(f"Parametros: {', '.join(res['params'])}")
        else:
            print(res.get("hint") or res)
    elif args.script_action == "remove":
        res = scripts.remove(args.script_id)
        print(f"Tool quitada: {res['removed']} (codigo archivado en {res['archived']})")
    else:
        record = scripts.run(session.shared(), args.script_id, dict(_param(p) for p in args.param))
        _print_record(record)
        if record["status"] != "ok":
            raise SystemExit(1)
