"""Cifrado de los secretos que AtlasGeo guarda en disco (contraseñas de PostGIS, tokens de Supabase y de MCP remotos).

En Windows se usa DPAPI (`CryptProtectData`): solo la misma cuenta de Windows, en el mismo equipo, puede descifrarlos;
copiar `atlasgeo_config.json` a otro equipo u otro usuario no revela nada. Fuera de Windows el valor se guarda tal cual
(el archivo ya queda con permisos solo del dueño). Un valor cifrado lleva el prefijo ``dpapi:``; los valores sin prefijo
(archivos anteriores) se leen igual y se cifran la proxima vez que se guarda la configuracion.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from typing import Any

PREFIX = "dpapi:"
_DESCRIPTION = "AtlasGeo AI"
# Claves cuyo valor es un secreto dentro de las secciones con credenciales.
SECRET_KEY_RE = re.compile(r"token|key|secret|passw|auth|bearer|credential", re.IGNORECASE)
# Referencias a variables de entorno: guardan el NOMBRE de la variable, no el secreto.
_ENV_REFERENCE_SUFFIX = "_env"

_log = logging.getLogger(__name__)


def available() -> bool:
    return os.name == "nt"


def _blob(data: bytes) -> Any:
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    return DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf, DataBlob


def _call(protect: bool, data: bytes) -> bytes:
    import ctypes

    blob_in, _keepalive, data_blob = _blob(data)
    blob_out = data_blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), _DESCRIPTION, None, None, None, 0,
                                      ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"DPAPI fallo (codigo {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect(value: str) -> str:
    """Valor listo para guardar en disco: cifrado con DPAPI en Windows (prefijo ``dpapi:``), igual fuera de Windows."""
    if not value or value.startswith(PREFIX) or not available():
        return value
    try:
        return PREFIX + base64.b64encode(_call(True, value.encode("utf-8"))).decode("ascii")
    except OSError:
        _log.warning("No se pudo cifrar un secreto con DPAPI: se guarda sin cifrar", exc_info=True)
        return value


def unprotect(value: str) -> str:
    """Valor en claro de lo que se leyo del disco (los valores sin prefijo se devuelven tal cual)."""
    if not isinstance(value, str) or not value.startswith(PREFIX):
        return value
    if not available():
        _log.warning("Hay un secreto cifrado con DPAPI y este sistema no es Windows: vuelve a introducirlo")
        return ""
    try:
        return _call(False, base64.b64decode(value[len(PREFIX):])).decode("utf-8")
    except (OSError, ValueError):
        _log.warning("No se pudo descifrar un secreto (¿otra cuenta de Windows u otro equipo?): vuelve a "
                     "introducirlo", exc_info=True)
        return ""


def _is_secret_key(key: Any) -> bool:
    name = str(key)
    return bool(SECRET_KEY_RE.search(name)) and not name.lower().endswith(_ENV_REFERENCE_SUFFIX)


def transform(value: Any, fn: Any) -> Any:
    """Copia de `value` aplicando `fn` (protect/unprotect) a los textos cuya clave parece un secreto."""
    if isinstance(value, dict):
        return {k: (fn(v) if isinstance(v, str) and _is_secret_key(k) else transform(v, fn)) for k, v in value.items()}
    if isinstance(value, list):
        return [transform(v, fn) for v in value]
    return value
