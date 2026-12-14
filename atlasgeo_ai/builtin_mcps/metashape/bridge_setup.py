"""Instalacion y estado de "AtlasGeo Bridge" de Metashape (puente en vivo LLM <-> tu ventana de Metashape) en la
carpeta de scripts que Metashape ejecuta al arrancar, y resumen del catalogo de su API. Lo usan la CLI
(`atlasgeo metashape ...`), el asistente de instalacion y la WebUI."""

from __future__ import annotations


def install() -> dict:
    from atlasgeo_ai.builtin_mcps.metashape.core import install as ms_install
    from atlasgeo_ai.builtin_mcps.metashape.session import bridge

    if not ms_install.configured():
        return {"ok": False, "error": ms_install.SETUP_HELP}
    res = bridge.install(ms_install.scripts_dir())
    if res.get("ok"):
        res["note"] = ("Abre (o reinicia) Metashape: aparece el menu 'AtlasGeo-AI' (Conectar/Desconectar/Estado y Tools) y AtlasGeo "
                       "trabajara en esa ventana. Comprueba con `atlasgeo metashape status`.")
    return res


def uninstall() -> dict:
    from atlasgeo_ai.builtin_mcps.metashape.core import install as ms_install
    from atlasgeo_ai.builtin_mcps.metashape.session import bridge

    return bridge.uninstall(ms_install.scripts_dir())


def status() -> dict:
    from atlasgeo_ai.builtin_mcps.metashape.core import install as ms_install
    from atlasgeo_ai.builtin_mcps.metashape.session import bridge

    exe = ms_install.find_exe()
    if exe is None and ms_install.module_python() is None:
        return {"ok": False, "error": ms_install.SETUP_HELP}
    st = bridge.state()
    return {
        "exe": str(exe) if exe else None,
        "python_module": str(ms_install.module_python()) if ms_install.module_python() else None,
        **bridge.status(ms_install.scripts_dir()),
        "bridge_dir": str(bridge.bridge_dir()),
        "bridge_alive": st["state"] == "alive",
        "bridge_state": st["state"],
        "bridge_owner": st.get("owner"),          # usuario = tu Metashape; atlasgeo = abierto por AtlasGeo
        "bridge_version": st.get("bridge_version"),
        "metashape_version": st.get("metashape_version"),
        "heartbeat_age_s": st.get("age_s"),
    }


def catalog(refresh: bool = True) -> dict:
    from atlasgeo_ai.builtin_mcps.metashape.core import catalog as ms_catalog

    cat = ms_catalog.load(refresh=refresh)
    if "error" in cat:
        return {"ok": False, "error": cat["error"]}
    kinds: dict[str, int] = {}
    for e in cat["entries"]:
        kinds[e.get("kind", "?")] = kinds.get(e.get("kind", "?"), 0) + 1
    return {"version": cat.get("version"), "entries": len(cat["entries"]), "by_kind": kinds,
            "path": str(ms_catalog.catalog_path())}
