"""Estado, inicio de sesion y proyecto de Google Earth Engine para AtlasGeo. La primera vez abre la pagina de
inicio de sesion de Google (OAuth, modo localhost) en un proceso aparte para no bloquear la WebUI/CLI; guarda
el ID del proyecto de Google Cloud en atlasgeo_config.json (seccion gee) y verifica la conexion con una
llamada minima. `earthengine-api` es opcional: sin el, todo devuelve un mensaje accionable."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.paths import logs_dir

# ID de proyecto de Google Cloud: 6-30 caracteres, minusculas, digitos y guiones.
_PROJECT_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
ENV_PROJECT = "ATLASGEO_GEE_PROJECT"
# Tope de cada llamada a la API de Earth Engine: sin el, una llamada colgada bloquea su hilo para siempre.
API_DEADLINE_MS = 120_000

log = logging.getLogger(__name__)


def is_valid_project_id(project: str) -> bool:
    """ID de proyecto de Google Cloud bien formado (lo usan Earth Engine y Colab como proyecto de cuota)."""
    return bool(_PROJECT_RE.match(project or ""))


CONFIG_SECTION = "gee"           # seccion de atlasgeo_config.json con el proyecto y las preferencias de GEE


def read_config() -> dict[str, Any]:
    """Ajustes de Earth Engine (proyecto, lenguaje de los scripts, repositorios del Code Editor...)."""
    from atlasgeo_ai.core.config_store import AtlasConfig, ConfigCorruptError

    try:
        return AtlasConfig().get_section(CONFIG_SECTION)
    except (ConfigCorruptError, OSError):
        return {}


def update_config(**changes: Any) -> dict[str, Any]:
    """Lee-modifica-escribe atomico de la seccion de GEE. Devuelve la config resultante."""
    from atlasgeo_ai.core.config_store import AtlasConfig

    return AtlasConfig().update_section(CONFIG_SECTION, changes)


def project_id() -> str:
    """Proyecto activo: variable de entorno > seccion gee de atlasgeo_config.json."""
    return (os.getenv(ENV_PROJECT, "").strip() or str(read_config().get("project") or "")).strip()


def installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("ee") is not None


def credentials_path() -> Path:
    """Donde `earthengine-api` guarda el token OAuth (mismo sitio que `earthengine authenticate`)."""
    try:
        from ee import oauth  # type: ignore

        return Path(oauth.get_credentials_path())
    except Exception:  # noqa: BLE001 - sin ee o version distinta: ruta por defecto documentada
        base = os.getenv("EARTHENGINE_CREDENTIALS") or str(Path.home() / ".config" / "earthengine" / "credentials")
        return Path(base)


def status() -> dict[str, Any]:
    """Resumen del estado y el siguiente paso para el usuario."""
    cfg = read_config()
    has_pkg = installed()
    logged = credentials_path().is_file()
    project = project_id()
    verified = bool(cfg.get("verified")) and cfg.get("verified_project") == project and bool(project)
    if not has_pkg:
        step = "Falta un componente de AtlasGeo (earthengine-api): actualiza o reinstala AtlasGeo con `uv pip install -e .`."
    elif not logged:
        step = "Inicia sesion con Google: boton «Conectar con Google» en la WebUI o `atlasgeo gee login`."
    elif not project:
        step = "Indica el ID de tu proyecto de Google Cloud (registrado en Earth Engine): `atlasgeo gee project <id>`."
    elif not verified:
        step = "Verifica la conexion: `atlasgeo gee verify` (o el boton «Verificar»)."
    else:
        step = "Listo: usa gee_catalog / gee_search / gee_run_code / gee_export."
    return {
        "installed": has_pkg, "logged_in": logged, "project": project, "verified": verified,
        "verified_at": cfg.get("verified_at") if verified else None,
        "ready": has_pkg and logged and bool(project) and verified,
        "login_pending": bool(cfg.get("login_started")) and not logged,
        "next_step": step,
    }


def set_project(project: str) -> dict[str, Any]:
    project = (project or "").strip()
    if not is_valid_project_id(project):
        return {"error": "ID de proyecto no valido: 6-30 caracteres, minusculas, digitos y guiones "
                         "(es el ID, no el nombre; lo ves en la consola de Google Cloud)."}
    update_config(project=project, verified=False, verified_project=None, verified_at=None)
    return {"status": "ok", **status()}


_LOGIN_CODE = (
    "import ee\n"
    "ee.Authenticate(auth_mode='localhost', force={force})\n"
    "print('OK')\n"
)


def login(*, force: bool = False, popen: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Abre la pagina de inicio de sesion de Google en un proceso aparte (no bloquea).

    Con credenciales ya guardadas no hace nada salvo `force=True` (cambiar de cuenta)."""
    popen = popen or subprocess.Popen
    if not installed():
        return {"error": "Falta earthengine-api: uv pip install \"earthengine-api>=1.0\""}
    if credentials_path().is_file() and not force:
        return {"status": "ok", "already_logged_in": True, **status()}
    code = _LOGIN_CODE.format(force="True" if force else "False")
    log_dir = logs_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    try:
        with open(log_dir / "gee_login.log", "w", encoding="utf-8") as out:
            kwargs: dict[str, Any] = {"stdout": out, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = popen([sys.executable, "-c", code], **kwargs)   # el hijo hereda su propio handle
    except OSError as exc:
        return {"error": f"No se pudo iniciar el inicio de sesion: {exc}"}
    update_config(login_started=datetime.now().isoformat(timespec="seconds"), verified=False)
    return {"status": "started", "pid": getattr(proc, "pid", None),
            "message": "Se abrio la pagina de Google en tu navegador: elige tu cuenta y acepta los permisos. "
                       "Al terminar, vuelve aqui (la pagina se actualiza sola).",
            "log": str(log_dir / "gee_login.log")}


_VERIFY_CODE = (
    "import ee, json, sys\n"
    "try:\n"
    "    ee.Initialize(project={project!r})\n"
    "    v = ee.Number(20).add(22).getInfo()\n"
    "    print(json.dumps({{'ok': v == 42}}))\n"
    "except Exception as exc:\n"
    "    print(json.dumps({{'ok': False, 'error': str(exc)[:600]}}))\n"
)


def verify(project: str = "", *, run: Callable[..., Any] | None = None, timeout: float = 90.0) -> dict[str, Any]:
    """Inicializa Earth Engine con el proyecto y hace una operacion minima en los servidores de Google."""
    run = run or subprocess.run
    project = (project or project_id()).strip()
    if not installed():
        return {"error": "Falta earthengine-api: uv pip install \"earthengine-api>=1.0\"", **status()}
    if not credentials_path().is_file():
        return {"error": "Aun no has iniciado sesion con Google.", **status()}
    if not is_valid_project_id(project):
        return {"error": "Falta un ID de proyecto de Google Cloud valido.", **status()}
    try:
        res = run([sys.executable, "-c", _VERIFY_CODE.format(project=project)],
                  capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"error": f"Earth Engine no respondio en {int(timeout)} s (¿sin internet?)."}
    except OSError as exc:
        return {"error": f"No se pudo ejecutar la verificacion: {exc}"}
    try:
        data = json.loads((res.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"error": "Respuesta inesperada de Earth Engine: " + ((res.stderr or res.stdout or "")[-300:] or "vacia")}
    if not data.get("ok"):
        return {"error": _explain(str(data.get("error", "")))}
    update_config(project=project, verified=True, verified_project=project,
                  verified_at=datetime.now().isoformat(timespec="seconds"))
    return {"status": "ok", **status()}


def initialize_ee(st: dict[str, Any] | None = None) -> tuple[Any, str | None]:
    """Earth Engine inicializado con la sesion y el proyecto de AtlasGeo, con el tope por llamada: (modulo ee, None)
    o (None, mensaje accionable). Unico inicializador (MCP, WebUI, CLI y workflows); `st` evita releer el estado."""
    st = st or status()
    if not st["installed"]:
        return None, 'Falta earthengine-api. Instalalo: uv pip install "earthengine-api>=1.0".'
    if not st["logged_in"]:
        return None, ("No has iniciado sesion con Google. Usa el boton «Conectar con Google» de la WebUI (pestaña GEE) "
                      "o `atlasgeo gee login`.")
    if not st["project"]:
        return None, "Falta el ID de tu proyecto de Google Cloud: `atlasgeo gee project <id>` (o en la WebUI)."
    try:
        import ee  # type: ignore

        ee.Initialize(project=st["project"])
    except Exception as exc:  # noqa: BLE001
        return None, "No se pudo inicializar Earth Engine: " + _explain(str(exc))
    try:
        ee.data.setDeadline(API_DEADLINE_MS)
    except Exception as exc:  # noqa: BLE001 - versiones sin setDeadline
        log.warning("no se pudo fijar el deadline de Earth Engine: %s", exc)
    return ee, None


def _explain(msg: str) -> str:
    low = msg.lower()
    if "not registered" in low or "register" in low and "project" in low:
        return ("El proyecto no esta registrado para Earth Engine. Registralo (uso no comercial) en "
                "https://code.earthengine.google.com/register y vuelve a verificar. Detalle: " + msg[:200])
    if "permission" in low or "403" in low:
        return "Sin permiso sobre ese proyecto: revisa el ID y que tu cuenta de Google sea miembro. Detalle: " + msg[:200]
    if "credentials" in low or "authenticate" in low:
        return "Las credenciales no son validas o caducaron: vuelve a iniciar sesion (`atlasgeo gee login --force`)."
    return msg[:400] or "Earth Engine devolvio un error sin detalle."


def logout() -> dict[str, Any]:
    """Borra el token OAuth local y la verificacion (no toca la cuenta de Google)."""
    p = credentials_path()
    try:
        if p.is_file():
            p.unlink()
    except OSError as exc:
        return {"error": f"No se pudo borrar {p}: {exc}"}
    update_config(verified=False, verified_at=None, login_started=None)
    return {"status": "ok", **status()}
