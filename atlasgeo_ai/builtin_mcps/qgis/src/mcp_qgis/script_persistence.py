"""Guarda como reutilizables (en ``generated_scripts`` y en el cerebro) los scripts PyQGIS sustanciales."""

import hashlib
import re

from src.setting.config import GENERATED_SCRIPTS_PATH



_MIN_REUSABLE_LINES = 20       # REGLA 4.1: solo se persiste lo que pasa de una transformacion basica


def script_id(code: str, name: str = "") -> str:
    """Id estable: el nombre explicito (saneado) o un hash del CONTENIDO; nunca el `reason`."""
    clean = re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_")[:48]
    if clean:
        return "qgis_" + clean
    return "qgis_" + hashlib.sha1(code.encode("utf-8")).hexdigest()[:10]


def persist_if_reusable(code: str, reason: str, name: str = "") -> dict:
    """Guarda el script SOLO si es lo bastante sustancial y no repite uno existente; lo deja indexado.

    Antes cada llamada creaba un `qgis_script_<fecha>.py` sin cabecera: nadie los reutilizaba ni sabia que
    existian. Ahora: >= 20 lineas, no duplicado (misma huella), con contrato, en el cerebro y en el grafo."""
    body = [ln for ln in code.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if len(body) < _MIN_REUSABLE_LINES:
        return {}
    try:
        from atlasgeo_ai.tools import script_registry

        sid = script_id(code, name)
        res = script_registry.persist_reusable(
            code, sid, "qgis", reason or "Script PyQGIS", lang="py",
            runtime_root=GENERATED_SCRIPTS_PATH.parent,
        )
    except Exception as exc:  # noqa: BLE001 - guardar es un extra: nunca romper la ejecucion
        return {"saved": False, "error": str(exc)}
    if res.get("duplicate_of"):
        return {"saved": False, "duplicate_of": res["duplicate_of"], "hint": res.get("hint", "")}
    if res.get("unchanged"):
        return {"saved": False, "unchanged": True, "script_id": res.get("script_id")}
    if res.get("saved"):
        return {"saved": True, "script_id": res["script_id"], "path": res["path"],
                "hint": "Guardado como reutilizable: la proxima vez usa run_generated_script('%s') con otros parametros." % res["script_id"]}
    return {}
