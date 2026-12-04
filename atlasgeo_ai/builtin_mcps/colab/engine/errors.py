# ==============================================================================
# SCRIPT_ID: colab_errors
# DESCRIPTION: Error de Colab con un mensaje accionable (y el codigo HTTP cuando viene de Google) y lectura comun de
#   las respuestas de las APIs de Google: su JSON y la traduccion de sus errores a lo que el usuario tiene que hacer.
# INPUTS: {"resp": "respuesta HTTP de una API de Google", "project": "proyecto de cuota"}
# OUTPUTS: {"ColabError": "mensaje para el usuario y el LLM"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================
"""Errores de Colab con un mensaje accionable para el usuario (y el LLM)."""

from __future__ import annotations

from typing import Any

HTTP_UNAUTHORIZED = 401
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
HTTP_PRECONDITION_FAILED = 412
HTTP_TOO_MANY_REQUESTS = 429
QUOTA_REASONS = ("RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED")
DETAIL_CHARS = 300

# Donde hace el usuario cada paso (los mensajes lo nombran tal como se ve en la WebUI y en la CLI).
LOGIN_HINT = "WebUI: Sistema > Configuracion > Colab > Conectar con Google, o `atlasgeo colab login`"
ENABLE_API_HINT = "WebUI: Sistema > Configuracion > Colab > Habilitar APIs, o `atlasgeo colab enable-api`"


class ColabError(RuntimeError):
    """Fallo de Colab que se muestra tal cual: el mensaje dice que hacer. `status`: codigo HTTP de Google, si lo hubo."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def google_json(resp: Any) -> dict[str, Any]:
    """Cuerpo JSON de una respuesta ({} si no es JSON o no es un objeto)."""
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def raise_for_google(resp: Any, project: str) -> dict[str, Any]:
    """Cuerpo JSON de una respuesta correcta; si Google respondio con error, ColabError con el paso a seguir."""
    body = google_json(resp)
    if not resp.ok:
        raise ColabError(explain_google_error(resp.status_code, body, project), status=resp.status_code)
    return body


def google_error_reason(body: Any) -> tuple[str, str]:
    """(reason, message) de una respuesta de error de una API de Google (`{"error": {...}}`)."""
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return "", str(body or "")[:DETAIL_CHARS]
    reason = next((str(d["reason"]) for d in err.get("details") or [] if isinstance(d, dict) and d.get("reason")), "")
    return reason or str(err.get("status") or ""), str(err.get("message") or "")


def explain_google_error(status: int, body: Any, project: str) -> str:
    """Traduce un error de las APIs de Google a lo que el usuario tiene que hacer."""
    reason, message = google_error_reason(body)
    if reason == "SERVICE_DISABLED":
        return f"La API de Colab no esta habilitada en el proyecto '{project}'. Habilitala ({ENABLE_API_HINT})."
    if reason == "USER_BLOCKED_BY_ADMIN":
        return ("Tu cuenta de Google pertenece a una organizacion que bloquea Google Cloud. Inicia sesion en Colab "
                "con la cuenta duena del proyecto (la misma de Earth Engine).")
    if status == HTTP_UNAUTHORIZED:
        return f"La sesion de Google de Colab caduco o fue revocada: vuelve a iniciar sesion ({LOGIN_HINT})."
    if status in (HTTP_PRECONDITION_FAILED, HTTP_TOO_MANY_REQUESTS) or reason in QUOTA_REASONS:
        return ("Google no asigno la maquina: se agoto tu cuota gratuita de Colab o el acelerador no esta "
                f"disponible ahora. Prueba con CPU o mas tarde. ({message[:200]})")
    if status == HTTP_FORBIDDEN and "quota project" in message.lower():
        return "Falta el proyecto de cuota: indica el proyecto de Google Cloud (el de Earth Engine) en la configuracion de Colab."
    return f"Google respondio {status}: {message[:DETAIL_CHARS] or reason or 'sin detalle'}"
