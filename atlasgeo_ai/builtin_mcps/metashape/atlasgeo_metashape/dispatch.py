"""Registro de operaciones y ejecucion de un pedido JSON.

Pedido: {"op", "params", "project", "chunk", "job_dir"}. Respuesta: {"ok": true, "result"} o
{"ok": false, "error", "traceback"?}. Lo usan igual el puente en vivo (bridge_main) y el modo headless (entry).
"""

from __future__ import annotations

import os
import traceback
from typing import Any, Callable, Dict, NamedTuple

from .context import Cancelled, Context, OpError


class Op(NamedTuple):
    fn: Callable[[Context, Dict[str, Any]], Any]
    writes: bool     # modifica el proyecto: se abre en escritura y se guarda al terminar
    opens: bool      # la operacion abre/crea el documento ella misma (no se abre `project` antes)


OPS: Dict[str, Op] = {}


def op(name: str, writes: bool = False, opens: bool = False):
    def deco(fn):
        OPS[name] = Op(fn, writes, opens)
        return fn
    return deco


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def open_document(doc: Any, path: str, read_only: bool) -> None:
    """Abre un proyecto. En solo lectura se ignora su bloqueo: no se escribira nada, y asi otra sesion que lo tenga
    abierto (tu ventana, otro Metashape de AtlasGeo) no hace fallar la apertura ni muestra el aviso de bloqueo."""
    doc.open(path, read_only=read_only, ignore_lock=read_only)


def prepare_document(doc: Any, req: Dict[str, Any], live: bool) -> None:
    """Abre `project` en `doc` si hace falta. En vivo nunca cambia el proyecto de tu ventana por su cuenta."""
    entry = OPS[req["op"]]
    project = req.get("project") or ""
    if entry.opens or not project:
        return
    if _same(getattr(doc, "path", ""), project):
        return
    if live:
        raise OpError(f"Tu Metashape tiene abierto '{getattr(doc, 'path', '') or 'un proyecto sin guardar'}', no "
                      f"'{project}'. Abrelo con metashape_open_project o usa target='headless'.")
    if not os.path.isfile(project):
        raise OpError(f"No existe el proyecto {project}.")
    open_document(doc, project, read_only=not entry.writes)


def run(M: Any, doc: Any, req: Dict[str, Any], live: bool, **ctx_kw: Any) -> Dict[str, Any]:
    from . import ops_api, ops_batch, ops_multispectral, ops_project, ops_quality, ops_stages, ops_tools  # noqa: F401 - registran OPS

    name = req.get("op")
    if name not in OPS:
        return {"ok": False, "error": f"Operacion desconocida '{name}'. Validas: {sorted(OPS)}"}
    ctx = Context(M, doc, live, chunk_sel=req.get("chunk"), job_dir=req.get("job_dir"), **ctx_kw)
    try:
        prepare_document(doc, req, live)
        result = OPS[name].fn(ctx, dict(req.get("params") or {}))
        if OPS[name].writes and not OPS[name].opens and ctx.dirty:
            ctx.save()
        if ctx.job_dir is not None and ctx.data["state"] == "running":
            ctx.finish(result if isinstance(result, dict) else {"result": result})
        return {"ok": True, "result": result}
    except Cancelled as exc:
        ctx.fail(str(exc), state="cancelled")
        return {"ok": False, "error": str(exc), "cancelled": True}
    except OpError as exc:
        ctx.fail(str(exc))
        return {"ok": False, "error": str(exc)}
    except BaseException as exc:  # noqa: BLE001 - nada debe tumbar el puente ni dejar el job "running"
        msg = f"{type(exc).__name__}: {exc}"
        ctx.fail(msg)
        return {"ok": False, "error": msg, "traceback": traceback.format_exc()[-3000:]}
