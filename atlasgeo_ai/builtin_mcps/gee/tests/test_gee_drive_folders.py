"""Carpeta de Drive de cada exportacion de Earth Engine: AtlasGeo-AI/GEE/<proceso>, con nombre unico en Drive."""

from __future__ import annotations

import itertools
import re
from typing import Any

from atlasgeo_ai.builtin_mcps.gee.engine import drive_folders as df


class FakeDrive:
    """Lo minimo de la API de Drive v3 que usa el modulo: carpetas con nombre y padres."""

    def __init__(self) -> None:
        self.folders: list[dict[str, Any]] = []
        self._ids = itertools.count(1)

    def add(self, name: str, parent: str = "root") -> str:
        fid = f"f{next(self._ids)}"
        self.folders.append({"id": fid, "name": name, "parents": [parent]})
        return fid

    def files(self) -> FakeDrive:
        return self

    def list(self, q: str, **_: Any) -> Any:
        name = re.search(r"name='([^']*)'", q)          # los nombres de estas pruebas no llevan comillas
        parent = re.search(r"'([^']+)' in parents", q)
        rows = [f for f in self.folders if (not name or f["name"] == name.group(1))
                and (not parent or parent.group(1) in f["parents"])]
        return _Exec({"files": [dict(f) for f in rows]})

    def create(self, body: dict[str, Any], **_: Any) -> Any:
        return _Exec({"id": self.add(body["name"], body["parents"][0])})


class _Exec:
    def __init__(self, value: Any) -> None:
        self.value = value

    def execute(self) -> Any:
        return self.value


def _path(drive: FakeDrive, name: str) -> list[str]:
    by_id = {f["id"]: f for f in drive.folders}
    node, out = next(f for f in drive.folders if f["name"] == name), []
    while node:
        out.insert(0, node["name"])
        node = by_id.get(node["parents"][0])
    return out


def test_crea_atlasgeo_gee_y_la_carpeta_del_proceso():
    drive = FakeDrive()
    assert df.export_folder(drive, "ndvi_pasco") == "ndvi_pasco"
    assert _path(drive, "ndvi_pasco") == ["AtlasGeo-AI", "GEE", "ndvi_pasco"]


def test_el_mismo_proceso_reutiliza_su_carpeta():
    drive = FakeDrive()
    df.export_folder(drive, "ndvi_pasco")
    assert df.export_folder(drive, "ndvi_pasco") == "ndvi_pasco"
    assert sum(f["name"] == "ndvi_pasco" for f in drive.folders) == 1


def test_nombre_que_ya_existe_fuera_de_atlasgeo_usa_otro():
    drive = FakeDrive()
    drive.add("ndvi_pasco", drive.add("Trabajos"))                 # carpeta ajena con el mismo nombre
    assert df.export_folder(drive, "ndvi_pasco") == "ndvi_pasco_2"
    assert _path(drive, "ndvi_pasco_2") == ["AtlasGeo-AI", "GEE", "ndvi_pasco_2"]


def test_usa_la_raiz_que_comparte_con_colab():
    drive = FakeDrive()
    drive.add("AtlasGeo-AI")                                       # otra raiz con el mismo nombre
    colab_root = drive.add("AtlasGeo-AI")
    drive.add("colab", colab_root)
    df.export_folder(drive, "cobertura")
    gee = next(f for f in drive.folders if f["name"] == "GEE")
    assert gee["parents"] == [colab_root]
