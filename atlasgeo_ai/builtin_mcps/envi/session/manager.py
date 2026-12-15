"""Sesion de ENVI con ventana: una sola, compartida por todas las tools (base comun en `desktop_bridge.session`).

1. **conectado**: tu ENVI con la extension AtlasGeo Bridge esta escuchando (latido reciente) -> se usa esa ventana.
   AtlasGeo nunca la cierra ni la mata.
2. **lanzado**: no hay ENVI abierto -> AtlasGeo abre ENVI igual que su acceso directo (`idlrt -novm envi_rt.sav`,
   sin IDL Workbench); la extension (que se instala si falta) atiende los pedidos. Ese si lo cierra `envi_close_session`.
3. Hay un ENVI abierto sin puente -> error claro (licencia de una sesion): instalar la extension o cerrarlo.

Todo pedido corre en el hilo de la ventana de ENVI (IDL tiene uno solo): mientras dura, la ventana no responde.
"""

from __future__ import annotations

import atexit
import logging
import os
import time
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
from atlasgeo_ai.builtin_mcps.envi.core import install
from atlasgeo_ai.builtin_mcps.envi.idl.codegen import request_text
from atlasgeo_ai.builtin_mcps.envi.session import bridge, headless, procs
from atlasgeo_ai.core.procs import NO_WINDOW

log = logging.getLogger(__name__)

__all__ = ["MODE_CONNECTED", "MODE_LAUNCHED", "MODE_NONE", "SESSION", "Session", "run_body"]

CLOSED_MSG = "La sesion de ENVI se cerro durante la tarea."
STARTUP_TIMEOUT_S = 240.0      # arranque de ENVI hasta que la extension anuncia el puente


def persistent() -> bool:
    return os.getenv("ENVI_PERSISTENT", "1").strip().lower() not in ("0", "false", "no")


def _request_name(gui: bool) -> str:
    """`dsp_*` (mostrar) va delante en la cola del puente; `req_*` (calculo) despues."""
    return ("dsp_" if gui else "req_") + uuid.uuid4().hex[:10]


class Session(BridgeSession):
    program = "ENVI"
    server = "envi"
    window_procs = procs.ENVI_PROCS
    busy_procs = procs.IDL_PROCS     # mientras atiende un pedido no da latido: basta con que quede IDL corriendo

    def bridge_dir(self) -> Path:
        return bridge.bridge_dir()

    def state(self) -> dict[str, Any]:
        return bridge.state()

    def _occupied_error(self, st: dict[str, Any], others: list[dict[str, Any]]) -> str:
        pids = ", ".join(f"{o['name']} (PID {o['pid']})" for o in others)
        if st["state"] == "stale":
            return (f"Tu ENVI ({pids}) tiene AtlasGeo Bridge pero no responde desde hace {st.get('age_s')} s: "
                    "probablemente esta ocupado con una tarea. Espera a que termine y vuelve a intentar.")
        return (f"Hay un ENVI abierto sin AtlasGeo Bridge: {pids}. ENVI admite una sola sesion por licencia. "
                "Para que AtlasGeo use esa ventana instala la extension (`atlasgeo envi install-extension`) y "
                "reinicia ENVI (si ya la tiene, conectala desde su menu 'AtlasGeo Bridge'); o cierra ENVI.")

    def _ensure_extension(self, exe: Path) -> str | None:
        """El ENVI que abre AtlasGeo atiende los pedidos con la misma extension: se instala o actualiza si hace falta."""
        ext_dir = install.user_extensions_dir(install.envi_home(exe))
        if ext_dir is None:
            return "No se pudo deducir la carpeta de extensiones de ENVI: define ENVI_USER_EXTENSIONS_DIR en .env."
        status = bridge.extension_status(ext_dir)
        if status["extension_installed"] and status.get("extension_current"):
            return None
        res = bridge.install_extension(ext_dir)
        if not res.get("ok"):
            return res["error"]
        self.notice = (f"Se instalo la extension AtlasGeo Bridge en {res['installed_to']}: desde ahora tu ENVI "
                       "tambien queda conectado a AtlasGeo cuando lo abras tu (menu 'AtlasGeo Bridge' para desconectar).")
        log.info("%s", self.notice)
        return None

    def _launch(self, exe: Path, startup_timeout: float = STARTUP_TIMEOUT_S) -> str | None:
        envi_rt = install.envi_rt_sav(exe)
        if not envi_rt.is_file():
            return f"No se encontro {envi_rt} (programa de ENVI)."
        err = self._ensure_extension(exe)
        if err:
            return err
        env = {**os.environ, bridge.ENV_BRIDGE_DIR: str(self.bridge_dir()), bridge.ENV_OWNER: bridge.OWNER_ATLASGEO}
        return self._spawn([str(exe), "-novm", str(envi_rt)], env, startup_timeout, creationflags=NO_WINDOW)

    def request(self, name: str, text: str, timeout: float) -> list[str] | str:
        """Deja un pedido (`req_*` / `dsp_*`) en el buzon y devuelve sus lineas OUT/ERR/DONE (o un mensaje de error)."""
        box = self.prepare_box()
        tmp = box / f"{name}.tmp"
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, box / f"{name}.txt")
        out = box / f"{name}.out"
        reply = self.wait_reply(out, timeout)
        if reply == REPLY_OK:
            lines = out.read_text(encoding="utf-8", errors="replace").splitlines()
            out.unlink(missing_ok=True)
            return lines
        if reply == REPLY_CLOSED:
            (box / f"{name}.txt").unlink(missing_ok=True)
            return CLOSED_MSG
        if self.proc is not None:
            self.stop()  # ENVI propio colgado: se reabre en la proxima llamada
            return f"ENVI excedio el timeout de {timeout:.0f}s; la sesion se reinicio (sube `timeout` si la tarea es pesada)."
        # Tu ENVI: nunca se mata (perderias lo que tienes abierto). El pedido se marca como abandonado.
        (box / f"{name}.cancel").write_text("", encoding="utf-8")
        return (f"ENVI sigue ocupado con el pedido tras {timeout:.0f}s. Tu ENVI no se cerro; su resultado se descartara "
                "al terminar. Espera a que termine antes de pedir otra cosa, o repite con un `timeout` mayor.")


SESSION = Session()
atexit.register(SESSION.stop)


def run_body(exe: Path, body: list[str], timeout: float, gui: bool = False) -> dict[str, Any]:
    """Ejecuta `body` (una sentencia IDL por linea) en la sesion de ENVI, o headless si ENVI_PERSISTENT=0.

    Devuelve {"lines", "elapsed_s"} o {"error"}. `gui=True` lo pone delante en la cola (mostrar capas: rapido);
    corre en el mismo hilo que todo lo demas."""
    try:
        text = request_text(body)
    except ValueError as exc:
        return {"error": f"Pedido no valido: {exc}"}
    name = _request_name(gui)
    if not persistent():
        return headless.run(exe, name, text, timeout)
    t0 = time.time()
    res: list[str] | str = CLOSED_MSG
    with procs.RUN_LOCK:
        for attempt in (1, 2):
            err = SESSION.ensure(exe)
            if err:
                return {"error": err}
            res = SESSION.request(name, text, timeout)
            if res == CLOSED_MSG and attempt == 1:
                log.warning("la sesion se cerro durante el pedido; se reabre y se reintenta una vez")
                continue
            break
    if isinstance(res, str):
        return {"error": res}
    return {"lines": res, "elapsed_s": round(time.time() - t0, 1)}
