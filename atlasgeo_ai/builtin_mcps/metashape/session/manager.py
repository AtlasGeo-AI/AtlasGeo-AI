"""Sesion de Metashape y punto unico para ejecutar operaciones (`call`).

Destinos (`target`):
- **live**: tu Metashape con AtlasGeo Bridge (lo que se hace se ve en tu ventana). Si no hay ninguno abierto,
  AtlasGeo abre uno (instala o actualiza el puente si hace falta). Tu ventana nunca se cierra ni se mata.
- **headless**: un Metashape invisible por pedido; no toca tu ventana.
- **auto** (por defecto): tu ventana si el puente esta conectado; si no, headless.
"""

from __future__ import annotations

import atexit
import logging
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.desktop_bridge.session import (
    MODE_CONNECTED,
    MODE_LAUNCHED,
    MODE_NONE,
    REPLY_CLOSED,
    REPLY_OK,
    BridgeSession,
)
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.jsonio import read_json, write_json
from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.builtin_mcps.metashape.session import bridge, headless
from atlasgeo_ai.paths import publish_layout

log = logging.getLogger(__name__)

__all__ = ["MODE_CONNECTED", "MODE_LAUNCHED", "MODE_NONE", "SESSION", "Session", "call", "payload", "resolve_target"]

TARGETS = ("auto", "live", "headless")
PROCS = ("metashape.exe",)
CLOSED_MSG = "La ventana de Metashape se cerro durante el pedido."
STARTUP_TIMEOUT_S = 180.0
RUN_LOCK = threading.Lock()    # un pedido a la ventana a la vez (un solo hilo de GUI)


class Session(BridgeSession):
    program = "Metashape"
    server = "metashape"
    window_procs = PROCS
    busy_procs = PROCS
    out_suffix = protocol.OUT_SUFFIX
    owned_needs_heartbeat = True

    def bridge_dir(self) -> Path:
        return bridge.bridge_dir()

    def state(self) -> dict[str, Any]:
        return bridge.state()

    def helper_pids(self) -> set[int]:
        return set(headless.OWN_PIDS)   # los Metashape invisibles de los pedidos headless no son una ventana

    def _occupied_error(self, st: dict[str, Any], others: list[dict[str, Any]]) -> str:
        pids = ", ".join(f"PID {o['pid']}" for o in others)
        if st["state"] == "stale":
            return (f"Tu Metashape ({pids}) tiene AtlasGeo Bridge pero no responde desde hace {st.get('age_s')} s: "
                    "probablemente esta ocupado. Espera a que termine o usa target='headless'.")
        hint = bridge.status(install.scripts_dir()).get("bridge_hint") or \
            "Conectalo desde el menu 'AtlasGeo-AI > Conectar' de Metashape."
        return f"Hay un Metashape abierto sin AtlasGeo Bridge conectado ({pids}). {hint} O usa target='headless'."

    def _ensure_bridge(self) -> str | None:
        scripts = install.scripts_dir()
        st = bridge.status(scripts)
        if st["bridge_installed"] and st.get("bridge_current"):
            return None
        res = bridge.install(scripts)
        if not res.get("ok"):
            return res["error"]
        self.notice = (f"Se instalo AtlasGeo Bridge en {scripts}: desde ahora tu Metashape tambien queda conectado "
                       "cuando lo abras tu (menu 'AtlasGeo-AI' para desconectar).")
        return None

    def _launch(self, startup_timeout: float = STARTUP_TIMEOUT_S) -> str | None:
        exe = install.find_exe()
        if exe is None:
            return install.SETUP_HELP
        err = self._ensure_bridge()
        if err:
            return err
        env = {k: v for k, v in os.environ.items() if k != protocol.ENV_HEADLESS}
        env.update({protocol.ENV_BRIDGE_DIR: str(self.bridge_dir()), protocol.ENV_OWNER: protocol.OWNER_ATLASGEO,
                    protocol.ENV_PATHS_MANIFEST: str(publish_layout())})
        return self._spawn([str(exe)], env, startup_timeout)

    # ---- pedidos ------------------------------------------------------------------------------------------
    def submit(self, payload: dict[str, Any], gui: bool = False) -> Path:
        box = self.prepare_box()
        rid = (protocol.GUI_PREFIX if gui else "req_") + uuid.uuid4().hex[:10]
        write_json(box / (rid + protocol.REQ_SUFFIX), payload)
        return box / rid

    def request(self, payload: dict[str, Any], timeout: float, gui: bool = False) -> dict[str, Any]:
        base = self.submit(payload, gui)
        out = base.with_name(base.name + protocol.OUT_SUFFIX)
        reply = self.wait_reply(out, timeout)
        if reply == REPLY_OK:
            data = read_json(out)
            out.unlink(missing_ok=True)
            return data if isinstance(data, dict) else {"ok": False, "error": "respuesta ilegible del puente"}
        if reply == REPLY_CLOSED:
            base.with_name(base.name + protocol.REQ_SUFFIX).unlink(missing_ok=True)
            return {"ok": False, "error": CLOSED_MSG}
        base.with_name(base.name + protocol.CANCEL_SUFFIX).write_text("", encoding="utf-8")
        return {"ok": False, "error": (f"Metashape sigue ocupado tras {timeout:.0f}s. Tu ventana no se cerro; el "
                                       "resultado se descartara al terminar. Para trabajos largos usa un job.")}


SESSION = Session()
atexit.register(SESSION.stop)


def resolve_target(target: str) -> tuple[str | None, str | None]:
    """'live' | 'headless' segun lo pedido y lo que hay abierto, o (None, error)."""
    if target not in TARGETS:
        return None, f"target debe ser uno de {TARGETS}."
    if target == "auto":
        return ("live" if SESSION.mode() != MODE_NONE else "headless"), None
    return target, None


def payload(op: str, params: dict[str, Any] | None = None, project: str | None = None,
            chunk: Any = None) -> dict[str, Any]:
    return {"op": op, "params": params or {}, "project": project or None, "chunk": chunk}


def call(op: str, params: dict[str, Any] | None = None, *, project: str | None = None, chunk: Any = None,
         target: str = "auto", timeout: float = 600.0, gui: bool = False) -> dict[str, Any]:
    """Ejecuta una operacion del runtime y devuelve su `result` (dict) o {"error": ...}."""
    where, err = resolve_target(target)
    if err:
        return {"error": err}
    body = payload(op, params, project, chunk)
    if where == "headless":
        res = headless.run(body, timeout)
    else:
        with RUN_LOCK:
            err = SESSION.ensure(launch=True)
            if err:
                return {"error": err}
            res = SESSION.request(body, timeout, gui=gui)
    if not res.get("ok"):
        out = {"error": res.get("error") or "fallo sin mensaje", "target": where}
        if res.get("traceback"):
            out["traceback"] = res["traceback"]
        return out
    result = res.get("result")
    out = result if isinstance(result, dict) else {"result": result}
    out = {**out, "target": where}
    if SESSION.notice:
        out["notice"], SESSION.notice = SESSION.notice, None
    return out
