# ==============================================================================
# SCRIPT_ID: correcciones_auditoria_tests
# DESCRIPTION: Regresion de las correcciones posteriores a la auditoria: workspace
#   existente no queda como "creado", tope de
#   bytes en PostGIS, zip bomb de ODM y logger sin perfil escribible.
# INPUTS: {}
# OUTPUTS: {"asserts": "regresion"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path

import pytest


def test_workspace_en_carpeta_existente_no_queda_creado(tmp_path, monkeypatch):
    from atlas_ai.gateway import workspace
    from atlas_ai.tools import config_store

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    datos = tmp_path / "mis_datos"
    datos.mkdir()
    (datos / "importante.txt").write_text("x", encoding="utf-8")
    rep = workspace.add_workspace("mis_datos", str(datos), create=True, origen="creado")
    assert config_store.AtlasConfig().list_workspaces()["mis_datos"].get("origen") != "creado"


def test_postgis_corta_por_bytes_acumulados():
    from atlas_ai.gateway import postgis

    class Rec(dict):
        pass

    class FakeConn:
        def cursor(self, query, *params, prefetch=50):
            async def gen():
                for _ in range(500):
                    yield Rec(x="a" * (8 * 1024 * 1024))
            return gen()

        def transaction(self, readonly=False):
            class T:
                async def __aenter__(s): return s
                async def __aexit__(s, *a): return False
            return T()

    class FakePool:
        def acquire(self):
            class A:
                async def __aenter__(s): return FakeConn()
                async def __aexit__(s, *a): return False
            return A()

    async def fake_pool(name):
        return FakePool()

    orig = postgis._pool
    postgis._pool = fake_pool
    try:
        rows = asyncio.run(postgis.execute("c", "select 1"))
    finally:
        postgis._pool = orig
    assert len(rows) < 20          # 64 MB / 8 MB por fila, no las 500


def test_odm_rechaza_zip_bomb(tmp_path, monkeypatch):
    from atlas_ai.builtin_mcps.odm import server as odm

    monkeypatch.setattr(odm, "_MAX_UNZIPPED_BYTES", 100)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("grande.bin", b"0" * 10_000)

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(odm.urlrequest, "urlopen", lambda *a, **k: Resp(buf.getvalue()))
    res = odm._download_zip("http://x/task/1/download/all.zip", "", str(tmp_path / "out"))
    assert "zip bomb" in res["error"] and not (tmp_path / "out" / "grande.bin").exists()


def test_logger_sin_perfil_escribible_no_revienta(monkeypatch):
    import logging

    from atlas_ai import builtin_mcps

    def boom(*a, **k):
        raise PermissionError("solo lectura")

    monkeypatch.setattr(builtin_mcps.os, "makedirs", boom)
    logging.getLogger("t_sin_log").handlers.clear()
    assert builtin_mcps.get_logger("t_sin_log", server_name="x") is not None


def test_migracion_notas_conectadas_se_limpia_y_avisa(tmp_path, monkeypatch):
    from atlas_ai.tools import config_store, knowledge

    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    cfg = config_store.AtlasConfig()
    data = cfg.load()
    data["external_notes"] = ["D:/Notas/MiBoveda"]
    cfg.save(data)
    assert knowledge.drop_legacy_external_notes() == ["D:/Notas/MiBoveda"]
    assert "external_notes" not in config_store.AtlasConfig().load()
    assert knowledge.drop_legacy_external_notes() == []          # idempotente
