# ==============================================================================
# SCRIPT_ID: tools_config_vacia_tests
# DESCRIPTION: Regresion: un atlasgeo_config.json VACIO (recien creado por el perfil) no es corrupcion: se lee como
#   configuracion por defecto y no se aparta como .corrupt. El perfil nuevo lo crea como JSON valido.
# INPUTS: {}
# OUTPUTS: {"asserts": "sin ConfigCorruptError"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai import paths  # noqa: E402
from atlasgeo_ai.tools import config_store  # noqa: E402


def test_archivo_vacio_no_es_corrupcion(tmp_path, monkeypatch):
    cfg = tmp_path / "atlasgeo_config.json"
    cfg.write_text("", encoding="utf-8")
    monkeypatch.setattr(config_store, "CONFIG_PATH", cfg)
    data = config_store.AtlasConfig().load()
    assert isinstance(data, dict) and "skills" in data
    assert not list(tmp_path.glob("*.corrupt-*"))


def test_json_roto_sigue_siendo_corrupcion(tmp_path, monkeypatch):
    cfg = tmp_path / "atlasgeo_config.json"
    cfg.write_text("{no es json", encoding="utf-8")
    monkeypatch.setattr(config_store, "CONFIG_PATH", cfg)
    with pytest.raises(config_store.ConfigCorruptError):
        config_store.AtlasConfig().load()


def test_perfil_nuevo_crea_config_valida(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    paths.ensure_user_environment()
    assert (tmp_path / "perfil" / "atlasgeo_config.json").read_text(encoding="utf-8").strip() == "{}"
