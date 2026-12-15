"""`atlasgeo gee assets` y `gee aoi`: los mismos servicios que la vista Earth Engine de la WebUI."""

from __future__ import annotations

from argparse import Namespace

import pytest

from atlasgeo_ai.commands import gee_cmd
from atlasgeo_ai.core import ux
from atlasgeo_ai.tools import gee_asset_upload, gee_assets, gee_inputs


@pytest.fixture()
def ee(monkeypatch):
    monkeypatch.setattr(gee_cmd, "_ee_or_fail", lambda: object())
    monkeypatch.setattr(gee_cmd, "_project", lambda: "mi-proyecto")


def test_assets_list(ee, monkeypatch, capsys):
    monkeypatch.setattr(gee_assets, "list_assets", lambda e, p, parent: {
        "assets": [{"kind": "Imagen", "id": "projects/mi-proyecto/assets/dem", "updated": "2026-12-01"}],
        "count": 1, "truncated": False})
    gee_cmd.cmd_assets(Namespace(assets_action="list", parent=""))
    out = capsys.readouterr().out
    assert "projects/mi-proyecto/assets/dem" in out and "1 asset(s)" in out


def test_assets_delete_pide_confirmacion(ee, monkeypatch, capsys):
    borrados = []
    monkeypatch.setattr(ux, "confirm", lambda msg: False)
    monkeypatch.setattr(gee_asset_upload, "delete_asset", lambda e, p, i: borrados.append(i) or {"deleted": i})
    gee_cmd.cmd_assets(Namespace(assets_action="delete", id="dem", yes=False))
    assert borrados == [] and "Cancelado" in capsys.readouterr().out
    gee_cmd.cmd_assets(Namespace(assets_action="delete", id="dem", yes=True))
    assert borrados == ["dem"]


def test_assets_error_sale_con_mensaje(ee, monkeypatch):
    monkeypatch.setattr(gee_asset_upload, "upload_asset", lambda *a: {"error": "ya existe"})
    with pytest.raises(SystemExit, match="ya existe"):
        gee_cmd.cmd_assets(Namespace(assets_action="upload", archivo="x.geojson", nombre="", bucket=""))


def test_aoi_set_exige_un_archivo_del_workspace(monkeypatch, tmp_path):
    monkeypatch.setattr(gee_inputs, "context_path", lambda ws: tmp_path / "ctx.json")
    fuera = tmp_path / "fuera.geojson"
    fuera.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="dentro de un workspace"):
        gee_cmd.cmd_aoi(Namespace(aoi_action="set", archivo=str(fuera), filtro="", workspace="w"))


def test_aoi_workspace_no_registrado(monkeypatch):
    monkeypatch.setattr(gee_inputs, "context_path", lambda ws: None)
    with pytest.raises(SystemExit, match="no registrado"):
        gee_cmd.cmd_aoi(Namespace(aoi_action="show", workspace="nada"))
