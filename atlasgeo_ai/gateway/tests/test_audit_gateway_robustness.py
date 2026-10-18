# ==============================================================================
# SCRIPT_ID: gateway_audit_robustness_tests
# DESCRIPTION: Auditoria de seguridad/robustez del gateway: tope de memoria de
#   las consultas SpatiaLite (zeroblob/printf), catalogo de workspace con
#   entradas hostiles (path traversal), pathguard con NUL/ruta vacia, nombre de
#   workspace con '..' al crear, y workspace_catalog con catalogo corrupto.
# INPUTS: {}
# OUTPUTS: {"asserts": "regresiones de la auditoria"}
# DEPENDENCIES: [pytest, aiosqlite]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import local_tools as lt  # noqa: E402
from atlasgeo_ai.gateway import pathguard, spatial, workspace  # noqa: E402


def _plain_db(path: Path, rows: int = 3) -> Path:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    con.executemany("INSERT INTO t (v) VALUES (?)", [(f"v{i}",) for i in range(rows)])
    con.commit()
    con.close()
    return path


# --------------------------------------------------------------- spatial: RAM

def test_valor_gigante_se_rechaza_sin_consumir_memoria(tmp_path):
    db = _plain_db(tmp_path / "a.sqlite")
    with pytest.raises(Exception) as exc:
        asyncio.run(spatial.query(str(db), "SELECT zeroblob(900000000) FROM t", is_select=True, limit=500))
    assert "too big" in str(exc.value).lower() or "length" in str(exc.value).lower()


def test_printf_gigante_tambien(tmp_path):
    db = _plain_db(tmp_path / "a.sqlite")
    with pytest.raises(Exception):
        asyncio.run(spatial.query(str(db), "SELECT hex(zeroblob(150000000)) FROM t", is_select=True))


def test_resultado_acumulado_se_recorta(tmp_path, monkeypatch):
    monkeypatch.setattr(spatial, "MAX_RESULT_BYTES", 1000)
    db = _plain_db(tmp_path / "a.sqlite", rows=300)
    res = asyncio.run(spatial.query(str(db), "SELECT hex(zeroblob(200)) AS h FROM t", is_select=True, limit=500))
    assert res["truncated"] is True
    assert 0 < len(res["rows"]) < 300


def test_consulta_normal_no_se_ve_afectada(tmp_path):
    db = _plain_db(tmp_path / "a.sqlite", rows=10)
    res = asyncio.run(spatial.query(str(db), "SELECT id, v FROM t ORDER BY id", is_select=True, limit=5))
    assert len(res["rows"]) == 5 and res["truncated"] is True


def test_funcion_de_archivo_spatialite_no_llega_al_motor(tmp_path):
    db = _plain_db(tmp_path / "a.sqlite")
    with pytest.raises(ValueError):
        asyncio.run(spatial.query(str(db), "SELECT BlobToFile(x'00', 'x.bin')", is_select=True))


# ---------------------------------------------- spatial: catalogo hostil

def _fake_ws(monkeypatch, root: Path, catalog: dict):
    monkeypatch.setattr(workspace, "active_workspaces", lambda: ["ws"])
    monkeypatch.setattr(workspace, "_workspace_root", lambda name: root)
    monkeypatch.setattr(workspace, "get_catalog", lambda name: catalog)


def test_workspace_dbs_ignora_entradas_que_salen_del_workspace(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    _plain_db(root / "ok.sqlite")
    outside = _plain_db(tmp_path / "secreto.sqlite")
    cat = {"catalog": {"bases_datos_espaciales": [
        {"path": "ok.sqlite", "size": 1},
        {"path": "../secreto.sqlite", "size": 1},
        {"path": str(outside), "size": 1},
    ]}}
    _fake_ws(monkeypatch, root, cat)
    dbs = spatial.workspace_dbs()
    assert list(dbs) == ["ws:ok"]
    monkeypatch.setattr(spatial, "registered_dbs", lambda: {})
    with pytest.raises(ValueError):
        spatial.resolve_db_path("ws:secreto")


def test_workspace_dbs_tolera_entradas_corruptas(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    _plain_db(root / "ok.sqlite")
    cat = {"catalog": {"bases_datos_espaciales": [None, {"size": 3}, {"path": 5}, {"path": "ok.sqlite"}]}}
    _fake_ws(monkeypatch, root, cat)
    assert list(spatial.workspace_dbs()) == ["ws:ok"]


def test_workspace_dbs_catalogo_sin_clave_catalog(tmp_path, monkeypatch):
    _fake_ws(monkeypatch, tmp_path, {"name": "x"})
    assert spatial.workspace_dbs() == {}


# --------------------------------------------------------------- pathguard

def test_pathguard_ruta_con_nul_no_lanza(monkeypatch):
    monkeypatch.setattr(pathguard, "_roots", lambda: {"w": Path.cwd().resolve()})
    assert pathguard.within_workspace("a\x00b") is False
    assert pathguard.workspace_containing("\x00") is None


def test_pathguard_workspace_con_ruta_vacia_no_convierte_cwd_en_workspace(monkeypatch):
    class _Cfg:
        def list_workspaces(self):
            return {"vacio": {"path": ""}, "nulo": {"path": None}, "num": {"path": 5}}

    import atlasgeo_ai.tools.config_store as cs

    monkeypatch.setattr(cs, "AtlasConfig", lambda: _Cfg())
    assert pathguard._roots() == {}
    assert pathguard.within_workspace(Path.cwd()) is False


def test_pathguard_traversal_con_dotdot(tmp_path, monkeypatch):
    root = tmp_path / "w"
    root.mkdir()
    monkeypatch.setattr(pathguard, "_roots", lambda: {"w": root.resolve()})
    assert pathguard.within_workspace(root / "a" / "b.tif")
    assert not pathguard.within_workspace(root / ".." / "otro.tif")
    assert not pathguard.within_workspace(root, allow_root=False)


# --------------------------------------------------------------- workspace

@pytest.mark.parametrize("name", ["../fuera", "a/b", "a\\b", "..", "x\x00y"])
def test_add_workspace_create_rechaza_nombres_con_separadores(tmp_path, name):
    with pytest.raises(ValueError):
        workspace.add_workspace(name, str(tmp_path), create=True, refresh=False)
    assert not (tmp_path.parent / "fuera").exists()


def test_scan_folder_respeta_tope_de_archivos(tmp_path, monkeypatch):
    for i in range(30):
        (tmp_path / f"f{i}.txt").write_text("x")
    monkeypatch.setenv(workspace.ENV_SCAN_MAX_FILES, "10")
    cat, truncated = workspace.scan_folder_ex(tmp_path)
    assert truncated and sum(len(v) for v in cat.values()) == 10


# ----------------------------------------------------- workspace_catalog

def _catalog_call(monkeypatch, data, **args):
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws")
    monkeypatch.setattr(workspace, "get_catalog", lambda name: data)
    return asyncio.run(lt._handle_workspace_catalog({"workspace": "ws", **args}))


def test_workspace_catalog_max_files_invalido(tmp_path, monkeypatch):
    data = {"path": str(tmp_path), "catalog": {"rasters": [{"path": f"r{i}.tif", "size": 1} for i in range(20)]}}
    for bad in ("abc", None, -3, [1], 1e30):
        res = _catalog_call(monkeypatch, data, max_files=bad, category="rasters")
        assert res["isError"] is False
        payload = json.loads(res["content"][0]["text"])
        assert payload["catalogo"]["rasters"]["total"] == 20
    res = _catalog_call(monkeypatch, data, max_files=2, category="rasters")
    assert len(json.loads(res["content"][0]["text"])["catalogo"]["rasters"]["archivos"]) == 2


def test_workspace_catalog_json_valido_pero_corrupto(tmp_path, monkeypatch):
    for data in (
        {"path": str(tmp_path)},                                         # sin "catalog"
        {"path": str(tmp_path), "catalog": [1, 2]},                      # catalog no es dict
        {"path": str(tmp_path), "catalog": {"rasters": [None, 5, {"size": 1}, {"path": "a.tif"}]}},
        {"catalog": {"rasters": "no-lista"}},                            # sin path
    ):
        res = _catalog_call(monkeypatch, data)
        assert res["isError"] is False
        json.loads(res["content"][0]["text"])
