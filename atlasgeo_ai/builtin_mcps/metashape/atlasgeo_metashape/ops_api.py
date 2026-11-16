"""Acceso a TODA la API de Metashape: llamar un metodo o leer/escribir una propiedad por ruta, codigo libre y
el catalogo de clases/metodos (introspeccion de la version instalada)."""

from __future__ import annotations

import contextlib
import inspect
import io
import re
import traceback
from typing import Any, Dict, List

from .context import Context, OpError
from .dispatch import op
from .serialize import resolve_target, resolve_value, to_json

_SIG = re.compile(r"^\s*([A-Za-z_]\w*)\((.*)\)\s*$")
_ARG = re.compile(r":arg (\w+): (.*)")
_TYPE = re.compile(r":type (\w+): (.*)")
_RTYPE = re.compile(r":rtype: (.*)")
_PROP_TYPE = re.compile(r"^:type: (.*)$", re.M)
_MAX_OUTPUT = 20000


@op("call", writes=True)
def call(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """`target`.`method`(*args, **kwargs); si `method` es una propiedad: la lee, o la escribe con `value`."""
    M = ctx.M
    target = resolve_target(ctx, p.get("target") or "chunk")
    name = p.get("method") or ""
    if not name or name.startswith("_") or not hasattr(target, name):
        raise OpError(f"'{type(target).__name__}' no tiene el miembro '{name}' (usa search_metashape_api).")
    member = getattr(target, name)
    if callable(member) and not inspect.isclass(member):
        args = resolve_value(M, list(p.get("args") or []))
        kwargs = resolve_value(M, dict(p.get("kwargs") or {}))
        if p.get("progress", True) and "progress" not in kwargs and "[progress]" in (member.__doc__ or ""):
            kwargs["progress"] = ctx.callback(name, 0, 100)
        result = member(*args, **kwargs)
        return {"target": p.get("target") or "chunk", "method": name, "result": to_json(result)}
    if "value" in p:
        setattr(target, name, resolve_value(M, p["value"]))
        return {"target": p.get("target") or "chunk", "property": name, "value": to_json(getattr(target, name))}
    ctx.dirty = False
    return {"target": p.get("target") or "chunk", "property": name, "value": to_json(member, depth=3)}


@op("run_code", writes=True)
def run_code(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Ejecuta Python dentro de Metashape. Disponibles: Metashape, doc, chunk, progress(pct) y `result`."""
    code = p.get("code") or ""
    if not code.strip():
        raise OpError("code vacio.")
    ns: Dict[str, Any] = {"Metashape": ctx.M, "doc": ctx.doc, "chunk": ctx.chunk(required=False),
                          "progress": ctx.callback("codigo", 0, 100), "result": None}
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            exec(compile(code, "<atlasgeo>", "exec"), ns)  # noqa: S102 - tool de ultimo recurso, aprobada por el usuario
    except Exception as exc:  # noqa: BLE001 - se devuelve lo impreso hasta el error (sirve para depurar)
        line = traceback.extract_tb(exc.__traceback__)[-1].lineno
        printed = buf.getvalue()[-_MAX_OUTPUT // 4:]
        raise OpError(f"{type(exc).__name__}: {exc} (linea {line} del codigo)"
                      + (f"\n--- salida antes del error ---\n{printed}" if printed else "")) from exc
    text = buf.getvalue()
    return {"stdout": text[-_MAX_OUTPUT:], "truncated": len(text) > _MAX_OUTPUT, "result": to_json(ns.get("result"), 3)}


# ---- catalogo -----------------------------------------------------------------------------------------------
def _parse_doc(doc: str) -> Dict[str, Any]:
    lines = (doc or "").strip().splitlines()
    entry: Dict[str, Any] = {}
    if lines and _SIG.match(lines[0]):
        entry["signature"] = lines[0].strip()
        lines = lines[1:]
    text = "\n".join(lines)
    summary = next((ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith(":")), "")
    entry["summary"] = summary
    types = dict(_TYPE.findall(text))
    args = [{"name": n, "description": d.strip(), "type": types.get(n)} for n, d in _ARG.findall(text)]
    if args:
        entry["args"] = args
    rtype = _RTYPE.search(text)
    if rtype:
        entry["returns"] = rtype.group(1).strip()
    ptype = _PROP_TYPE.search(text)
    if ptype and "signature" not in entry:
        entry["type"] = ptype.group(1).strip()
    return entry


def _members(cls: Any, prefix: str, out: List[Dict[str, Any]], depth: int = 0) -> None:
    for name in dir(cls):
        if name.startswith("_"):
            continue
        try:
            value = getattr(cls, name)
        except Exception:  # noqa: BLE001
            continue
        full = f"{prefix}.{name}"
        if inspect.isclass(value):
            if depth < 2 and getattr(value, "__module__", "") == getattr(cls, "__module__", None):
                out.append({"name": full, "kind": "class", **_parse_doc(value.__doc__ or "")})
                _members(value, full, out, depth + 1)
            continue
        kind = "method" if callable(value) else ("property" if isinstance(value, property) or
                                                 type(value).__name__ in ("property", "getset_descriptor")
                                                 else "constant")
        entry = {"name": full, "kind": kind, **_parse_doc(getattr(value, "__doc__", "") or "")}
        if kind == "constant":
            entry["summary"] = entry.get("summary") or str(value)[:120]
        out.append(entry)


@op("introspect")
def introspect(ctx: Context, p: Dict[str, Any]) -> Dict[str, Any]:
    """Catalogo de la API instalada: clases, metodos (firma + argumentos), propiedades y enums."""
    M = ctx.M
    entries: List[Dict[str, Any]] = []
    for name in sorted(dir(M)):
        if name.startswith("_"):
            continue
        value = getattr(M, name)
        if inspect.isclass(value):
            entries.append({"name": name, "kind": "class", **_parse_doc(value.__doc__ or "")})
            _members(value, name, entries)
        elif callable(value):
            entries.append({"name": name, "kind": "function", **_parse_doc(value.__doc__ or "")})
        else:
            entries.append({"name": name, "kind": "constant", "summary": f"{type(value).__name__} {value}"[:120]})
    return {"version": getattr(M.app, "version", None), "count": len(entries), "entries": entries}
