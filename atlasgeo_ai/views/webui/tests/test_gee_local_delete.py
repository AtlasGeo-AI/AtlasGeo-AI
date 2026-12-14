"""Borrar un asset local desde la vista GEE: solo vectores dentro de un workspace activo."""
from __future__ import annotations

import asyncio
import json

from atlasgeo_ai.views.webui.routes import gee as r


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(r, "workspace_roots", lambda **k: {"ws": tmp_path.resolve()})
    from atlasgeo_ai.workspaces import workspace as ws
    monkeypatch.setattr(ws, "refresh_workspace", lambda name: {})
    from atlasgeo_ai.tools import gee_recipes
    monkeypatch.setattr(gee_recipes, "load_context", lambda w="": {"aoi": None})


def _call(ws, path):
    res = asyncio.run(r.api_gee_workspace_vector_delete(ws, path))
    return res.status_code, json.loads(res.body)


def test_borra_el_shapefile_con_sus_archivos(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    for ext in (".shp", ".dbf", ".shx", ".prj"):
        (tmp_path / f"a{ext}").write_text("x")
    (tmp_path / "otro.shp").write_text("x")
    code, body = _call("ws", "a.shp")
    assert code == 200 and sorted(body["deleted"]) == ["a.dbf", "a.prj", "a.shp", "a.shx"]
    assert (tmp_path / "otro.shp").exists() and not (tmp_path / "a.dbf").exists()


def test_rechaza_lo_que_no_es_vector_o_sale_del_workspace(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    (tmp_path / "datos.csv").write_text("x")
    outside = tmp_path.parent / "fuera.geojson"
    outside.write_text("{}")
    assert _call("ws", "datos.csv")[0] == 400
    assert _call("ws", "../fuera.geojson")[0] == 400 and outside.exists()
    assert _call("inactivo", "a.shp")[0] == 400
