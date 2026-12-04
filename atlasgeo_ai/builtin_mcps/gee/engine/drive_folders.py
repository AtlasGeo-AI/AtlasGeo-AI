"""Carpeta de Drive de cada exportacion de Earth Engine: Mi unidad/AtlasGeo-AI/GEE/<proceso>/.

Earth Engine solo recibe el NOMBRE de la carpeta (una ruta como "a/b" la toma como nombre literal) y escribe en la
carpeta con ese nombre que exista en cualquier nivel de Drive (si hay varias, en la modificada mas recientemente). Por
eso, antes de exportar, se crea la carpeta del proceso dentro de AtlasGeo-AI/GEE con un nombre que no exista en
ningun otro lugar de Drive: la misma exportacion repetida reutiliza su carpeta y nunca cae en una carpeta ajena.
Usa la sesion de Google de Earth Engine (su login ya incluye el permiso de Drive)."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine.transfer import _drive_q
from atlasgeo_ai.paths import DRIVE_ROOT_FOLDER

GEE_FOLDER = "GEE"
COLAB_FOLDER = "colab"                  # subcarpeta que crea Colab: marca la raiz que tambien usa Colab
FOLDER_MIME = "application/vnd.google-apps.folder"
MAX_NAME_ATTEMPTS = 50                  # nombre_2 ... nombre_50 antes de rendirse


def _folders(svc: Any, query: str) -> list[dict[str, Any]]:
    out, token = [], None
    while True:
        resp = svc.files().list(q=f"trashed=false and mimeType='{FOLDER_MIME}' and {query}",
                                fields="nextPageToken,files(id,name,parents)", pageSize=100, pageToken=token,
                                spaces="drive").execute()
        out += resp.get("files", [])
        token = resp.get("nextPageToken")
        if not token:
            return out


def _create(svc: Any, name: str, parent: str) -> str:
    body = {"name": name, "mimeType": FOLDER_MIME, "parents": [parent]}
    return str(svc.files().create(body=body, fields="id").execute()["id"])


def _child(svc: Any, parent: str, name: str, *, create: bool = True) -> str | None:
    found = _folders(svc, f"name='{_drive_q(name)}' and '{parent}' in parents")
    if found:
        return str(found[0]["id"])
    return _create(svc, name, parent) if create else None


def _root(svc: Any) -> str:
    """Mi unidad/AtlasGeo-AI. Si hubiera varias, la que usa Colab (con su subcarpeta colab/), para tener todo junto."""
    roots = _folders(svc, f"name='{_drive_q(DRIVE_ROOT_FOLDER)}' and 'root' in parents")
    if not roots:
        return _create(svc, DRIVE_ROOT_FOLDER, "root")
    shared = next((r for r in roots if _child(svc, r["id"], COLAB_FOLDER, create=False)), None)
    return str((shared or roots[0])["id"])


def export_folder(svc: Any, process: str) -> str:
    """Nombre de carpeta para Earth Engine: AtlasGeo-AI/GEE/<process> (o <process>_2... si ese nombre ya existe fuera
    de AtlasGeo-AI/GEE). Crea las carpetas que falten."""
    gee = _child(svc, _root(svc), GEE_FOLDER)
    for attempt in range(1, MAX_NAME_ATTEMPTS + 1):
        name = process if attempt == 1 else f"{process}_{attempt}"
        same = _folders(svc, f"name='{_drive_q(name)}'")
        if not same:
            _create(svc, name, gee)
            return name
        if len(same) == 1 and gee in (same[0].get("parents") or []):
            return name                                       # la carpeta de este proceso: se reutiliza
    raise RuntimeError(f"no hay un nombre libre para la carpeta de '{process}' en Drive")
