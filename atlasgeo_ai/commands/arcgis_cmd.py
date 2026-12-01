# ==============================================================================
# SCRIPT_ID: commands_arcgis_cmd
# DESCRIPTION: Comandos CLI de ArcGIS Pro (`atlasgeo arcgis ...`): instala/desinstala el add-in
#   "AtlasGeo AI Bridge" (puente en vivo LLM <-> sesion de Pro) sin que el usuario compile nada y
#   muestra el estado. Elige la variante del add-in segun el .NET de la version de Pro instalada
#   (matriz unica en addin/variants.json: Pro 3.1-3.2 net6; Pro 3.3+ net8) y la copia a
#   Documentos\ArcGIS\AddIns\ArcGISPro.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: [winreg (Windows)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ADDIN_DIR = Path(__file__).resolve().parents[1] / "builtin_mcps" / "arcgispro" / "addin" / "dist"
ADDIN_NAME = "AtlasBridge"

# Matriz de variantes: UNA sola fuente (addin/variants.json, la misma que lee addin/build.py). Si el JSON no esta
# (instalacion recortada) se usa este respaldo, que debe reflejar el mismo contenido.
_VARIANTS_FILE = ADDIN_DIR.parent / "variants.json"
_FALLBACK_MATRIX = {
    "min_pro": "3.1",
    "bridge_version": "1.9.0",
    "variants": [
        {"name": "net6", "tfm": "net6.0-windows", "pro_min": "3.1", "pro_max": "3.2", "dotnet": 6},
        {"name": "net8", "tfm": "net8.0-windows", "pro_min": "3.3", "pro_max": None, "dotnet": 8},
    ],
}


def _version_tuple(raw: str | None) -> tuple[int, ...]:
    return tuple(int(p) for p in str(raw or "").split(".") if p.isdigit())


def _load_matrix() -> dict:
    try:
        data = json.loads(_VARIANTS_FILE.read_text(encoding="utf-8"))
        if (isinstance(data, dict) and isinstance(data.get("variants"), list) and data["variants"]
                and all(isinstance(v, dict) and v.get("name") for v in data["variants"])):
            return data
    except (OSError, ValueError):
        pass
    return _FALLBACK_MATRIX


_MATRIX = _load_matrix()
MIN_PRO = _version_tuple(_MATRIX.get("min_pro")) or (3, 1)
BRIDGE_VERSION = str(_MATRIX.get("bridge_version") or "")   # version minima esperada del puente instalado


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
    """Variante segun la matriz de variants.json: Pro 3.1-3.2 corre sobre .NET 6; Pro 3.3+ sobre .NET 8."""
    variants = sorted(_MATRIX["variants"], key=lambda v: _version_tuple(v.get("pro_min")))
    chosen = variants[0]
    for v in variants:
        if version[:2] >= _version_tuple(v.get("pro_min"))[:2]:
            chosen = v
    return chosen["name"]


def _dotnet_of(variant: str) -> str:
    return str(next((v.get("dotnet") for v in _MATRIX["variants"] if v["name"] == variant), "?"))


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
                "error": f"Falta {source.name} (variante .NET {_dotnet_of(variant)}). Compilala en una maquina con esa version "
                         f"de Pro: python atlasgeo_ai/builtin_mcps/arcgispro/addin/build.py --only {variant} "
                         "(dist/ puede traer solo la variante net8 si no se pudo compilar la net6)."}
    target_dir = addins_folder()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{ADDIN_NAME}.esriAddinX"
    tmp = target.with_name(target.name + ".tmp")
    try:
        # Se copia a un temporal y se reemplaza: un fallo a medias no deja un add-in corrupto que Pro intentaria cargar.
        shutil.copy2(source, tmp)
        tmp.replace(target)
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "variant": variant,
                "error": f"No se pudo instalar el add-in en {target}: {exc}. Cierra ArcGIS Pro y reintenta."}
    return {"ok": True, "variant": variant, "installed_to": str(target), "pro_version": ".".join(map(str, version)),
            "note": "Abre (o reinicia) ArcGIS Pro. Si Pro pregunta por el add-in, acepta. En Configuracion > Add-In Manager debe aparecer 'AtlasGeo AI Bridge'."}


def uninstall() -> dict:
    hit = _installed()
    if hit is None:
        return {"ok": True, "removed": False, "note": "El add-in no estaba instalado."}
    try:
        hit.unlink()
    except OSError as exc:
        return {"ok": False, "error": f"No se pudo quitar el add-in {hit}: {exc}. Cierra ArcGIS Pro y reintenta."}
    return {"ok": True, "removed": True, "path": str(hit)}


def status() -> dict:
    from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp import live_bridge

    version = pro_version()
    beat = live_bridge.heartbeat()
    sessions = live_bridge.sessions()
    reported = (beat or {}).get("bridge_version") or (beat or {}).get("version")
    outdated = bool(beat) and (not reported or _version_tuple(reported) < _version_tuple(BRIDGE_VERSION))
    return {
        "pro_version": ".".join(map(str, version)) if version else None,
        "variant": variant_for(version) if version else None,
        "addin_installed": str(_installed()) if _installed() else None,
        "bridge_alive": beat is not None,
        "bridge_project": (beat or {}).get("project"),
        "bridge_sessions": len(sessions),
        "bridge_version": reported,
        "bridge_version_expected": BRIDGE_VERSION,
        "bridge_outdated": outdated,
        **({"bridge_hint": "El add-in en ejecucion es mas viejo que el del repo: `atlasgeo arcgis install-addin` y reinicia Pro."}
           if outdated else {}),
    }


def arcgis_install(_args) -> None:
    _show(install())


def arcgis_uninstall(_args) -> None:
    _show(uninstall())


def arcgis_status(_args) -> None:
    _show(status())


def _show(data: dict) -> None:
    from atlasgeo_ai.views.cli import ux

    if data.get("ok") is False:
        print(ux.err(data["error"]))
        return
    for key, value in data.items():
        if key != "ok":
            print(f"  {key}: {value}")
