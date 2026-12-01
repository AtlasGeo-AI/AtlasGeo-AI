# ==============================================================================
# SCRIPT_ID: commands_metashape_cmd
# DESCRIPTION: Comandos CLI de Metashape (`atlasgeo metashape ...`): instala/desinstala "AtlasGeo Bridge" (puente
#   en vivo LLM <-> tu ventana de Metashape, como el add-in de ArcGIS Pro y la extension de ENVI) en la carpeta
#   de scripts que Metashape ejecuta al arrancar, muestra el estado y (re)genera el catalogo de la API.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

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


def metashape_install(_args) -> None:
    _show(install())


def metashape_uninstall(_args) -> None:
    _show(uninstall())


def metashape_status(_args) -> None:
    _show(status())


def metashape_catalog(_args) -> None:
    _show(catalog(refresh=True))


def _show(data: dict) -> None:
    from atlasgeo_ai.views.cli import ux

    if data.get("ok") is False:
        print(ux.err(data["error"]))
        return
    for key, value in data.items():
        if key != "ok":
            print(f"  {key}: {value}")
