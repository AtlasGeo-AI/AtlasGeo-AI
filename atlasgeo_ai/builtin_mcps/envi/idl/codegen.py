"""Generacion de codigo IDL: literales seguros (sin inyeccion), entradas/salidas de ENVITask y pedidos para el puente
(sentencias de una linea que la extension ejecuta con EXECUTE)."""

from __future__ import annotations

import math
import re
from typing import Any

NUMERIC = {"byte", "int", "uint", "long", "ulong", "long64", "ulong64", "float", "double", "integer"}
BOOL = {"bool", "boolean"}
STRING = {"string"}
# Tipos de ENVI que se asignan con su nombre en texto (p. ej. INDEX='Normalized Difference Vegetation Index').
STRING_LIKE = {"envispectralindex", "envispectralindexarray", "envisensorname"}
URI_TYPES = {"enviuri", "envivirtualizableuri"}
RASTER_LIKE = {"enviraster", "envivector", "envirasterarray"}
PATH_TYPES = RASTER_LIKE | URI_TYPES | {"enviuriarray"}


def q(value: Any) -> str:
    """Literal de texto IDL entre comillas simples (O'Brien -> 'O''Brien')."""
    text = str(value)
    # Un salto de linea o NUL cortaria el literal IDL y dejaria texto suelto como codigo.
    if any(c in text for c in "\r\n\x00"):
        raise ValueError(f"valor con saltos de linea o caracteres de control no permitido: {text[:60]!r}")
    return "'" + text.replace("'", "''") + "'"


def path_lit(value: Any) -> str:
    """Literal IDL de una ruta, con '/' como separador."""
    return q(str(value).replace("\\", "/"))


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "1b" if value else "0b"
    if isinstance(value, int):
        return f"{value}L"
    if isinstance(value, float):
        if math.isnan(value):
            return "!values.d_nan"
        if math.isinf(value):
            return "!values.d_infinity" if value > 0 else "-!values.d_infinity"
        text = repr(value)
        # Doble en IDL: el exponente se escribe con 'd' (2.3d-05); '2.3e-05d' es un error de sintaxis.
        return text.replace("e", "d") if "e" in text else text + "d"
    return q(value)


def literal(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_scalar(v) for v in value) + "]"
    return _scalar(value)


def norm_type(t: str) -> str:
    return str(t or "").strip().lower()


def _is_array(t: str) -> bool:
    return t.endswith("array")


def open_raster(path: Any) -> str:
    """Un MTL de Landsat se abre como varios rasters (multiespectral, pancromatica, termica...): se toma el
    primero, el multiespectral. Con un archivo de un solo raster el indice no cambia nada."""
    return f"(e.OpenRaster({path_lit(path)}))[0]"


def idl_input(ptype: str, value: Any) -> str | None:
    """Expresion IDL para un parametro de entrada, o None si el tipo no esta soportado."""
    t = norm_type(ptype)
    items = list(value) if isinstance(value, (list, tuple)) else [value]
    if t == "envirasterarray":
        return "[" + ",".join(open_raster(v) for v in items) + "]"
    if t == "enviraster":
        return open_raster(value)
    if t == "envivector":
        return f"e.OpenVector({path_lit(value)})"
    if t == "enviuriarray":
        return "[" + ",".join(path_lit(v) for v in items) + "]"
    if t in URI_TYPES:
        return path_lit(value)
    if t in STRING_LIKE:
        strs = [q(v) for v in items]
        return "[" + ",".join(strs) + "]" if _is_array(t) else strs[0]
    base = t[:-5] if _is_array(t) else t
    if base in NUMERIC | BOOL | STRING:
        if base in STRING:
            strs = [path_lit(v) if ("/" in str(v) or "\\" in str(v)) else q(v) for v in items]
            return "[" + ",".join(strs) + "]" if _is_array(t) else strs[0]
        return literal(value)
    return None


def _raster_line(v: str, name: str) -> str:
    return (f"printf, u, 'OUT'+tab+'{name}'+tab+{v}.URI+tab+"
            f"strtrim(string({v}.NCOLUMNS),2)+'x'+strtrim(string({v}.NROWS),2)+'x'+strtrim(string({v}.NBANDS),2)")


def idl_output_lines(name: str, ptype: str) -> list[str]:
    """Lineas IDL que escriben `OUT<TAB>nombre<TAB>valor` para un parametro de salida."""
    t = norm_type(ptype)
    v = f"t.{name}"
    if t == "enviraster":
        return [f"if obj_valid({v}) then " + _raster_line(v, name)]
    if t == "envirasterarray":
        return [f"if n_elements({v}) gt 0 then for i=0,n_elements({v})-1 do if obj_valid({v}[i]) then "
                + _raster_line(f"{v}[i]", name)]
    if t == "envivector":
        return [f"if obj_valid({v}) then printf, u, 'OUT'+tab+'{name}'+tab+{v}.URI"]
    base = t[:-5] if _is_array(t) else t
    if base in STRING:
        return [f"if n_elements({v}) gt 0 then printf, u, 'OUT'+tab+'{name}'+tab+strjoin(string({v}),',')"]
    if base in NUMERIC | BOOL:
        return [
            f"if n_elements({v}) gt 0 then printf, u, 'OUT'+tab+'{name}'+tab+"
            f"strjoin(strtrim(string({v},format='(G0)'),2),',')"
        ]
    return []


def request_text(body: list[str]) -> str:
    """Pedido para el puente: UNA sentencia IDL por linea, que la extension ejecuta con EXECUTE (ENVI corre en modo
    runtime y no compila .pro). Ya existen `e` (ENVI), `u` (unidad de salida) y `tab`."""
    for line in body:
        if any(c in line for c in "\r\n\x00"):
            raise ValueError("una linea del pedido contiene saltos de linea")
    return "\n".join(body) + "\n"


_BLOCK_OPEN = re.compile(r"\bbegin\s*$", re.IGNORECASE)
_BLOCK_CLOSE = re.compile(r"^\s*end(if|else|for|foreach|while|rep|case|switch)?\b", re.IGNORECASE)


def user_code_lines(code: str) -> list[str]:
    """Codigo libre -> sentencias de una linea: une las continuaciones `$` y quita lineas vacias y comentarios.
    Lanza ValueError si hay un bloque begin/end repartido en varias lineas (EXECUTE ejecuta lineas sueltas)."""
    out: list[str] = []
    pending = ""
    for raw in code.splitlines():
        line = raw.rstrip()
        if line.endswith("$"):
            pending += line[:-1] + " "
            continue
        line = pending + line
        pending = ""
        if not line.strip() or line.strip().startswith(";"):
            continue
        if _BLOCK_OPEN.search(line) or _BLOCK_CLOSE.match(line):
            raise ValueError(
                "ENVI ejecuta cada linea por separado (corre en modo runtime y no compila procedimientos): escribe "
                "cada bloque en UNA linea, p. ej. `if n gt 0 then begin & a = 1 & b = 2 & endif` o "
                "`for i=0,n-1 do printf, u, i`.")
        out.append(line)
    if pending.strip():
        out.append(pending)
    return out
