# ==============================================================================
# SCRIPT_ID: colab_auth
# DESCRIPTION: Sesion de Google para Colab. Inicia sesion con el cliente OAuth del paquete oficial google-colab-cli
#   (el cliente de Earth Engine no admite el scope `colaboratory`), guarda el token en el almacen de credenciales
#   del sistema (keyring) y arma la sesion HTTP con el proyecto de cuota (por defecto, el de Earth Engine).
#   Tambien habilita la API de Colab en ese proyecto cuando el usuario lo pide.
# INPUTS: {"force": "bool (cambiar de cuenta)", "services": "APIs a habilitar"}
# OUTPUTS: {"status": "dict logged_in/account/project/next_step", "session": "AuthorizedSession"}
# DEPENDENCIES: [google-colab-cli, google-auth, google-auth-oauthlib, keyring]
# EPSG_TARGET: n/a
# ==============================================================================
"""Inicio de sesion, credenciales y proyecto de cuota de Colab."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime
from importlib import resources
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine import settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, explain_google_error
from atlasgeo_ai.paths import logs_dir

log = logging.getLogger(__name__)

KEYRING_SERVICE = "atlasgeo-colab"
KEYRING_USER = "oauth_token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SERVICE_USAGE_URL = "https://serviceusage.googleapis.com/v1/projects/{project}/services/{service}"
COLAB_SERVICE = "colaboratory.googleapis.com"
DRIVE_SERVICE = "drive.googleapis.com"
REQUIRED_SERVICES = (COLAB_SERVICE, DRIVE_SERVICE)
LOGIN_TIMEOUT_S = 600
HTTP_TIMEOUT_S = 60


def scopes() -> list[str]:
    from colab_cli.auth import PUBLIC_SCOPES

    return list(PUBLIC_SCOPES)


def _client_config() -> dict[str, Any]:
    """Cliente OAuth que trae el paquete oficial de Colab (el mismo que usa su CLI)."""
    return json.loads(resources.files("colab_cli").joinpath("oauth_config.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------ almacen del token ------------------------------------

def _keyring() -> Any:
    import keyring

    return keyring


def load_credentials() -> Any | None:
    """Credenciales guardadas (sin refrescar) o None."""
    from google.oauth2.credentials import Credentials

    try:
        raw = _keyring().get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception as exc:  # noqa: BLE001 - almacen del sistema no disponible: se explica
        raise ColabError(f"No se pudo leer el almacen de credenciales del sistema: {exc}") from exc
    if not raw:
        return None
    try:
        return Credentials.from_authorized_user_info(json.loads(raw), scopes())
    except (ValueError, KeyError):
        log.warning("token de Colab guardado ilegible: se descarta")
        return None


def save_credentials(creds: Any) -> None:
    try:
        _keyring().set_password(KEYRING_SERVICE, KEYRING_USER, creds.to_json())
    except Exception as exc:  # noqa: BLE001
        raise ColabError(f"No se pudo guardar el token en el almacen de credenciales del sistema: {exc}") from exc


def _delete_credentials() -> None:
    try:
        _keyring().delete_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:  # noqa: BLE001 - no habia token: nada que borrar
        pass


def credentials() -> Any:
    """Credenciales vigentes (refresca y guarda si caducaron). Sin sesion: ColabError con el siguiente paso."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request

    creds = load_credentials()
    if creds is None:
        raise ColabError("No has iniciado sesion en Colab: WebUI (Sistema > Configuracion > Colab > Conectar) "
                         "o `atlasgeo colab login`.")
    if not creds.valid:
        if not creds.refresh_token:
            raise ColabError("La sesion de Colab caduco: vuelve a iniciar sesion (`atlasgeo colab login --force`).")
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise ColabError("La sesion de Colab fue revocada o caduco: vuelve a iniciar sesion "
                             "(`atlasgeo colab login --force`).") from exc
        save_credentials(creds)
    return creds


def quota_project() -> str:
    """Proyecto de Google Cloud al que se carga el uso: el configurado para Colab o, si no, el de Earth Engine."""
    from atlasgeo_ai.tools import gee_auth

    return str(settings.read_settings().get("quota_project") or gee_auth.project_id() or "").strip()


def authorized_session() -> Any:
    """Sesion HTTP autenticada con el proyecto de cuota en cada llamada (`x-goog-user-project`)."""
    from google.auth.transport.requests import AuthorizedSession

    project = quota_project()
    if not project:
        raise ColabError("Falta el proyecto de Google Cloud: configura el de Earth Engine (`atlasgeo gee project <id>`) "
                         "o uno para Colab (`atlasgeo colab config --project <id>`).")
    session = AuthorizedSession(credentials())
    session.headers["x-goog-user-project"] = project
    return session


# ------------------------------------------------------------ login / logout ---------------------------------------

def run_login_flow() -> dict[str, Any]:
    """Flujo OAuth en el navegador (bloquea hasta que el usuario acepta). Lo ejecuta el proceso de `login`."""
    from google.auth.transport.requests import AuthorizedSession
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_config(_client_config(), scopes())
    creds = flow.run_local_server(port=0, open_browser=True, prompt="consent select_account",
                                  authorization_prompt_message="Abriendo el navegador para iniciar sesion en Colab: {url}",
                                  timeout_seconds=LOGIN_TIMEOUT_S)
    save_credentials(creds)
    account = AuthorizedSession(creds).get(USERINFO_URL, timeout=HTTP_TIMEOUT_S).json().get("email", "")
    settings.update_settings(account=account, login_started=None)
    return {"status": "ok", "account": account}


def login(*, force: bool = False, popen: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Abre la pagina de Google en un proceso aparte (no bloquea la WebUI ni la CLI)."""
    popen = popen or subprocess.Popen
    if not force and _has_token():
        return {"status": "ok", "already_logged_in": True, **status()}
    log_file = logs_dir() / "colab_login.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(log_file, "w", encoding="utf-8") as out:
            kwargs: dict[str, Any] = {"stdout": out, "stderr": subprocess.STDOUT, "stdin": subprocess.DEVNULL}
            if sys.platform.startswith("win"):
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = popen([sys.executable, "-m", __name__], **kwargs)
    except OSError as exc:
        return {"error": f"No se pudo iniciar el inicio de sesion: {exc}"}
    settings.update_settings(login_started=datetime.now().isoformat(timespec="seconds"))
    return {"status": "started", "pid": getattr(proc, "pid", None), "log": str(log_file),
            "message": "Se abrio la pagina de Google: elige la cuenta duena de tu proyecto de Google Cloud (la de "
                       "Earth Engine) y acepta los permisos de Colab."}


def logout() -> dict[str, Any]:
    """Revoca el token en Google y lo borra del almacen local."""
    import requests

    try:
        creds = load_credentials()
    except ColabError:
        creds = None
    if creds is not None and (creds.refresh_token or creds.token):
        try:
            requests.post(REVOKE_URL, params={"token": creds.refresh_token or creds.token}, timeout=HTTP_TIMEOUT_S)
        except requests.RequestException as exc:
            log.warning("no se pudo revocar el token de Colab en Google: %s", exc)
    _delete_credentials()
    settings.update_settings(account="", login_started=None)
    return {"status": "ok", **status()}


def _has_token() -> bool:
    try:
        return load_credentials() is not None
    except ColabError:
        return False


def status() -> dict[str, Any]:
    cfg = settings.read_settings()
    logged = _has_token()
    project = quota_project()
    if not logged:
        step = "Inicia sesion en Colab con la cuenta duena de tu proyecto de Google Cloud (boton Conectar o `atlasgeo colab login`)."
    elif not project:
        step = "Indica el proyecto de Google Cloud (el de Earth Engine): `atlasgeo colab config --project <id>`."
    else:
        step = "Listo: conecta una maquina (CPU, T4...) y ejecuta Python."
    return {"logged_in": logged, "account": cfg.get("account") or "", "project": project,
            "login_pending": bool(cfg.get("login_started")) and not logged, "next_step": step}


# ------------------------------------------------------------ APIs del proyecto ------------------------------------

def services_state(session: Any | None = None) -> dict[str, str]:
    """Estado (ENABLED/DISABLED) de las APIs que Colab necesita en el proyecto de cuota."""
    session = session or authorized_session()
    project = quota_project()
    out: dict[str, str] = {}
    for service in REQUIRED_SERVICES:
        resp = session.get(SERVICE_USAGE_URL.format(project=project, service=service), timeout=HTTP_TIMEOUT_S)
        if not resp.ok:
            raise ColabError(explain_google_error(resp.status_code, _json(resp), project))
        out[service] = str(_json(resp).get("state") or "UNKNOWN")
    return out


def enable_apis(session: Any | None = None) -> dict[str, Any]:
    """Habilita en el proyecto de cuota las APIs de Colab y Drive (no tiene costo). Lo pide el usuario."""
    session = session or authorized_session()
    project = quota_project()
    states = services_state(session)
    for service, state in states.items():
        if state == "ENABLED":
            continue
        resp = session.post(SERVICE_USAGE_URL.format(project=project, service=service) + ":enable", timeout=HTTP_TIMEOUT_S)
        if not resp.ok:
            raise ColabError(explain_google_error(resp.status_code, _json(resp), project))
    return {"status": "ok", "project": project, "services": services_state(session)}


def _json(resp: Any) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


if __name__ == "__main__":       # proceso hijo de login(): abre el navegador y guarda el token
    try:
        print(run_login_flow())
    except Exception as exc:  # noqa: BLE001 - el log del login lo cuenta al usuario
        settings.update_settings(login_started=None)
        print(f"LOGIN_FAIL {type(exc).__name__}: {exc}")
        sys.exit(1)
