# ==============================================================================
# SCRIPT_ID: db_store_tests
# DESCRIPTION: Crear bases (GeoPackage, SpatiaLite, Geodatabase) en el workspace y guardar capas como tablas, sin
#   ningun programa: modulo, tools del gateway (db_create / db_save_layers), CLI y uso desde una receta
#   (crear -> guardar, reemplazo solo con confirmacion, nunca en una base global).
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/db_store.py, gateway, CLI spatialite create/save, recipe_runner"}
# DEPENDENCIES: [pytest, geopandas, pyogrio, fiona]
# EPSG_TARGET: 32718 (datos de prueba)
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import pyogrio
import pytest
from shapely.geometry import box

from atlasgeo_ai.tools import config_store, db_store, recipe_runner, recipes


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    root = tmp_path / "ws"
    (root / "outputs").mkdir(parents=True)
    capa = root / "outputs" / "clases.geojson"
    gpd.GeoDataFrame({"clase": [1, 2]}, geometry=[box(0, 0, 1, 1), box(1, 1, 2, 2)], crs="EPSG:32718").to_file(capa)
    return {"name": "ws1", "path": str(root), "epsg": 32718, "capa": str(capa)}


@pytest.mark.parametrize("fmt, ext", [("gpkg", ".gpkg"), ("spatialite", ".sqlite"), ("gdb", ".gdb")])
def test_crear_guardar_y_reemplazar(ws, fmt, ext):
    from atlasgeo_ai.gateway import spatial

    res = db_store.create(fmt, "resultados", ws)
    path = Path(ws["path"]) / "outputs" / f"resultados{ext}"
    assert Path(res["path"]) == path and path.exists() and not res["existed"]
    assert (res["db"] == "resultados") == (fmt != "gdb")                   # la .gdb se registra con su 1.a capa
    saved = db_store.save_layers(str(path), [{"path": ws["capa"], "name": "ndvi clases"}], ws)
    assert saved["layers"][0] == {"name": "ndvi_clases", "features": 2, "source": ws["capa"], "epsg": 32718}
    assert saved["db"] in spatial.registered_dbs() and [r[0] for r in pyogrio.list_layers(path)] == ["ndvi_clases"]
    with pytest.raises(db_store.StoreError, match="confirma para reemplazarlas"):
        db_store.save_layers(str(path), [{"path": ws["capa"], "name": "ndvi clases"}], ws)
    db_store.save_layers(saved["db"], [{"path": ws["capa"], "name": "ndvi clases"}], ws, confirm_destructive=True)
    assert len(gpd.read_file(path, layer="ndvi_clases")) == 2
    assert db_store.create(fmt, "resultados", ws)["existed"]


def test_no_escribe_en_bases_globales(ws, tmp_path):
    from atlasgeo_ai.tools.resources import add_spatial_db

    externa = tmp_path / "global.gpkg"
    gpd.read_file(ws["capa"]).to_file(externa, layer="distritos")
    add_spatial_db("vectores", str(externa))
    for destino in ("vectores", str(externa)):
        with pytest.raises(db_store.StoreError, match="solo lectura"):
            db_store.save_layers(destino, [{"path": ws["capa"]}], ws)
    with pytest.raises(db_store.StoreError, match="formato desconocido"):
        db_store.create("shp", "x", ws)


def test_tools_del_gateway_y_cli(ws, monkeypatch, capsys):
    from atlasgeo_ai.commands import db_cmd
    from atlasgeo_ai.gateway import local_tools, pathguard, workspace

    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws1")
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": Path(ws["path"])})
    monkeypatch.setattr(workspace, "read_workspace_meta", lambda root: {"epsg": 32718})
    created = json.loads(asyncio.run(local_tools._handle_db_create({"format": "gdb", "name": "Mi GDB"}))
                         ["content"][0]["text"])
    assert created["path"].endswith("Mi_GDB.gdb")
    saved = json.loads(asyncio.run(local_tools._handle_db_save_layers(
        {"db": created["path"], "layers": [{"path": ws["capa"], "name": "zonas"}]}))["content"][0]["text"])
    assert saved["layers"][0]["features"] == 2
    db_cmd.spatialite_create(SimpleNamespace(nombre="cli", formato="spatialite", workspace="ws1"))
    db_cmd.spatialite_save(SimpleNamespace(base="cli", capa=[f"{ws['capa']}=zonas"], workspace="ws1", reemplazar=False))
    out = capsys.readouterr().out
    assert "Base creada" in out and "zonas: 2 entidades" in out


def test_receta_crea_la_base_y_guarda_los_resultados(ws):
    steps = [{"id": "base", "tool": "db_create", "arguments": {"format": "gpkg", "name": "salidas"}},
             {"id": "guardar", "tool": "db_save_layers",
              "arguments": {"db": "${steps.base.path}", "layers": [{"path": ws["capa"], "name": "clases"}]}}]
    recipe = {recipes.FORMAT_KEY: 1, "steps": steps, "layout": {"links": [["base", "guardar"]]}}
    workspace = {k: ws[k] for k in ("name", "path", "epsg")}

    async def call(tool, args):
        handler = {"db_create": lambda a: db_store.create(a["format"], a["name"], workspace),
                   "db_save_layers": lambda a: db_store.save_layers(a["db"], a["layers"], workspace,
                                                                    confirm_destructive=bool(a.get("confirm_destructive")))}
        try:
            return handler[tool](args), None
        except db_store.StoreError as exc:
            return None, str(exc)

    async def go(overwrite=False):
        job = recipe_runner.start("db", recipe, {}, workspace, call=call, route_of=lambda t: None, overwrite=overwrite)
        task = recipe_runner._TASKS.get(job["job_id"])
        if task is not None:
            await task
        return recipe_runner.status(job["job_id"])

    assert asyncio.run(go())["state"] == "done"
    again = asyncio.run(go())                                              # la tabla ya existe: pide confirmacion
    assert again["state"] == "error" and "confirma" in again["error"]
    assert asyncio.run(go(overwrite=True))["state"] == "done"              # «reemplazar las salidas» al ejecutar


def test_base_en_otro_workspace(ws, tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import local_tools, pathguard, workspace

    otro = tmp_path / "otro"
    otro.mkdir()
    roots = {"ws1": Path(ws["path"]), "otro": otro}
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws1")
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: roots)
    monkeypatch.setattr(workspace, "read_workspace_meta", lambda root: {"epsg": 32718})
    created = json.loads(asyncio.run(local_tools._handle_db_create(
        {"format": "gpkg", "name": "compartida", "target_workspace": "otro"}))["content"][0]["text"])
    assert Path(created["path"]) == otro / "outputs" / "compartida.gpkg"
    saved = db_store.save_layers(created["path"], [{"path": ws["capa"], "name": "zonas"}], ws)   # desde ws1
    assert saved["layers"][0]["features"] == 2
    res = asyncio.run(local_tools._handle_db_create({"format": "gpkg", "name": "x", "target_workspace": "nada"}))
    assert res["isError"] and "no existe el workspace 'nada'" in res["content"][0]["text"]


def test_caja_workspace_copia_una_gdb(ws, tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import pathguard

    destino = tmp_path / "destino"
    destino.mkdir()
    monkeypatch.setattr(pathguard, "workspace_roots", lambda: {"ws1": Path(ws["path"]), "destino": destino})
    gdb = db_store.create("gdb", "entrega", ws)["path"]
    db_store.save_layers(gdb, [{"path": ws["capa"], "name": "zonas"}], ws)
    steps = [{"id": "copia", "tool": "atlas_control", "control": "workspace", "workspace": "destino",
              "artifact": gdb, "arguments": {}}]
    recipe = {recipes.FORMAT_KEY: 1, "steps": steps, "layout": {"links": []}}

    async def call(tool, args):
        return {}, None

    async def go():
        job = recipe_runner.start("copia", recipe, {}, {k: ws[k] for k in ("name", "path", "epsg")}, call=call,
                                  route_of=lambda t: None)
        task = recipe_runner._TASKS.get(job["job_id"])
        if task is not None:
            await task
        return recipe_runner.status(job["job_id"])

    st = asyncio.run(go())
    assert st["state"] == "done", st
    copied = Path(recipe_runner.previous_results(st["job_id"])["copia"]["path"])
    assert copied.is_dir() and copied.is_relative_to(destino) and [r[0] for r in pyogrio.list_layers(copied)] == ["zonas"]
