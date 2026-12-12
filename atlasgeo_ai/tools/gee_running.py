# ==============================================================================
# SCRIPT_ID: tools_gee_running
# DESCRIPTION: Codigo GEE en curso. Mientras gee_run_code ejecuta codigo nuevo, lo deja en un archivo temporal
#   (~/.atlasgeo/gateway/gee/en_curso/) para que el editor de la WebUI lo muestre; al terminar queda solo el de la
#   ultima corrida (se borra cuando empieza la siguiente). Si era JavaScript
#   con `ee` explicito (sin los helpers gee.* de AtlasGeo), corrio bien y se indico donde (<repo>/<carpeta>/<nombre>,
#   nunca el repositorio de tools), lo sube en segundo plano con AOI y PARAMS de esa corrida para que se abra y corra
#   en el Code Editor (si importa tools de AtlasGeo, antes se actualizan en su repositorio; la subida queda en el
#   registro de Exportaciones). AtlasGeo no conserva codigo GEE en local.
# INPUTS: {"code": "str", "lang": "py|js", "ref": "str <repo>/<carpeta>/<nombre>"}
# OUTPUTS: {"Path": "archivo temporal", "dict": "subida en curso o motivo por el que no se sube"}
# DEPENDENCIES: [tools.gee_scripts_repo, tools.gee_lib, tools.gee_recipes]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import gee_runtime_dir
from atlasgeo_ai.tools import gee_lib, gee_runner, gee_scripts_repo
from atlasgeo_ai.tools.gee_recipes import slug

RUNNING_FOLDER = "en_curso"
DONE_MARK = ".terminado"      # sufijo del temporal de una corrida que ya termino
NO_DESTINATION = ("No se subio: indica donde guardarlo con script_name='<repo>/<carpeta>/<nombre>' (pregunta al usuario; "
                  "gee_list_code_editor_scripts lista sus repositorios y carpetas).")
PORTABLE_MARK = "// Valores para el Code Editor"
_PORTABLE_PARAMS = re.compile(r"^var PARAMS = \(typeof PARAMS !== 'undefined'\) \? PARAMS : (\{.*\});\s*$", re.MULTILINE)
_HELPERS_CALL = re.compile(r"(?<![\w.])gee\s*\.\s*[A-Za-z_]\w*\s*\(")


def running_dir() -> Path:
    return gee_runtime_dir() / RUNNING_FOLDER


def temp_name(ref: str, workspace: str) -> str:
    """Nombre del archivo temporal: el del script pedido o `<workspace>_<fecha_hora>`."""
    base = str(ref or "").strip().removesuffix(".js").replace(":", "/").rsplit("/", 1)[-1]
    return slug(base or f"{workspace or 'gee'}_{datetime.now():%Y%m%d_%H%M%S}")


def start(code: str, lang: str, name: str) -> Path:
    """Deja el codigo que se va a ejecutar en el temporal (lo lee el editor de la WebUI). La corrida terminada
    anterior se borra aqui: solo queda la ultima, para que el editor la muestre aunque haya durado segundos."""
    folder = running_dir()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"*{DONE_MARK}.*"):
        old.unlink(missing_ok=True)
    # Una corrida "en curso" mas vieja que el tiempo maximo de ejecucion es de un gateway que murio a medias: sin esto
    # el editor la mostraria como en ejecucion para siempre.
    stale = time.time() - gee_runner.MAX_TIMEOUT_S
    for orphan in folder.iterdir():
        try:
            if orphan.suffix in (".js", ".py") and orphan.stat().st_mtime < stale:
                orphan.unlink()
        except OSError:
            continue
    path = folder / f"{name}.{'js' if lang == 'js' else 'py'}"
    path.write_text(code, encoding="utf-8")
    return path


def finish(path: Path | None) -> None:
    """Marca la corrida como terminada; su codigo queda visible en el editor hasta que empiece la siguiente."""
    if path is not None and path.is_file():
        path.replace(path.with_name(f"{path.stem}{DONE_MARK}{path.suffix}"))


def current() -> list[dict[str, Any]]:
    """Codigo que se esta ejecutando ahora o que se ejecuto por ultima vez (el mas reciente primero)."""
    folder = running_dir()
    if not folder.is_dir():
        return []
    rows = sorted((p for p in folder.iterdir() if p.suffix in (".js", ".py")), key=lambda p: p.stat().st_mtime,
                  reverse=True)
    return [{"name": p.stem.removesuffix(DONE_MARK), "lang": p.suffix[1:], "running": not p.stem.endswith(DONE_MARK),
             "code": p.read_text(encoding="utf-8")} for p in rows]


def helpers_problem(code: str) -> str | None:
    """Por que el script no correria abierto en el Code Editor (None si no depende de AtlasGeo)."""
    if _HELPERS_CALL.search(code or ""):
        return ("usa los helpers gee.* de AtlasGeo, que no existen en el Code Editor: escribelo con ee explicito "
                "(coleccion, filtros, mascara de nubes, escala y bandas) para que se pueda abrir y correr alla")
    return None


def portable(code: str, params: dict[str, Any] | None) -> str:
    """El script con AOI y PARAMS definidos para el Code Editor: alli toman tu `geometry` dibujada y los valores de
    esta corrida; en AtlasGeo llegan como argumentos y estas lineas no cambian nada."""
    if PORTABLE_MARK in code:
        return code
    head = [
        f"{PORTABLE_MARK} (en AtlasGeo, AOI y PARAMS llegan solos y estas lineas no se usan).",
        "// Dibuja tu area como `geometry` (o cambia AOI por tu capa) y ajusta PARAMS.",
        "var AOI = (typeof AOI !== 'undefined') ? AOI : (typeof geometry !== 'undefined' ? geometry : null);",
        f"var PARAMS = (typeof PARAMS !== 'undefined') ? PARAMS : {json.dumps(params or {}, ensure_ascii=False)};",
    ]
    return "\n".join(head) + "\n\n" + code


def portable_params(code: str) -> dict[str, Any] | None:
    """PARAMS escritos en la cabecera del script para el Code Editor (los mismos valores con que corre alla);
    None si no tiene cabecera. ValueError si la linea existe pero no es un objeto JSON."""
    match = _PORTABLE_PARAMS.search(code or "")
    if match is None:
        return None
    try:
        value = json.loads(match.group(1))
    except ValueError as exc:
        raise ValueError("la linea `var PARAMS = ...` de la cabecera debe ser un objeto JSON (llaves y textos entre "
                         "comillas dobles)") from exc
    if not isinstance(value, dict):
        raise ValueError("PARAMS de la cabecera debe ser un objeto {nombre: valor}")
    return value


def push_in_background(ee: Any, ref: str, code: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """Sube el script a `ref` (<repo>/<carpeta>/<nombre>; la carpeta se crea si no existe), con AOI y PARAMS para el
    Code Editor, sin esperar. Sin `ref` no se sube: AtlasGeo no adivina donde guarda el usuario sus analisis. Nunca va
    al repositorio de tools. El resultado queda en el registro de Exportaciones de la WebUI."""
    problem = helpers_problem(code)
    if problem:
        return {"status": "skipped", "reason": f"No se subio al Code Editor: {problem}."}
    if not (ref or "").strip():
        return {"status": "skipped", "reason": NO_DESTINATION}
    try:
        repo, rel = gee_scripts_repo.resolve_ref(ee, ref)
        gee_scripts_repo.check_destination(repo, rel, tool=False)
    except Exception as exc:  # noqa: BLE001 - referencia invalida o sin red: se informa, no se sube
        return {"status": "skipped", "reason": f"No se subio: {exc}"}
    short = f"{repo.rsplit('/', 1)[1]}/{rel}"
    threading.Thread(target=upload, args=(ee, short, portable(code, params), False),
                     name=f"gee_push_{rel}", daemon=True).start()
    return {"status": "uploading", "repo": repo, "path": rel, "script_id": short}


def upload(ee: Any, ref: str, code: str, overwrite: bool = False) -> dict[str, Any]:
    """Sube el script; si importa tools de AtlasGeo, antes las deja al dia en el repositorio de tools para que en el
    Code Editor tambien corra."""
    if gee_lib.uses_atlas_tools(code):
        synced = gee_lib.sync(ee)
        if synced.get("error"):
            return {"error": f"No se pudieron actualizar las tools de AtlasGeo-AI: {synced['error']}"}
    return gee_scripts_repo.push_script(ee, ref, code, overwrite)
