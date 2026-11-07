# ==============================================================================
# SCRIPT_ID: postgis_binding_tests
# DESCRIPTION: El MCP de PostGIS (14 tools) arranca con la conexion registrada en la WebUI/CLI, sin editar .env.
# INPUTS: {}
# OUTPUTS: {"asserts": "eleccion de la conexion, variables del proceso hijo, respeto al .env"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest

from atlasgeo_ai.gateway import config


class FakeCfg:
    conns: dict = {}
    default: str = ""

    def list_postgis_conns(self):
        return self.conns

    def load(self):
        return {"postgis_default": self.default}


@pytest.fixture()
def cfg(monkeypatch):
    for k in ("POSTGRES_DB", "POSTGRES_HOST", "ATLASGEO_POSTGIS_CONN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("atlasgeo_ai.tools.config_store.AtlasConfig", FakeCfg)
    FakeCfg.conns, FakeCfg.default = {}, ""
    return FakeCfg


def _conn(host="localhost", db="d", password="s3cr3t"):
    return {"host": host, "port": 5432, "user": "postgres", "dbname": db, "password": password}


def test_sin_env_ni_conexiones_no_se_registra(cfg):
    assert config._postgis_binding() is None


def test_una_conexion_registrada_basta_para_cargar_las_14_tools(cfg):
    cfg.conns = {"prueba12": _conn(db="prueba12")}
    name, env = config._postgis_binding()
    assert name == "prueba12"
    assert env["POSTGRES_DB"] == "prueba12" and env["POSTGRES_HOST"] == "localhost" and env["POSTGRES_PASSWORD"] == "s3cr3t"
    spec = next(s for s in config.get_server_registry() if s.name == "postgis")
    assert "prueba12" in spec.description and spec.env["POSTGRES_DB"] == "prueba12"


def test_el_env_del_proyecto_manda_sobre_la_conexion_registrada(cfg, monkeypatch):
    cfg.conns = {"otra": _conn(db="otra")}
    monkeypatch.setenv("POSTGRES_DB", "desde_env")
    assert config._postgis_binding() == (".env", {})


def test_eleccion_explicita_y_preferencia_por_bases_que_no_son_supabase(cfg, monkeypatch):
    cfg.conns = {"a_nube": _conn(host="aws-0-us.pooler.supabase.com", db="postgres"), "z_local": _conn(db="local")}
    assert config._postgis_binding()[0] == "z_local"                  # no se ata a Supabase salvo que se pida
    cfg.default = "a_nube"
    assert config._postgis_binding()[0] == "a_nube"                   # postgis_default del perfil
    monkeypatch.setenv("ATLASGEO_POSTGIS_CONN", "z_local")
    assert config._postgis_binding()[0] == "z_local"                  # la variable de entorno gana
    monkeypatch.setenv("ATLASGEO_POSTGIS_CONN", "no_existe")
    assert config._postgis_binding()[0] == "a_nube"                   # nombre invalido: cae al default del perfil
