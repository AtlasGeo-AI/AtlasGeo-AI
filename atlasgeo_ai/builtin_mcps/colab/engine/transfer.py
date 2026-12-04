# ==============================================================================
# SCRIPT_ID: colab_transfer
# DESCRIPTION: Archivos entre el equipo y la maquina de Colab por la API de contenidos de Jupyter: listar la carpeta
#   de trabajo del kernel, subir por trozos (archivos grandes sin cargarlos enteros) y bajar productos. Las rutas
#   remotas son relativas a la carpeta de trabajo del kernel (bootstrap.WORKDIR).
# INPUTS: {"local": "ruta del equipo", "remote": "ruta relativa a la carpeta de trabajo del kernel"}
# OUTPUTS: {"dict": "nombre, ruta, tamano"}
# DEPENDENCIES: [requests]
# EPSG_TARGET: n/a
# ==============================================================================
"""Subir y bajar archivos de la maquina de Colab."""

from __future__ import annotations

import base64
import posixpath
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

from atlasgeo_ai.builtin_mcps.colab.engine.bootstrap import WORKDIR
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.colab.engine.kernel import CLIENT_AGENT, CLIENT_HEADER, PROXY_HEADER, PROXY_PARAM

CHUNK_BYTES = 8 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 1024 * 1024 * 1024     # bajar por contenidos carga el archivo en memoria: mas grande, por Drive
TIMEOUT = (30, 600)


def clean_remote(remote: str) -> str:
    """Ruta remota relativa y sin salir de la carpeta de trabajo."""
    path = posixpath.normpath("/" + str(remote or "").replace("\\", "/").strip()).lstrip("/")
    if path in ("", "."):
        return ""
    if path.startswith(".."):
        raise ColabError("La ruta remota debe quedar dentro de la carpeta de trabajo de Colab.")
    return path


class Contents:
    """API de contenidos del servidor Jupyter de la maquina (con el token del proxy)."""

    def __init__(self, url: str, token: str, http: Any = requests) -> None:
        self._url = url.rstrip("/")
        self._token = token
        self._http = http
        self._base: str | None = None

    def _request(self, method: str, api_path: str, **kwargs: Any) -> Any:
        headers = {PROXY_HEADER: self._token, CLIENT_HEADER: CLIENT_AGENT}
        params = {PROXY_PARAM: self._token, **kwargs.pop("params", {})}
        try:
            return self._http.request(method, f"{self._url}/api/contents/{quote(api_path)}", headers=headers,
                                      params=params, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as exc:
            raise ColabError(f"No se pudo contactar la maquina de Colab: {exc}") from exc

    def base(self) -> str:
        """Carpeta de trabajo del kernel vista desde la raiz del servidor Jupyter (la raiz puede ser / o /content)."""
        if self._base is None:
            work = WORKDIR.strip("/")                       # content/atlasgeo
            probe = self._request("GET", work, params={"content": "0"})
            self._base = work if probe.status_code == 200 else posixpath.relpath(WORKDIR, "/content")
        return self._base

    def _api_path(self, remote: str) -> str:
        rel = clean_remote(remote)
        return posixpath.join(self.base(), rel) if rel else self.base()

    def list(self, remote: str = "") -> list[dict[str, Any]]:
        resp = self._request("GET", self._api_path(remote), params={"content": "1"})
        if resp.status_code == 404:
            raise ColabError(f"No existe '{remote or '.'}' en la maquina de Colab.")
        if not resp.ok:
            raise ColabError(f"No se pudo listar '{remote or '.'}' ({resp.status_code}).")
        body = resp.json()
        items = body.get("content") if body.get("type") == "directory" else [body]
        base = self.base()
        return sorted(({"name": i.get("name"), "path": posixpath.relpath(i.get("path", ""), base),
                        "type": i.get("type"), "size": i.get("size"), "modified": i.get("last_modified")}
                       for i in items or []), key=lambda i: (i["type"] != "directory", str(i["name"]).lower()))

    def upload(self, local: Path, remote: str = "") -> dict[str, Any]:
        """Sube `local` (por trozos) a `remote` (por defecto, su nombre en la carpeta de trabajo)."""
        local = Path(local)
        if not local.is_file():
            raise ColabError(f"No existe el archivo {local}.")
        api_path = self._api_path(remote or local.name)
        self._ensure_parent(api_path)
        size = local.stat().st_size
        chunked = size > CHUNK_BYTES            # Jupyter: trozo 1 crea, los siguientes anexan, -1 es el ultimo
        with open(local, "rb") as fh:
            chunk_no = 0
            while True:
                data = fh.read(CHUNK_BYTES)
                chunk_no += 1
                last = fh.tell() >= size
                body = {"name": posixpath.basename(api_path), "path": api_path, "type": "file", "format": "base64",
                        "content": base64.b64encode(data).decode("ascii")}
                if chunked:
                    body["chunk"] = -1 if last else chunk_no
                resp = self._request("PUT", api_path, json=body)
                if resp.status_code not in (200, 201):
                    raise ColabError(f"No se pudo subir {local.name} ({resp.status_code}): {resp.text[:200]}")
                if last:
                    break
        return {"name": local.name, "remote": posixpath.relpath(api_path, self.base()), "size": size}

    def _ensure_parent(self, api_path: str) -> None:
        """Crea las subcarpetas remotas que falten (Jupyter no las crea al guardar un archivo)."""
        base = self.base()
        parent = posixpath.dirname(api_path)
        if parent == base or not parent.startswith(base):
            return
        current = base
        for part in posixpath.relpath(parent, base).split("/"):
            current = posixpath.join(current, part)
            resp = self._request("PUT", current, json={"type": "directory"})
            if resp.status_code not in (200, 201, 409):
                raise ColabError(f"No se pudo crear la carpeta remota '{current}' ({resp.status_code}).")

    def download(self, remote: str, dest: Path) -> dict[str, Any]:
        """Baja `remote` a `dest` (archivo). No sobrescribe: si existe, agrega un sufijo numerico."""
        api_path = self._api_path(remote)
        meta = self._request("GET", api_path, params={"content": "0"})
        if meta.status_code == 404:
            raise ColabError(f"No existe '{remote}' en la maquina de Colab.")
        info = meta.json() if meta.ok else {}
        if info.get("type") == "directory":
            raise ColabError(f"'{remote}' es una carpeta: comprimela en Colab (shutil.make_archive) y baja el .zip.")
        if int(info.get("size") or 0) > MAX_DOWNLOAD_BYTES:
            raise ColabError("El archivo supera 1 GB: guardalo en Drive desde Colab y bajalo desde ahi.")
        resp = self._request("GET", api_path, params={"content": "1", "format": "base64", "type": "file"})
        if not resp.ok:
            raise ColabError(f"No se pudo bajar '{remote}' ({resp.status_code}).")
        target = _free_path(Path(dest))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(resp.json().get("content") or ""))
        return {"remote": clean_remote(remote), "path": str(target), "size": target.stat().st_size}

    def delete(self, remote: str) -> None:
        resp = self._request("DELETE", self._api_path(remote))
        if resp.status_code not in (200, 204):
            raise ColabError(f"No se pudo borrar '{remote}' ({resp.status_code}).")


def _free_path(path: Path) -> Path:
    """`path` o, si ya existe, `<nombre>_2.<ext>`, `<nombre>_3.<ext>`... (los productos nunca se sobrescriben)."""
    if not path.exists():
        return path
    n = 2
    while (candidate := path.with_name(f"{path.stem}_{n}{path.suffix}")).exists():
        n += 1
    return candidate
