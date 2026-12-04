"""Errores de Colab con un mensaje accionable para el usuario (y el LLM)."""

from __future__ import annotations

from typing import Any


class ColabError(RuntimeError):
    """Fallo de Colab que se muestra tal cual: el mensaje dice que hacer."""


def google_error_reason(body: Any) -> tuple[str, str]:
    """(reason, message) de una respuesta de error de una API de Google (`{"error": {...}}`)."""
    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return "", str(body or "")[:300]
    reason = ""
    for detail in err.get("details") or []:
        if isinstance(detail, dict) and detail.get("reason"):
            reason = str(detail["reason"])
            break
    return reason or str(err.get("status") or ""), str(err.get("message") or "")


def explain_google_error(status: int, body: Any, project: str) -> str:
    """Traduce un error de las APIs de Google a lo que el usuario tiene que hacer."""
    reason, message = google_error_reason(body)
    if reason == "SERVICE_DISABLED":
        return (f"La API de Colab no esta habilitada en el proyecto '{project}'. Habilitala desde la WebUI "
                "(Sistema > Configuracion > Colab > Habilitar API) o con `atlasgeo colab enable-api`.")
    if reason == "USER_BLOCKED_BY_ADMIN":
        return ("Tu cuenta de Google pertenece a una organizacion que bloquea Google Cloud. Inicia sesion en Colab "
                "con la cuenta duena del proyecto (la misma de Earth Engine).")
    if status == 401:
        return "La sesion de Google de Colab caduco o fue revocada: vuelve a iniciar sesion."
    if status == 412 or reason in ("RESOURCE_EXHAUSTED", "QUOTA_EXCEEDED") or status == 429:
        return ("Google no asigno la maquina: se agoto tu cuota gratuita de Colab o el acelerador no esta "
                f"disponible ahora. Prueba con CPU o mas tarde. ({message[:200]})")
    if status == 403 and "quota project" in message.lower():
        return "Falta el proyecto de cuota: indica el proyecto de Google Cloud (el de Earth Engine) en la configuracion de Colab."
    return f"Google respondio {status}: {message[:300] or reason or 'sin detalle'}"
