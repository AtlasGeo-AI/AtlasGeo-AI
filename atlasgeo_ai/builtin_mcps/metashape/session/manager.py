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
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import protocol
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.jsonio import read_json, write_json
from atlasgeo_ai.builtin_mcps.metashape.core import install
from atlasgeo_ai.builtin_mcps.metashape.session import bridge, headless
from atlasgeo_ai.core.procs import kill_popen as kill_tree
from atlasgeo_ai.core.procs import running
from atlasgeo_ai.paths import publish_layout
from atlasgeo_ai.tools.process_control import register_pid

log = logging.getLogger(__name__)

TARGETS = ("auto", "live", "headless")
MODE_CONNECTED = "conectado"   # tu Metashape con AtlasGeo Bridge
MODE_LAUNCHED = "lanzado"      # Metashape abierto por AtlasGeo
MODE_NONE = "ninguno"
PROCS = ("metashape.exe",)
CLOSED_MSG = "La ventana de Metashape se cerro durante el pedido."
STARTUP_TIMEOUT_S = 180.0
_POLL_S = 0.2
_CLOSED_CHECK_S = 10.0
RUN_LOCK = threading.Lock()    # un pedido a la ventana a la vez (un solo hilo de GUI)


class Session:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.notice: str | None = None

    def owned_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _own_pids(self) -> set[int]:
        own = set(headless.OWN_PIDS)
        if self.owned_alive():
            own.add(self.proc.pid)
        return own

    def _bridge_process_alive(self, st: dict[str, Any]) -> bool:
        """El latido es de un Metashape que sigue abierto (no de uno cerrado o matado)."""
        if os.name != "nt":   # sin tasklist: se confia en el latido
            return True
        procs = running(PROCS)
        pid = st.get("pid")
        return any(p["pid"] == pid for p in procs) if isinstance(pid, int) else bool(procs)

    def mode(self) -> str:
        st = bridge.state()
        if st["state"] != "alive":
            return MODE_NONE
        if self.owned_alive():
            return MODE_LAUNCHED
        return MODE_CONNECTED if self._bridge_process_alive(st) else MODE_NONE

    # ---- abrir --------------------------------------------------------------------------------------------
    def ensure(self, launch: bool = True, startup_timeout: float = STARTUP_TIMEOUT_S) -> str | None:
        st = bridge.state()
        if self.owned_alive():
            if st["state"] == "alive":
                return None
            log.warning("el Metashape de AtlasGeo no da latido; se reinicia")
            self.stop()
        elif st["state"] == "alive":
            if self._bridge_process_alive(st):
                return None
            bridge.clear_announce()
            st = {"state": "none"}
        others = running(PROCS, exclude=self._own_pids())
        if others:
            pids = ", ".join(f"PID {o['pid']}" for o in others)
            if st["state"] == "stale":
                return (f"Tu Metashape ({pids}) tiene AtlasGeo Bridge pero no responde desde hace {st.get('age_s')} s: "
                        "probablemente esta ocupado. Espera a que termine o usa target='headless'.")
            hint = bridge.status(install.scripts_dir()).get("bridge_hint") or \
                "Conectalo desde el menu 'AtlasGeo-AI > Conectar' de Metashape."
            return f"Hay un Metashape abierto sin AtlasGeo Bridge conectado ({pids}). {hint} O usa target='headless'."
        if not launch:
            return "No hay un Metashape con AtlasGeo Bridge abierto."
        return self._launch(startup_timeout)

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

    def _launch(self, startup_timeout: float) -> str | None:
        exe = install.find_exe()
        if exe is None:
            return install.SETUP_HELP
        err = self._ensure_bridge()
        if err:
            return err
        bridge.box_dir().mkdir(parents=True, exist_ok=True)
        bridge.clear_announce()
        env = {k: v for k, v in os.environ.items() if k != protocol.ENV_HEADLESS}
        env.update({protocol.ENV_BRIDGE_DIR: str(bridge.bridge_dir()), protocol.ENV_OWNER: protocol.OWNER_ATLASGEO,
                    protocol.ENV_PATHS_MANIFEST: str(publish_layout())})
        log.info("abriendo Metashape (sesion de AtlasGeo)")
        self.proc = subprocess.Popen([str(exe)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        try:
            register_pid("metashape", self.proc.pid, exe.name)
        except Exception:  # noqa: BLE001
            log.warning("no se pudo registrar el PID %s de Metashape", self.proc.pid, exc_info=True)
        t0 = time.time()
        while time.time() - t0 < startup_timeout:
            if bridge.state()["state"] == "alive":
                return None
            if self.proc.poll() is not None:
                self.stop()
                return "Metashape se cerro al arrancar (¿licencia?)."
            time.sleep(0.5)
        self.stop()
        return (f"Metashape no estuvo listo en {startup_timeout:.0f}s (no cargo AtlasGeo Bridge: revisa "
                "`atlasgeo metashape status`).")

    # ---- pedidos ------------------------------------------------------------------------------------------
    def _closed(self) -> bool:
        if self.proc is not None:
            return not self.owned_alive()
        return bridge.state()["state"] != "alive" and not running(PROCS, exclude=set(headless.OWN_PIDS))

    @staticmethod
    def _sweep(box: Path) -> None:
        """Borra el resultado y la marca de pedidos abandonados por timeout que el puente termino despues."""
        for cancel in box.glob("*" + protocol.CANCEL_SUFFIX):
            out = cancel.with_name(cancel.name[: -len(protocol.CANCEL_SUFFIX)] + protocol.OUT_SUFFIX)
            if out.is_file():
                out.unlink(missing_ok=True)
                cancel.unlink(missing_ok=True)

    def submit(self, payload: dict[str, Any], gui: bool = False) -> Path:
        box = bridge.box_dir()
        box.mkdir(parents=True, exist_ok=True)
        self._sweep(box)
        rid = (protocol.GUI_PREFIX if gui else "req_") + uuid.uuid4().hex[:10]
        write_json(box / (rid + protocol.REQ_SUFFIX), payload)
        return box / rid

    def request(self, payload: dict[str, Any], timeout: float, gui: bool = False) -> dict[str, Any]:
        base = self.submit(payload, gui)
        out = base.with_name(base.name + protocol.OUT_SUFFIX)
        t0 = last_check = time.time()
        while time.time() - t0 < timeout:
            if out.is_file():
                data = read_json(out)
                out.unlink(missing_ok=True)
                return data if isinstance(data, dict) else {"ok": False, "error": "respuesta ilegible del puente"}
            now = time.time()
            if now - last_check >= _CLOSED_CHECK_S:
                last_check = now
                if self._closed():
                    base.with_name(base.name + protocol.REQ_SUFFIX).unlink(missing_ok=True)
                    return {"ok": False, "error": CLOSED_MSG}
            time.sleep(_POLL_S)
        base.with_name(base.name + protocol.CANCEL_SUFFIX).write_text("", encoding="utf-8")
        return {"ok": False, "error": (f"Metashape sigue ocupado tras {timeout:.0f}s. Tu ventana no se cerro; el "
                                       "resultado se descartara al terminar. Para trabajos largos usa un job.")}

    def stop(self) -> bool:
        closed = False
        if self.proc is not None:
            if self.proc.poll() is None:
                kill_tree(self.proc)
                closed = True
            bridge.clear_announce()
        self.proc = None
        return closed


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
