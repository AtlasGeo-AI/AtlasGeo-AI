# ==============================================================================
# SCRIPT_ID: colab_runtimes
# DESCRIPTION: Cliente de la API REST publica de Colab (colaboratory.googleapis.com/v1beta): maquinas que la cuenta
#   puede usar (runtimespecs), suscripcion, crear / consultar / borrar una maquina (runtime). Crear devuelve una
#   operacion; se espera a que termine y se lee su connectionInfo (url del servidor Jupyter + token de 1 h).
#   Es el UNICO modulo que habla con esa API (v1beta): si Google la cambia, el arreglo queda aqui.
# INPUTS: {"session": "AuthorizedSession con x-goog-user-project", "accelerator": "CPU | T4 | V5E1 | ..."}
# OUTPUTS: {"dict": "runtime {name, runtimeSpec, connectionInfo{url, token, expireTime}}"}
# DEPENDENCIES: [google-auth, requests]
# EPSG_TARGET: n/a
# ==============================================================================
"""Maquinas (runtimes) de Colab por la API publica oficial."""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, explain_google_error

API_URL = "https://colaboratory.googleapis.com/v1beta"
OPERATIONS_URL = "https://colaboratory.googleapis.com/v1"
HTTP_TIMEOUT_S = 120
CREATE_WAIT_S = 300.0
POLL_S = 3.0
CPU = "CPU"
DEFAULT_SHAPE = "SHAPE_STANDARD"
# Acelerador de la API -> variante. "CPU" es el nombre que ve el usuario para accelerator=NONE.
_TPU_PREFIX = "V"
_RFC3339 = re.compile(r"^(?P<base>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?P<frac>\.\d+)?Z$")


def variant_of(accelerator: str) -> str:
    acc = accelerator.upper()
    if acc in (CPU, "NONE"):
        return "VARIANT_CPU"
    return "VARIANT_TPU" if acc.startswith(_TPU_PREFIX) else "VARIANT_GPU"


def spec_for(accelerator: str, shape: str = DEFAULT_SHAPE) -> dict[str, str]:
    """runtimeSpec de la API para un acelerador dado por el usuario (CPU, T4, L4, A100, V5E1...)."""
    acc = (accelerator or CPU).strip().upper()
    return {"variant": variant_of(acc), "accelerator": "NONE" if acc == CPU else acc, "shape": shape}


def label_of(spec: dict[str, Any]) -> str:
    acc = str(spec.get("accelerator") or "NONE").upper()
    return CPU if acc == "NONE" else acc


def is_accelerated(accelerator: str) -> bool:
    return (accelerator or CPU).strip().upper() not in (CPU, "NONE")


def seconds_left(runtime: dict[str, Any], now: datetime | None = None) -> float:
    """Segundos de vida que le quedan al token de la maquina (0 si no se sabe o ya caduco)."""
    expire = str((runtime.get("connectionInfo") or {}).get("expireTime") or "")
    # Google devuelve nanosegundos (RFC 3339): se recortan a microsegundos para fromisoformat.
    match = _RFC3339.match(expire)
    if not match:
        return 0.0
    try:
        moment = datetime.fromisoformat(f"{match['base']}{(match['frac'] or '')[:7]}+00:00")
    except ValueError:
        return 0.0
    return max(0.0, (moment - (now or datetime.now(timezone.utc))).total_seconds())


class Runtimes:
    """Llamadas a la API de runtimes con una sesion autenticada (con proyecto de cuota)."""

    def __init__(self, session: Any, project: str, sleep: Callable[[float], None] = time.sleep) -> None:
        self._session = session
        self._project = project
        self._sleep = sleep

    def _call(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        resp = self._session.request(method, url, timeout=HTTP_TIMEOUT_S, **kwargs)
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not resp.ok:
            raise ColabError(explain_google_error(resp.status_code, body, self._project))
        return body if isinstance(body, dict) else {}

    def specs(self) -> list[dict[str, Any]]:
        """Maquinas del catalogo; `eligible` marca las que esta cuenta puede usar ahora."""
        body = self._call("GET", f"{API_URL}/runtimespecs")
        out = []
        for item in body.get("runtimeSpecs") or []:
            key = item.get("key") or {}
            out.append({"accelerator": label_of(key), "variant": key.get("variant"), "shape": key.get("shape"),
                        "eligible": bool(item.get("eligible"))})
        return out

    def eligible(self) -> list[str]:
        """Aceleradores que la cuenta puede usar en forma estandar (p. ej. CPU, T4, V5E1 en la cuenta gratuita)."""
        return [s["accelerator"] for s in self.specs() if s["eligible"] and s["shape"] == DEFAULT_SHAPE]

    def subscription(self) -> dict[str, Any]:
        return self._call("GET", f"{API_URL}/subscription")

    def list(self) -> list[dict[str, Any]]:
        return list(self._call("GET", f"{API_URL}/runtimes").get("runtimes") or [])

    def get(self, name: str) -> dict[str, Any]:
        return self._call("GET", f"{API_URL}/{name}")

    def delete(self, name: str) -> None:
        self._call("DELETE", f"{API_URL}/{name}")

    def create(self, accelerator: str = CPU, wait_s: float = CREATE_WAIT_S) -> dict[str, Any]:
        """Crea la maquina y espera su connectionInfo. Devuelve el runtime completo."""
        op = self._call("POST", f"{API_URL}/runtimes", json={"runtimeSpec": spec_for(accelerator)})
        name = str((op.get("metadata") or {}).get("runtime") or (op.get("response") or {}).get("name") or "")
        deadline = time.monotonic() + wait_s
        while not op.get("done") and op.get("name") and time.monotonic() < deadline:
            self._sleep(POLL_S)
            op = self._call("GET", f"{OPERATIONS_URL}/{op['name']}")
        if op.get("error"):
            raise ColabError(f"Google no pudo crear la maquina: {(op['error'] or {}).get('message', op['error'])}")
        runtime = op.get("response") if isinstance(op.get("response"), dict) else {}
        name = str(runtime.get("name") or name)
        if not name:
            raise ColabError("Google no devolvio el nombre de la maquina creada.")
        if not (runtime.get("connectionInfo") or {}).get("url"):
            runtime = self.get(name)
        if not (runtime.get("connectionInfo") or {}).get("url"):
            raise ColabError(f"La maquina {name} no estuvo lista en {int(wait_s)} s; intenta de nuevo.")
        return runtime
