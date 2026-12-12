"""Las contraseñas y tokens de atlasgeo_config.json se guardan cifrados (DPAPI) y se usan en claro."""

from __future__ import annotations

import json
import os

import pytest

from atlasgeo_ai.core import secret_store
from atlasgeo_ai.tools import config_store

windows = pytest.mark.skipif(os.name != "nt", reason="DPAPI solo existe en Windows")


@windows
def test_protect_y_unprotect_ida_y_vuelta():
    cifrado = secret_store.protect("clave@123:/#%")
    assert cifrado.startswith(secret_store.PREFIX) and "clave" not in cifrado
    assert secret_store.unprotect(cifrado) == "clave@123:/#%"
    assert secret_store.unprotect("sin cifrar") == "sin cifrar"          # archivos de antes
    assert secret_store.unprotect(secret_store.PREFIX + "basura") == ""   # ilegible: se pide de nuevo, no revienta


@windows
def test_la_config_guarda_cifrado_y_devuelve_en_claro(tmp_path, monkeypatch):
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "atlasgeo_config.json")
    cfg = config_store.AtlasConfig()
    data = cfg.load()
    data["postgis_conns"] = {"local": {"host": "h", "port": 5432, "user": "u", "password": "s3cr3t",
                                       "password_env": "", "dbname": "d"}}
    data["supabase_mcp"] = {"token": "sbp_0123456789abcdef", "project_ref": "abc"}
    cfg.save(data)
    en_disco = (tmp_path / "atlasgeo_config.json").read_text(encoding="utf-8")
    assert "s3cr3t" not in en_disco and "sbp_0123456789abcdef" not in en_disco
    assert '"host": "h"' in en_disco and '"project_ref": "abc"' in en_disco      # lo que no es secreto, legible
    leido = config_store.AtlasConfig().load()
    assert leido["postgis_conns"]["local"]["password"] == "s3cr3t"
    assert leido["supabase_mcp"]["token"] == "sbp_0123456789abcdef"
    assert data["postgis_conns"]["local"]["password"] == "s3cr3t"                # no muta lo que se paso a save()


def test_las_referencias_a_variables_no_se_cifran():
    out = secret_store.transform({"password_env": "PG_PASS", "token_env": "SB"}, lambda v: "X")
    assert out == {"password_env": "PG_PASS", "token_env": "SB"}


def test_un_archivo_viejo_sin_cifrar_se_sigue_leyendo(tmp_path, monkeypatch):
    path = tmp_path / "atlasgeo_config.json"
    path.write_text(json.dumps({"postgis_conns": {"a": {"password": "plano"}}}), encoding="utf-8")
    monkeypatch.setattr(config_store, "CONFIG_PATH", path)
    assert config_store.AtlasConfig().load()["postgis_conns"]["a"]["password"] == "plano"
