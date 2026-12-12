# ==============================================================================
# SCRIPT_ID: colab_drive
# DESCRIPTION: Carpeta de Drive de AtlasGeo (Mi unidad/AtlasGeo-AI/colab) para que los archivos de la maquina de
#   Colab sobrevivan a su apagado: guardar en Drive desde la maquina, listar lo guardado, traerlo de vuelta a una
#   maquina nueva y bajarlo al workspace. Subir y traer corre DENTRO de la maquina (los datos no pasan por el equipo)
#   con un token de acceso temporal limitado a drive.file: solo ve lo que AtlasGeo creo en Drive.
# INPUTS: {"paths": "rutas relativas a la carpeta de trabajo de la maquina o a la carpeta de Drive"}
# OUTPUTS: {"dict": "archivos guardados, traidos o bajados"}
# DEPENDENCIES: [google-auth; requests dentro de la maquina]
# EPSG_TARGET: n/a
# ==============================================================================
"""Guardar en Drive los archivos de la maquina de Colab y traerlos de vuelta."""

from __future__ import annotations

import json
import os
import string
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine import auth, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, raise_for_google
from atlasgeo_ai.builtin_mcps.colab.engine.machine import RESULT_MARKER, KernelRunner, result_of
from atlasgeo_ai.builtin_mcps.colab.engine.transfer import clean_remote
from atlasgeo_ai.paths import DRIVE_FOLDER_MIME as FOLDER_MIME
from atlasgeo_ai.paths import free_path

DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
LIST_FIELDS = "nextPageToken,files(id,name,mimeType,size,modifiedTime)"
PAGE_SIZE = 1000
HTTP_TIMEOUT_S = (30, 600)
STREAM_CHUNK_BYTES = 8 * 1024 * 1024
TRANSFER_IDLE_S = 30 * 60               # un archivo grande tarda en subir sin que el kernel imprima nada
# Corre en la maquina. Recibe sus parametros como JSON y responde una linea con RESULT_MARKER. El nombre libre sigue
# el formato de paths.free_path (`a_2.txt`): este codigo no puede importarlo.
_MACHINE_CODE = string.Template('''
def _atlas_drive(raw_params):
    import hashlib, json, os, requests

    params = json.loads(raw_params)
    api, upload = "https://www.googleapis.com/drive/v3/files", "https://www.googleapis.com/upload/drive/v3/files"
    folder_mime, timeout, chunk = "$folder_mime", (30, 600), $chunk
    http = requests.Session()
    http.headers.update({"Authorization": "Bearer " + params["token"], "x-goog-user-project": params["project"]})
    workdir = params["workdir"]
    listings = {}

    def check(resp):
        if not resp.ok:
            raise RuntimeError(f"Drive respondio {resp.status_code}: {resp.text[:300]}")
        return resp

    def children(parent):
        if parent not in listings:
            items, page = [], None
            while True:
                body = check(http.get(api, timeout=timeout, params={
                    "q": f"'{parent}' in parents and trashed=false", "pageSize": $page_size, "pageToken": page,
                    "fields": "nextPageToken,files(id,name,mimeType,md5Checksum)"})).json()
                items += body.get("files", [])
                page = body.get("nextPageToken")
                if not page:
                    break
            listings[parent] = items
        return listings[parent]

    def subfolder(parts):
        parent = params["folder"]
        for name in parts:
            found = next((f for f in children(parent) if f["name"] == name and f["mimeType"] == folder_mime), None)
            if found is None:
                found = check(http.post(api, params={"fields": "id,name,mimeType"}, timeout=timeout,
                                        json={"name": name, "mimeType": folder_mime, "parents": [parent]})).json()
                children(parent).append(found)
            parent = found["id"]
        return parent

    def md5(path):
        digest = hashlib.md5()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(chunk), b""):
                digest.update(block)
        return digest.hexdigest()

    def save(rel):
        parts = rel.split("/")
        parent = subfolder(parts[:-1])
        existing = next((f for f in children(parent) if f["name"] == parts[-1] and f["mimeType"] != folder_mime), None)
        local = os.path.join(workdir, rel)
        if existing and existing.get("md5Checksum") == md5(local):
            return "unchanged"
        if existing:   # misma ruta: nueva version del archivo (Drive conserva las anteriores en su historial)
            start = http.patch(f"{upload}/{existing['id']}", params={"uploadType": "resumable"}, json={}, timeout=timeout)
        else:
            start = http.post(upload, params={"uploadType": "resumable"}, timeout=timeout,
                              json={"name": parts[-1], "parents": [parent]})
        with open(local, "rb") as fh:
            created = check(http.put(check(start).headers["Location"], data=fh, timeout=timeout)).json()
        if not existing:
            children(parent).append({"id": created["id"], "name": parts[-1], "mimeType": ""})
        return "updated" if existing else "saved"

    def free(path):
        stem, ext = os.path.splitext(path)
        n, out = 2, path
        while os.path.exists(out):
            out, n = f"{stem}_{n}{ext}", n + 1
        return out

    def load(item):
        target = free(os.path.join(workdir, item["path"]))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with check(http.get(f"{api}/{item['id']}", params={"alt": "media"}, stream=True, timeout=timeout)) as resp:
            with open(target, "wb") as fh:
                for block in resp.iter_content(chunk):
                    fh.write(block)
        return os.path.relpath(target, workdir).replace(os.sep, "/")

    def expand(paths):
        for rel in paths or [""]:
            local = os.path.join(workdir, rel)
            if os.path.isdir(local):
                for root, _, files in os.walk(local):
                    for name in sorted(files):
                        yield os.path.relpath(os.path.join(root, name), workdir).replace(os.sep, "/")
            else:
                yield rel

    results = []
    jobs = expand(params["paths"]) if params["mode"] == "save" else params["items"]
    for job in jobs:
        key = job if params["mode"] == "save" else job["path"]
        try:
            if params["mode"] == "save" and not os.path.isfile(os.path.join(workdir, job)):
                raise FileNotFoundError(f"no existe en la maquina: {job}")
            done = save(job) if params["mode"] == "save" else load(job)
            row = {"path": key, "status": done} if params["mode"] == "save" else {"path": key, "remote": done}
        except Exception as exc:
            row = {"path": key, "error": str(exc)[:300]}
        results.append(row)
        print(json.dumps(row), flush=True)
    print("$marker" + json.dumps(results), flush=True)

_atlas_drive($params)
del _atlas_drive
''')


def _scoped_token() -> str:
    """Token de acceso de 1 h que solo sirve para Drive (drive.file): es lo unico que viaja a la maquina."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    info = json.loads(auth.credentials().to_json())
    scoped = Credentials.from_authorized_user_info(info, [DRIVE_FILE_SCOPE])
    try:
        scoped.refresh(Request())
    except Exception as exc:  # noqa: BLE001 - red o sesion revocada: el mensaje dice que hacer
        raise ColabError(f"No se pudo obtener el acceso a Drive: {exc}") from exc
    return str(scoped.token)


# ------------------------------------------------------------------ carpeta de AtlasGeo en Drive (desde el equipo)

def children(http: Any, parent: str) -> list[dict[str, Any]]:
    """Archivos y carpetas dentro de `parent` (los que AtlasGeo puede ver)."""
    items: list[dict[str, Any]] = []
    page: str | None = None
    while True:
        resp = http.get(DRIVE_FILES_URL, timeout=HTTP_TIMEOUT_S, params={
            "q": f"'{parent}' in parents and trashed=false", "fields": LIST_FIELDS, "pageSize": PAGE_SIZE,
            "pageToken": page})
        body = raise_for_google(resp, auth.quota_project())
        items += body.get("files") or []
        page = body.get("nextPageToken")
        if not page:
            return items


def folder_id(http: Any) -> str:
    """Id de Mi unidad/AtlasGeo-AI/colab (la crea si falta). Con drive.file solo se ven las carpetas que AtlasGeo creo."""
    parent = "root"
    for name in settings.DRIVE_FOLDER:
        found = next((f for f in children(http, parent) if f["name"] == name and f["mimeType"] == FOLDER_MIME), None)
        if found is None:
            resp = http.post(DRIVE_FILES_URL, params={"fields": "id"}, timeout=HTTP_TIMEOUT_S,
                             json={"name": name, "mimeType": FOLDER_MIME, "parents": [parent]})
            found = raise_for_google(resp, auth.quota_project())
        parent = found["id"]
    return parent


def list_saved() -> dict[str, Any]:
    """Archivos y carpetas (tambien las vacias) de la carpeta de Drive, por ruta relativa, y las carpetas que el
    usuario oculto en AtlasGeo."""
    http = auth.authorized_session()
    pending = [(folder_id(http), "")]
    files: list[dict[str, Any]] = []
    folders: list[str] = []
    while pending:
        parent, prefix = pending.pop()
        for item in children(http, parent):
            path = f"{prefix}{item['name']}"
            if item["mimeType"] == FOLDER_MIME:
                folders.append(path)
                pending.append((item["id"], path + "/"))
            else:
                files.append({"id": item["id"], "path": path, "size": int(item.get("size") or 0),
                              "modified": item.get("modifiedTime")})
    return {"folder": "/".join(settings.DRIVE_FOLDER), "files": sorted(files, key=lambda f: f["path"].lower()),
            "folders": sorted(folders, key=str.lower), "hidden": hidden_folders()}


def hidden_folders() -> list[str]:
    return list(settings.read_settings()["drive_hidden"])


def set_hidden(path: str, hidden: bool) -> list[str]:
    """Oculta (o vuelve a mostrar) una carpeta de Drive en AtlasGeo; en Drive no cambia nada."""
    folder = str(path or "").strip().strip("/")
    if not folder:
        raise ColabError("Indica la carpeta (su ruta dentro de la carpeta de Drive de AtlasGeo).")
    current = set(hidden_folders())
    current = current | {folder} if hidden else current - {folder}
    return settings.update_settings(drive_hidden=sorted(current))["drive_hidden"]


def _resolve(paths: list[str]) -> list[dict[str, Any]]:
    """Archivos de la carpeta de Drive que coinciden con `paths` (una carpeta trae todo lo que contiene)."""
    saved = list_saved()["files"]
    wanted = [clean_remote(p) for p in paths if str(p or "").strip()]
    if not wanted:
        raise ColabError("Indica que archivos traer de Drive (rutas de `colab_drive_list`).")
    chosen = [f for f in saved if any(f["path"] == w or f["path"].startswith(w + "/") for w in wanted)]
    missing = [w for w in wanted if not any(f["path"] == w or f["path"].startswith(w + "/") for f in saved)]
    if missing:
        raise ColabError(f"No estan en la carpeta de Drive: {', '.join(missing)}.")
    return chosen


# ------------------------------------------------------------------ transferencias

def _run_on_machine(runner: KernelRunner, params: dict[str, Any]) -> list[dict[str, Any]]:
    http = auth.authorized_session()
    params = {**params, "token": _scoped_token(), "project": auth.quota_project(), "folder": folder_id(http),
              "workdir": settings.WORKDIR}
    code = _MACHINE_CODE.substitute(folder_mime=FOLDER_MIME, chunk=STREAM_CHUNK_BYTES, page_size=PAGE_SIZE,
                                    marker=RESULT_MARKER, params=repr(json.dumps(params)))
    return result_of(runner.run_internal(code, TRANSFER_IDLE_S), "la transferencia con Drive")


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {"folder": "/".join(settings.DRIVE_FOLDER), "files": [r for r in rows if "error" not in r],
            "errors": [r for r in rows if "error" in r]}


def save(runner: KernelRunner, paths: list[str] | None = None) -> dict[str, Any]:
    """Guarda en Drive archivos o carpetas de la maquina (sin `paths`, toda la carpeta de trabajo). Un archivo que ya
    estaba igual no se vuelve a subir; uno que cambio queda como nueva version del mismo archivo de Drive."""
    rels = [clean_remote(p) for p in paths or [] if str(p or "").strip()]
    return _summary(_run_on_machine(runner, {"mode": "save", "paths": rels}))


def load(runner: KernelRunner, paths: list[str]) -> dict[str, Any]:
    """Trae archivos de la carpeta de Drive a la carpeta de trabajo de la maquina (no sobrescribe: agrega _2, _3...)."""
    items = [{"id": f["id"], "path": f["path"]} for f in _resolve(paths)]
    return _summary(_run_on_machine(runner, {"mode": "load", "items": items}))


def download(path: str, root: Path) -> dict[str, Any]:
    """Baja un archivo de la carpeta de Drive a <workspace>/outputs/colab/ (no sobrescribe)."""
    rel = clean_remote(path)
    item = next((f for f in list_saved()["files"] if f["path"] == rel), None)
    if item is None:
        raise ColabError(f"No esta en la carpeta de Drive: {path}.")
    target = free_path(settings.download_dest(root, rel))
    target.parent.mkdir(parents=True, exist_ok=True)
    resp = auth.authorized_session().get(f"{DRIVE_FILES_URL}/{item['id']}", params={"alt": "media"}, stream=True,
                                         timeout=HTTP_TIMEOUT_S)
    if not resp.ok:
        raise_for_google(resp, auth.quota_project())
    # A un .part y luego al nombre final: una descarga cortada no deja un archivo truncado con aspecto de producto.
    part = target.with_name(target.name + ".part")
    try:
        with resp, part.open("wb") as fh:
            for block in resp.iter_content(STREAM_CHUNK_BYTES):
                fh.write(block)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return {"path": str(target), "drive_path": rel, "size": target.stat().st_size}
