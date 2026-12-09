# ==============================================================================
# SCRIPT_ID: tools_gee_tracker
# DESCRIPTION: Rastreo automatico de los repositorios del Code Editor (los del usuario y los que sigue) para que el
#   cerebro sepa que scripts y tools existen aunque se hayan subido a mano o los haya traido un colega. Un pedido por
#   repositorio trae el id de contenido de cada archivo; solo se leen los nuevos o cambiados y se registran con su
#   descripcion, palabras clave, PARAMS, salidas y tools que importan (gee_brain); lo que desaparecio
#   (script, carpeta o repositorio) sale del cerebro.
#   Sin LLM ni tokens. Corre en segundo plano en el servidor de GEE (cada TRACK_INTERVAL_S) y bajo demanda con
#   `atlasgeo gee sync`.
# INPUTS: {"ee": "modulo earthengine-api con sesion", "force": "bool (ignora el intervalo minimo)"}
# OUTPUTS: {"dict": "repositorios revisados, scripts leidos, desaparecidos y errores"}
# DEPENDENCIES: [tools.gee_scripts_repo, tools.gee_brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools import gee_brain, gee_keywords, gee_scripts_repo as repos

TRACK_INTERVAL_S = 600          # revision periodica: un pedido por repositorio
FIRST_DELAY_S = 30              # tras arrancar el servidor, para no competir con su inicio
SKIP_SUFFIXES = (".md", ".txt", ".json", ".png", ".jpg", ".csv")   # archivos del repositorio que no son scripts
_lock = threading.Lock()
_log = logging.getLogger(__name__)


def _state_path() -> Path:
    from atlasgeo_ai.paths import gee_runtime_dir

    return gee_runtime_dir() / "tracker.json"


def _load() -> dict[str, Any]:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _is_script(rel: str) -> bool:
    return not rel.lower().endswith(SKIP_SUFFIXES)


def _track_repo(ee: Any, repo: str, previous: dict[str, str],
                tools_repo: str) -> tuple[dict[str, str], int, list[str]]:
    """Lee y registra lo nuevo o cambiado de un repositorio y quita del cerebro lo que ya no esta; devuelve (ids
    actuales, scripts leidos, errores). Un archivo que no se puede leer no frena al resto: se reintenta la proxima vez."""
    blobs = repos._remote_blobs(ee, repo)
    if blobs is None:
        raise repos.RepoError(f"no se puede leer {repo} (¿se quito el acceso?)")
    blobs = {rel: blob for rel, blob in blobs.items() if _is_script(rel)}
    read, errors = 0, []
    for rel, blob in blobs.items():
        ref = repos.ref_of(repo, rel)
        if previous.get(rel) == blob and gee_brain.is_read(ref):
            continue
        try:
            code = repos._remote_file(ee, repo, rel)
        except Exception as exc:  # noqa: BLE001 - un archivo ilegible no frena a los demas
            errors.append(f"{repo}:{rel}: {exc}")
            continue
        if code is None:
            continue
        tool = repo == tools_repo or gee_brain.is_tool_code(code)
        gee_brain.register(ref, code, tool=tool, repo=repo)
        read += 1
    gee_brain.reconcile(repos.label(repo), [repos.ref_of(repo, rel) for rel in blobs], tools=repo == tools_repo)
    return blobs, read, errors


def track(ee: Any, force: bool = False) -> dict[str, Any]:
    """Revisa todos los repositorios (propios y seguidos) y actualiza el cerebro con lo que cambio."""
    if not _lock.acquire(blocking=False):
        return {"status": "en_curso"}
    try:
        state = _load()
        if not force and time.time() - float(state.get("checked_at", 0)) < TRACK_INTERVAL_S:
            return {"status": "reciente", "checked_at": state.get("checked_at")}
        tools_repo = repos.tools_repo()
        # Con reglas de palabras clave nuevas se relee todo una vez (las referencias viejas no las tienen).
        known = state.get("repos", {}) if state.get("rules") == gee_keywords.RULES_VERSION else {}
        current: dict[str, Any] = {}
        read, errors = 0, []
        for entry in repos.list_repos(ee):
            repo = entry["repo"]
            try:
                current[repo], n, repo_errors = _track_repo(ee, repo, known.get(repo, {}), tools_repo)
                read += n
                errors += repo_errors
            except Exception as exc:  # noqa: BLE001 - un repositorio sin acceso no frena a los demas
                errors.append(f"{repo}: {exc}")
                current[repo] = known.get(repo, {})
        # Una lista vacia puede ser un fallo al listar y no un borrado: entonces no se quita ningun repositorio.
        removed = gee_brain.forget_repos_except({repos.label(r) for r in current}) if current else []
        _save({"checked_at": time.time(), "rules": gee_keywords.RULES_VERSION, "repos": current})
        return {"status": "ok", "repos": len(current), "scripts": sum(len(v) for v in current.values()),
                "read": read, "removed_repos": removed, "errors": errors}
    finally:
        _lock.release()


def start_background(get_ee: Callable[[], tuple[Any, str | None]]) -> threading.Thread:
    """Hilo que rastrea cada TRACK_INTERVAL_S mientras viva el servidor (sin sesion de GEE, espera a la siguiente)."""
    def loop() -> None:
        time.sleep(FIRST_DELAY_S)
        while True:
            try:
                ee, err = get_ee()
                if not err and repos.tools_repo():
                    out = track(ee)
                    if out.get("read") or out.get("removed_repos") or out.get("errors"):
                        _log.info("rastreo de GEE: %s", out)
            except Exception as exc:  # noqa: BLE001 - el rastreo es un indice: nunca tumba el servidor
                _log.warning("rastreo de GEE fallo: %s", exc)
            time.sleep(TRACK_INTERVAL_S)

    thread = threading.Thread(target=loop, name="gee-tracker", daemon=True)
    thread.start()
    return thread
