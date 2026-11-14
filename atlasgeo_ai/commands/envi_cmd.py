# ==============================================================================
# SCRIPT_ID: commands_envi_cmd
# DESCRIPTION: Comandos CLI de ENVI (`atlasgeo envi ...`): instala/desinstala la extension "AtlasGeo Bridge" (puente
#   en vivo LLM <-> tu ventana de ENVI, como el add-in de ArcGIS Pro) en la carpeta de extensiones del usuario
#   (~/.idl/envi/extensions5_6, sin admin) y muestra el estado del puente. La extension va compilada (.sav): el ENVI
#   normal corre en modo runtime y no carga .pro.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: []
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path


def _ext_dir() -> tuple[Path | None, dict | None]:
    from atlasgeo_ai.builtin_mcps.envi.core import install

    exe = install.find_exe()
    if exe is None:
        return None, {"ok": False, "error": install.SETUP_HELP}
    ext_dir = install.user_extensions_dir(install.envi_home(exe))
    if ext_dir is None:
        return None, {"ok": False, "error": "No se pudo deducir la version de ENVI de la carpeta de instalacion: "
                                            "define ENVI_USER_EXTENSIONS_DIR en .env (Preferencias de ENVI > Directories)."}
    return ext_dir, None


def install() -> dict:
    from atlasgeo_ai.builtin_mcps.envi.session import bridge

    ext_dir, err = _ext_dir()
    if err or ext_dir is None:
        return err or {"ok": False, "error": "sin destino"}
    res = bridge.install_extension(ext_dir)
    if res.get("ok"):
        res["note"] = ("Abre (o reinicia) ENVI: en el menu de extensiones aparece 'AtlasGeo Bridge (conectar/desconectar)' "
                       "y AtlasGeo trabajara en esa ventana. Comprueba con `atlasgeo envi status`.")
    return res


def uninstall() -> dict:
    from atlasgeo_ai.builtin_mcps.envi.session import bridge

    ext_dir, err = _ext_dir()
    if err or ext_dir is None:
        return err or {"ok": False, "error": "sin destino"}
    return bridge.uninstall_extension(ext_dir)


def status() -> dict:
    from atlasgeo_ai.builtin_mcps.envi.core import install as envi_install
    from atlasgeo_ai.builtin_mcps.envi.session import bridge

    exe = envi_install.find_exe()
    if exe is None:
        return {"ok": False, "error": envi_install.SETUP_HELP}
    st = bridge.state()
    return {
        "envi_version": envi_install.version_from_home(envi_install.envi_home(exe)),
        "runner": str(exe),
        **bridge.extension_status(envi_install.user_extensions_dir(envi_install.envi_home(exe))),
        "bridge_dir": str(bridge.bridge_dir()),
        "bridge_alive": st["state"] == "alive",
        "bridge_state": st["state"],
        "bridge_owner": st.get("owner"),          # extension = tu ENVI; atlasgeo = abierto por AtlasGeo
        "bridge_version": st.get("bridge_version"),
        "heartbeat_age_s": st.get("age_s"),
    }


def envi_install(_args) -> None:
    _show(install())


def envi_uninstall(_args) -> None:
    _show(uninstall())


def envi_status(_args) -> None:
    _show(status())


def _show(data: dict) -> None:
    from atlasgeo_ai.views.cli import ux

    if data.get("ok") is False:
        print(ux.err(data["error"]))
        return
    for key, value in data.items():
        if key != "ok":
            print(f"  {key}: {value}")
