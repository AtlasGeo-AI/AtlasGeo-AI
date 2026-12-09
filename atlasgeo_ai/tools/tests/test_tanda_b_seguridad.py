# ==============================================================================
# SCRIPT_ID: tools_tanda_b_seguridad_tests
# DESCRIPTION: Tanda B (seguridad): quitar skills sin salir del perfil,
#   zip-slip en import_brain y carga restringida de modelos ML.
# INPUTS: {}
# OUTPUTS: {"asserts": "resources, knowledge, ml, config_store, installer"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.tools import config_store, knowledge, resources  # noqa: E402
from atlasgeo_ai.tools.config_store import AtlasConfig  # noqa: E402


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    monkeypatch.setattr(resources, "SKILLS_PATH", tmp_path / "skills")
    (tmp_path / "skills").mkdir()
    return tmp_path


# ----------------------------------------------------------------- skills


def test_remove_skill_borra_carpeta_registro_y_nodo(profile):
    from atlasgeo_ai.brain import get_brain
    from atlasgeo_ai.brain.hooks import learn_installed

    d = profile / "skills" / "demo"
    d.mkdir()
    (d / "SKILL.md").write_text("# demo\n", encoding="utf-8")
    AtlasConfig().register_skill("demo", path=str(d), source="documento.md")
    node_id = learn_installed("skill", "demo", body="# demo")
    assert get_brain().layer("learning").get_node(node_id) is not None

    rep = resources.remove_skill("demo")
    assert rep["estado"] == "eliminada"
    assert not d.exists() and "demo" not in AtlasConfig().list_skills()
    assert get_brain().layer("learning").get_node(node_id) is None


def test_remove_skill_no_borra_fuera_del_perfil(profile):
    ajena = profile / "fuera" / "mi_carpeta"
    ajena.mkdir(parents=True)
    (ajena / "SKILL.md").write_text("x", encoding="utf-8")
    AtlasConfig().register_skill("ajena", path=str(ajena), source="x")
    assert resources.remove_skill("ajena")["estado"] == "eliminada"
    assert (ajena / "SKILL.md").exists()          # solo se desregistra
    assert resources.remove_skill("../x")["estado"] == "nombre_invalido"
    assert resources.remove_skill("no_existe")["estado"] == "no_registrado"


# -------------------------------------------------------------- import_brain


def test_import_brain_rechaza_zip_slip(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: base)
    monkeypatch.setattr(knowledge, "ensure_brains", lambda: None)
    import atlasgeo_ai.brain as brain_pkg

    monkeypatch.setattr(brain_pkg, "base_root", lambda: tmp_path / "graph_root")

    z = tmp_path / "evil.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("../evil.md", "pwn")
        zf.writestr("sub/../../evil2.md", "pwn")
        zf.writestr("/abs_evil.md", "pwn")
        zf.writestr("C:/win_evil.md", "pwn")
        zf.writestr("notas/ok.md", "bien")
    rep = knowledge.import_brain(z)
    assert rep["estado"] == "importado"
    assert rep["archivos"] == 1
    assert len(rep["rechazados"]) == 4
    assert (base / "notas" / "ok.md").read_text(encoding="utf-8") == "bien"
    assert not (tmp_path / "evil.md").exists()
    assert not (tmp_path / "evil2.md").exists()
    assert not list(tmp_path.rglob("win_evil.md"))
    assert not list(tmp_path.rglob("abs_evil.md"))


# ------------------------------------------------------------- lidar models


@pytest.fixture()
def ml(tmp_path, monkeypatch):
    models = pytest.importorskip("atlasgeo_ai.builtin_mcps.lidar.classify.ml.models")
    d = tmp_path / "models"
    d.mkdir()
    monkeypatch.setattr(models, "models_dir", lambda: d)
    return models, d


def test_model_file_rechaza_ruta_fuera_de_models_dir(ml, tmp_path):
    models, d = ml
    evil = tmp_path / "evil.joblib"
    evil.write_bytes(b"x")
    with pytest.raises(ValueError):
        models._model_file(str(evil))
    assert models._model_file("zona").parent == d.resolve()
    inside = d / "ok.joblib"
    inside.write_bytes(b"x")
    assert models._model_file(str(inside)) == inside.resolve()


def test_list_models_usa_sidecar_sin_cargar_el_pickle(ml, monkeypatch):
    import json

    models, d = ml
    (d / "zona.joblib").write_bytes(b"no-es-un-pickle-valido")
    (d / "zona.meta.json").write_text(
        json.dumps({"created": "2026-01-01", "classes": [2, 5], "metrics": {"macro_f1": 0.9}, "n_train": 10}),
        encoding="utf-8",
    )
    import joblib

    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("no debe cargar el bundle"))
    models = models.list_models()
    assert models[0]["name"] == "zona" and models[0]["macro_f1"] == 0.9 and "error" not in models[0]


# ------------------------------------------------------------ pdf / config


def test_config_password_env_y_vista_publica(profile, monkeypatch):
    cfg = AtlasConfig()
    cfg.add_postgis_conn("pg", password="secreto")
    cfg.add_postgis_conn("pg2", password_env="PG_PW_TEST")
    monkeypatch.setenv("PG_PW_TEST", "desde_env")
    conns = cfg.list_postgis_conns()
    assert config_store.resolve_postgis_password(conns["pg"]) == "secreto"
    assert config_store.resolve_postgis_password(conns["pg2"]) == "desde_env"
    assert conns["pg2"]["password"] == ""          # nada en claro
    pub = cfg.list_postgis_conns_public()
    assert "password" not in pub["pg"] and pub["pg"]["password_set"] is True
    assert pub["pg2"]["password_set"] is True


# ---------------------------------------------------------------- installer


def test_installer_integridad_falla_cerrado(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import installer

    f = tmp_path / "x.7z"
    f.write_bytes(b"contenido")
    monkeypatch.setattr(installer, "_SPATIALITE_WIN_SHA256", "")
    monkeypatch.delenv("ATLASGEO_SPATIALITE_SHA256", raising=False)
    monkeypatch.delenv("ATLASGEO_ALLOW_UNVERIFIED_DOWNLOADS", raising=False)
    assert installer._check_download_integrity(f)              # vacío = rechaza
    monkeypatch.setenv("ATLASGEO_ALLOW_UNVERIFIED_DOWNLOADS", "1")
    assert installer._check_download_integrity(f) is None
    monkeypatch.setenv("ATLASGEO_SPATIALITE_SHA256", "0" * 64)
    assert "no coincide" in installer._check_download_integrity(f)
    import hashlib

    monkeypatch.setenv("ATLASGEO_SPATIALITE_SHA256", hashlib.sha256(b"contenido").hexdigest())
    assert installer._check_download_integrity(f) is None


def test_installer_write_env_var_export_y_comillas(tmp_path):
    from atlasgeo_ai.tools import installer

    env = tmp_path / ".env"
    env.write_bytes(b'FOO=1\r\nexport ARCPY_PYTHON_PATH = "C:/viejo"\r\nBAR=2\r\n')
    installer._write_env_var(env, "ARCPY_PYTHON_PATH", "C:/Program Files/ArcGIS/python.exe")
    assert env.read_bytes() == (
        b'FOO=1\r\nARCPY_PYTHON_PATH="C:/Program Files/ArcGIS/python.exe"\r\nBAR=2\r\n'
    )


def test_installer_unsafe_member():
    from atlasgeo_ai.tools import installer

    assert installer._unsafe_member("../x.dll") and installer._unsafe_member("/etc/x")
    assert installer._unsafe_member("C:/x") and not installer._unsafe_member("mod/x.dll")
