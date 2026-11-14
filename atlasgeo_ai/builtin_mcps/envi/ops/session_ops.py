"""envi_check, envi_open_session y envi_close_session: estado de la instalacion, del puente y de la sesion."""

from __future__ import annotations

import uuid
from typing import Any

from atlasgeo_ai.builtin_mcps.envi.core import catalog, install
from atlasgeo_ai.builtin_mcps.envi.idl import results
from atlasgeo_ai.builtin_mcps.envi.session import bridge, manager, procs

_MODE_NOTE = {
    "conectado": "AtlasGeo usa TU ventana de ENVI (extension AtlasGeo Bridge).",
    "lanzado": "AtlasGeo abrio su propia ventana de ENVI (no habia ninguna abierta).",
    "ninguno": "No hay sesion: la primera tarea usa tu ENVI si tiene AtlasGeo Bridge, o abre uno (~30 s).",
}


def extension_info(exe) -> dict[str, Any]:
    return bridge.extension_status(install.user_extensions_dir(install.envi_home(exe)))


def check_impl() -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return {"available": False, **err}
    cat = catalog.catalog(str(exe))
    home = install.envi_home(exe)
    mode = manager.SESSION.mode()
    return {
        "available": True,
        "envi_version": install.version_from_home(home),
        "capabilities": catalog.capabilities(cat),
        "landsat9": "Si ENVI no abre Landsat 9 (versiones anteriores a su lanzamiento), usa prepare_landsat_for_envi(mtl_path): "
                    "crea una copia del _MTL.txt declarada como Landsat 8 sin tocar el original.",
        "envi_home": str(home),
        "runner": str(exe),
        "tasks_in_catalog": len(cat),
        "task_dirs": [str(d) for d in catalog.task_dirs(exe)],
        "session_mode": mode,
        "session_note": _MODE_NOTE[mode],
        "bridge": bridge.state(),
        **extension_info(exe),
        "other_instances": procs.running(procs.ENVI_PROCS, exclude=manager.SESSION._own_pids()),
        "note": "ENVI admite una sesion por licencia. Cada pedido corre en el hilo de la ventana de ENVI: mientras "
                "dura, la ventana no responde. Si falla al abrir, revisa la licencia en Harris License Administrator.",
    }


def open_session_impl() -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    with procs.RUN_LOCK:
        was = manager.SESSION.alive()
        e = manager.SESSION.ensure(exe)
    if e:
        return {"error": e}
    # Comprobacion real: el puente responde y el objeto ENVI es valido (si no, el puente lo recrea).
    probe = manager.run_body(exe, f"req_{uuid.uuid4().hex[:10]}",
                             ["  printf, u, 'OUT'+tab+'valid'+tab+strtrim(string(fix(obj_valid(e))),2)"], 120.0, gui=True)
    if "error" in probe:
        return {"status": "error", **probe}
    outs, err_msg, done = results.parse_lines(probe["lines"])
    if err_msg or not done or str(outs.get("valid", "0")) != "1":
        return {"status": "error", "error": err_msg or "ENVI responde pero su objeto no es valido; cierra y vuelve a abrir ENVI."}
    mode = manager.SESSION.mode()
    out = {"status": "ok", "already_open": was, "envi_valid": True, "session_mode": mode, "note": _MODE_NOTE[mode]}
    if manager.SESSION.notice:
        out["notice"], manager.SESSION.notice = manager.SESSION.notice, None
    return out


def close_session_impl() -> dict[str, Any]:
    with procs.RUN_LOCK:
        mode = manager.SESSION.mode()
        if mode == "conectado":
            return {"status": "ok", "closed": False, "session_mode": mode,
                    "note": "Es tu ventana de ENVI: AtlasGeo no la cierra. Para que deje de usarla, pulsa "
                            "'AtlasGeo Bridge' en el menu de extensiones de ENVI (desconectar)."}
        closed = manager.SESSION.stop()
    return {"status": "ok", "closed": closed, "was_open": mode == "lanzado", "session_mode": mode}
