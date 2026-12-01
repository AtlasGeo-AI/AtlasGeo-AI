# ==============================================================================
# SCRIPT_ID: tools_internal_call
# DESCRIPTION: Canal interno gateway -> servidores MCP: el gateway firma el codigo que envia por su cuenta
#   (validate_script, run_generated_script) con HMAC-SHA256 y una clave que solo conocen el gateway y los
#   servidores que lanza (variable de entorno heredada; el LLM no la ve). Asi un servidor distingue una llamada
#   del gateway de una del LLM que escribe "gateway:" en `reason`.
# INPUTS: {"code": "str codigo firmado", "reason": "str gateway:<firma>: <texto>"}
# OUTPUTS: {"sign": "str reason firmado", "check": "str signed|bad_signature|legacy|not_internal"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import hashlib
import hmac
import os
import secrets

KEY_ENV = "ATLASGEO_INTERNAL_KEY"
PREFIX = "gateway:"
SIGNED, BAD_SIGNATURE, LEGACY, NOT_INTERNAL = "signed", "bad_signature", "legacy", "not_internal"


def ensure_key() -> None:
    """Crea la clave en el entorno del gateway (los servidores que lance despues la heredan)."""
    os.environ.setdefault(KEY_ENV, secrets.token_hex(32))


def signature(code: str, key: str) -> str:
    """HMAC-SHA256(key, sha256(code))."""
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    return hmac.new(key.encode("utf-8"), digest.encode("ascii"), hashlib.sha256).hexdigest()


def sign(code: str, text: str) -> str:
    """`reason` firmado para una llamada interna: `gateway:<firma>: <texto>` (sin clave, el prefijo legado)."""
    key = os.environ.get(KEY_ENV, "").strip()
    return f"{PREFIX}{signature(code, key)}: {text}" if key else f"{PREFIX} {text}"


def check(code: str, reason: str) -> str:
    """signed = firma valida; bad_signature = dice venir del gateway pero la firma no vale; legacy = prefijo sin
    firma y el servidor no tiene clave (gateway antiguo); not_internal = llamada normal."""
    text = (reason or "").strip()
    if not text.lower().startswith(PREFIX):
        return NOT_INTERNAL
    key = os.environ.get(KEY_ENV, "").strip()
    if not key:
        return LEGACY
    parts = text.split(":", 2)
    valid = len(parts) >= 2 and hmac.compare_digest(parts[1].strip().lower(), signature(code, key))
    return SIGNED if valid else BAD_SIGNATURE
