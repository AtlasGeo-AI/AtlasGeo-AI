# ==============================================================================
# SCRIPT_ID: commands_arcgis_cmd
# DESCRIPTION: Comandos CLI de ArcGIS Pro (`atlas-ai arcgis ...`): instala/desinstala el add-in
#   "Atlas AI Bridge" (puente en vivo LLM <-> sesion de Pro) sin que el usuario compile nada y
#   muestra el estado. Elige la variante del add-in segun el .NET de la version de Pro instalada
#   (Pro 3.1-3.2: net6; Pro 3.3+: net8) y la copia a Documentos\ArcGIS\AddIns\ArcGISPro.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: [winreg (Windows)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ADDIN_DIR = Path(__file__).resolve().parents[1] / "builtin_mcps" / "arcgispro" / "addin" / "dist"
ADDIN_NAME = "AtlasBridge"
MIN_PRO = (3, 1)


def pro_version() -> tuple[int, ...] | None:
    """Version de ArcGIS Pro instalada, p. ej. (3, 3, 0), leida del registro de Windows."""
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\ESRI\ArcGISPro") as key:
            raw = str(winreg.QueryValueEx(key, "Version")[0])
        return tuple(int(p) for p in raw.split(".")[:3] if p.isdigit())
    except OSError:
        return None


def variant_for(version: tuple[int, ...]) -> str:
    """Pro 3.0-3.2 corre sobre .NET 6; Pro 3.3 en adelante sobre .NET 8."""
    return "net8" if version[:2] >= (3, 3) else "net6"


def addins_folder() -> Path:
    """Carpeta que Pro carga sola: <Documentos>\\ArcGIS\\AddIns\\ArcGISPro (respeta Documentos redirigido)."""
    docs = Path.home() / "Documents"
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:   # CSIDL_PERSONAL
                docs = Path(buf.value)
        except Exception:  # noqa: BLE001
            pass
    return docs / "ArcGIS" / "AddIns" / "ArcGISPro"


def _installed() -> Path | None:
    hit = addins_folder() / f"{ADDIN_NAME}.esriAddinX"
    return hit if hit.is_file() else None


def install(version: tuple[int, ...] | None = None) -> dict:
    version = version or pro_version()
    if version is None:
        return {"ok": False, "error": "No se encontro ArcGIS Pro instalado (registro HKLM\\SOFTWARE\\ESRI\\ArcGISPro)."}
    if version[:2] < MIN_PRO:
        return {"ok": False, "error": f"ArcGIS Pro {'.'.join(map(str, version))} es anterior a 3.1: el puente requiere 3.1 o superior."}
    variant = variant_for(version)
    source = ADDIN_DIR / f"{ADDIN_NAME}_{variant}.esriAddinX"
    if not source.is_file():
        return {"ok": False, "variant": variant,
                "error": f"Falta {source.name} (variante .NET {'8' if variant == 'net8' else '6'}). Compilala en una maquina con esa version "
                         f"de Pro: python atlas_ai/builtin_mcps/arcgispro/addin/build.py --only {variant}"}
    target_dir = addins_folder()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{ADDIN_NAME}.esriAddinX"
    shutil.copy2(source, target)
    return {"ok": True, "variant": variant, "installed_to": str(target), "pro_version": ".".join(map(str, version)),
            "note": "Abre (o reinicia) ArcGIS Pro. Si Pro pregunta por el add-in, acepta. En Configuracion > Add-In Manager debe aparecer 'Atlas AI Bridge'."}


def uninstall() -> dict:
    hit = _installed()
    if hit is None:
        return {"ok": True, "removed": False, "note": "El add-in no estaba instalado."}
    hit.unlink()
    return {"ok": True, "removed": True, "path": str(hit)}


def status() -> dict:
    from atlas_ai.builtin_mcps.arcgispro.arcgis_mcp import live_bridge

    version = pro_version()
    beat = live_bridge.heartbeat()
    sessions = live_bridge.sessions()
    return {
        "pro_version": ".".join(map(str, version)) if version else None,
        "variant": variant_for(version) if version else None,
        "addin_installed": str(_installed()) if _installed() else None,
        "bridge_alive": beat is not None,
        "bridge_project": (beat or {}).get("project"),
        "bridge_sessions": len(sessions),
    }


def arcgis_install(_args) -> None:
    _show(install())


def arcgis_uninstall(_args) -> None:
    _show(uninstall())


def arcgis_status(_args) -> None:
    _show(status())


def _show(data: dict) -> None:
    from atlas_ai.views.cli import ux

    if data.get("ok") is False:
        print(ux.err(data["error"]))
        return
    for key, value in data.items():
        if key != "ok":
            print(f"  {key}: {value}")
