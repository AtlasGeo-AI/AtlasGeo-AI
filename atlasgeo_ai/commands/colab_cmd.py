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

import functools
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine import auth, notebook, runtimes, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError

DOWNLOAD_SUBDIR = ("outputs", "colab")
NOTEBOOK_SUBDIR = ("notebooks",)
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


def _workspace_root(name: str) -> Path:
    from atlasgeo_ai.gateway.pathguard import workspace_roots

    root = workspace_roots().get(name)
    if root is None:
        raise ColabError(f"Workspace no registrado o inactivo: {name!r} (`atlasgeo workspace list`).")
    return root


def _show_status(st: dict[str, Any]) -> None:
    s = st.get("session") or session.shared().status()
    cfg = settings.read_settings()
    print(f"  sesion de Google   : {'si' if st['logged_in'] else 'no'}{(' (' + st['account'] + ')') if st['account'] else ''}")
    print(f"  proyecto de cuota  : {st['project'] or '-'}")
    print(f"  maquina            : {s['accelerator'] if s['connected'] else 'ninguna'}")
    if s["connected"]:
        print(f"  apagado automatico : en {s['shutdown_in_s'] // 60} min sin uso")
    print(f"  inactividad maxima : {cfg['idle_minutes']} min · GPU/TPU para el LLM: {'si' if cfg['llm_accelerators'] else 'no'}")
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
    dest = _workspace_root(args.workspace).joinpath(*DOWNLOAD_SUBDIR, Path(args.remoto.replace("\\", "/")).name)
    res = session.shared().contents().download(args.remoto, dest)
    print(f"Guardado en {res['path']}")


@_guard
def cmd_notebook(args) -> None:
    ids = args.ids or [r["id"] for r in reversed(session.list_executions(limit=args.ultimas)) if r.get("status") != "running"]
    if args.drive:
        print(f"Abrelo en Colab: {notebook.open_in_colab(ids, args.nombre)['url']}")
        return
    if not args.workspace:
        raise ColabError("Indica --workspace (o --drive para abrirlo en Colab).")
    dest = _workspace_root(args.workspace).joinpath(*NOTEBOOK_SUBDIR, Path(args.nombre).name)
    print(f"Cuaderno guardado: {notebook.save(ids, dest)['path']}")
