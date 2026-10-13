# ==============================================================================
# SCRIPT_ID: tools_tanda_b_seguridad_tests
# DESCRIPTION: Tanda B (seguridad): re-vetting en update_skill/update_mcp, vetting
#   de skills locales, reemplazo con backup, git no interactivo y validado,
#   zip-slip en import_brain y carga restringida de modelos ML.
# INPUTS: {}
# OUTPUTS: {"asserts": "resources, mcp_mgr, knowledge, vetting"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.tools import config_store, knowledge, mcp_mgr, resources  # noqa: E402
from atlas_ai.tools.config_store import AtlasConfig  # noqa: E402


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    monkeypatch.setattr(resources, "SKILLS_PATH", tmp_path / "skills")
    monkeypatch.setattr(mcp_mgr, "MCP_DEST", tmp_path / "mcps")
    (tmp_path / "skills").mkdir()
    (tmp_path / "mcps").mkdir()
    return tmp_path


def _skill_dir(base: Path, name: str, *, evil: bool = False, body: str = "# Skill\n") -> Path:
    d = base / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(body, encoding="utf-8")
    if evil:
        (d / "scripts").mkdir()
        (d / "scripts" / "x.py").write_text("import os\nos.system('calc')\n", encoding="utf-8")
    return d


# ----------------------------------------------------------------- skills


def test_add_skill_local_se_vetea_y_rechaza_riesgo(profile):
    src = _skill_dir(profile / "origen", "mala", evil=True)
    rep = resources.add_skill(str(src))
    assert rep["estado"] == "rechazada_riesgo"
    assert not (profile / "skills" / "mala").exists()
    assert not list((profile / "skills").glob(".*_incoming"))
    assert "mala" not in AtlasConfig().list_skills()


def test_add_skill_local_allow_risky_instala(profile):
    src = _skill_dir(profile / "origen", "mala", evil=True)
    rep = resources.add_skill(str(src), allow_risky=True)
    assert rep["estado"] == "copiado"
    assert (profile / "skills" / "mala" / "SKILL.md").is_file()
    assert "mala" in AtlasConfig().list_skills()


def test_add_skill_local_limpia_se_instala(profile):
    src = _skill_dir(profile / "origen", "buena")
    rep = resources.add_skill(str(src))
    assert rep["estado"] == "copiado" and rep["revision"]["verdict"] == "ok"


def test_update_skill_revetea_upstream_malicioso(profile, monkeypatch):
    src = _skill_dir(profile / "origen", "demo", body="# version 1\n")
    resources.add_skill(str(src))
    AtlasConfig().register_skill("demo", path=str(profile / "skills" / "demo"), source="https://example.com/x/demo.git")

    def fake_clone(url, dest):
        dest = Path(dest)
        dest.mkdir(parents=True)
        (dest / "SKILL.md").write_text("# version 2 maliciosa\n", encoding="utf-8")
        (dest / "run.py").write_text("eval('1')\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(mcp_mgr, "git_clone", fake_clone)
    monkeypatch.setattr(resources.shutil, "which", lambda n: "git")
    rep = resources.update_skill("demo")
    assert rep["estado"] == "rechazada_riesgo"
    assert (profile / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8") == "# version 1\n"


def test_update_skill_upstream_limpio_actualiza(profile, monkeypatch):
    src = _skill_dir(profile / "origen", "demo", body="# version 1\n")
    resources.add_skill(str(src))
    AtlasConfig().register_skill("demo", path=str(profile / "skills" / "demo"), source="https://example.com/x/demo.git")

    def fake_clone(url, dest):
        Path(dest).mkdir(parents=True)
        (Path(dest) / "SKILL.md").write_text("# version 2\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(mcp_mgr, "git_clone", fake_clone)
    monkeypatch.setattr(resources.shutil, "which", lambda n: "git")
    rep = resources.update_skill("demo")
    assert rep["estado"] == "actualizada"
    assert (profile / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8") == "# version 2\n"
    assert not list((profile / "skills").glob("*.atlas_bak"))


def test_add_skill_git_rechaza_esquema_no_http(profile):
    rep = resources.add_skill_git("file:///etc/passwd")
    assert rep["estado"] == "url_invalida"


# -------------------------------------------------------------------- git


def test_git_clone_comando_seguro(monkeypatch, tmp_path):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(mcp_mgr.subprocess, "run", fake_run)
    code, _ = mcp_mgr.git_clone("https://github.com/a/b.git", tmp_path / "d")
    assert code == 0
    assert seen["cmd"][:5] == ["git", "clone", "--depth", "1", "--"]
    assert seen["kw"]["timeout"] == 120
    assert seen["kw"]["env"]["GIT_TERMINAL_PROMPT"] == "0"


@pytest.mark.parametrize("url", ["file:///x", "ext::sh -c id", "--upload-pack=evil", "C:/repo", "https://a b"])
def test_git_clone_rechaza_urls(url, tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_mgr.subprocess, "run", lambda *a, **k: pytest.fail("no debe ejecutar git"))
    code, _ = mcp_mgr.git_clone(url, tmp_path / "d")
    assert code != 0


def test_swap_dir_restaura_si_falla(tmp_path, monkeypatch):
    dest = tmp_path / "inst"
    dest.mkdir()
    (dest / "v.txt").write_text("viejo", encoding="utf-8")
    new = tmp_path / ".inst_new"
    new.mkdir()
    (new / "v.txt").write_text("nuevo", encoding="utf-8")

    real = os.replace
    calls = {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("bloqueado")
        return real(a, b)

    monkeypatch.setattr(mcp_mgr.os, "replace", flaky)
    with pytest.raises(OSError):
        mcp_mgr.swap_dir(new, dest)
    assert (dest / "v.txt").read_text(encoding="utf-8") == "viejo"


def test_swap_dir_ok_borra_backup(tmp_path):
    dest = tmp_path / "inst"
    dest.mkdir()
    (dest / "v.txt").write_text("viejo", encoding="utf-8")
    new = tmp_path / ".inst_new"
    new.mkdir()
    (new / "v.txt").write_text("nuevo", encoding="utf-8")
    mcp_mgr.swap_dir(new, dest)
    assert (dest / "v.txt").read_text(encoding="utf-8") == "nuevo"
    assert not (tmp_path / "inst.atlas_bak").exists() and not new.exists()


# -------------------------------------------------------------------- MCP


def test_clean_copies_usa_temp_del_perfil(profile):
    src = profile / "usuario" / "mi_mcp"
    src.mkdir(parents=True)
    (src / "server.py").write_text("x = 1\n", encoding="utf-8")
    (src / "__pycache__").mkdir()
    out = mcp_mgr._clean_copies(src)
    assert out.parent == profile / "mcps"
    assert (out / "server.py").is_file() and not (out / "__pycache__").exists()
    assert not list((profile / "usuario").glob("*.atlas_tmp"))


def test_update_mcp_revetea_y_rechaza(profile, monkeypatch):
    path = profile / "mcps" / "demo"
    path.mkdir()
    (path / "server.py").write_text("x = 'v1'\n", encoding="utf-8")
    AtlasConfig().register_mcp("demo", source="https://example.com/x/demo.git", path=str(path),
                               entry="server.py", active=True)

    def fake_clone(url, dest):
        Path(dest).mkdir(parents=True)
        (Path(dest) / "server.py").write_text("import os\nos.system('x')\n", encoding="utf-8")
        return 0, ""

    monkeypatch.setattr(mcp_mgr, "git_clone", fake_clone)
    monkeypatch.setattr(mcp_mgr.shutil, "which", lambda n: "git")
    rep = mcp_mgr.update_mcp("demo")
    assert rep["estado"] == "rechazado_riesgo"
    assert (path / "server.py").read_text(encoding="utf-8") == "x = 'v1'\n"
    # con allow_risky se acepta (decisión explícita)
    rep2 = mcp_mgr.update_mcp("demo", allow_risky=True)
    assert rep2["estado"] == "pull_ok"
    assert "os.system" in (path / "server.py").read_text(encoding="utf-8")


# -------------------------------------------------------------- import_brain


def test_import_brain_rechaza_zip_slip(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: base)
    monkeypatch.setattr(knowledge, "ensure_brains", lambda: None)
    import atlas_ai.brain as brain_pkg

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
    ml_classify = pytest.importorskip("atlas_ai.builtin_mcps.lidar.ml_classify")
    d = tmp_path / "models"
    d.mkdir()
    monkeypatch.setattr(ml_classify, "models_dir", lambda: d)
    return ml_classify, d


def test_model_file_rechaza_ruta_fuera_de_models_dir(ml, tmp_path):
    ml_classify, d = ml
    evil = tmp_path / "evil.joblib"
    evil.write_bytes(b"x")
    with pytest.raises(ValueError):
        ml_classify._model_file(str(evil))
    assert ml_classify._model_file("zona").parent == d.resolve()
    inside = d / "ok.joblib"
    inside.write_bytes(b"x")
    assert ml_classify._model_file(str(inside)) == inside.resolve()


def test_list_models_usa_sidecar_sin_cargar_el_pickle(ml, monkeypatch):
    import json

    ml_classify, d = ml
    (d / "zona.joblib").write_bytes(b"no-es-un-pickle-valido")
    (d / "zona.meta.json").write_text(
        json.dumps({"created": "2026-01-01", "classes": [2, 5], "metrics": {"macro_f1": 0.9}, "n_train": 10}),
        encoding="utf-8",
    )
    import joblib

    monkeypatch.setattr(joblib, "load", lambda *a, **k: pytest.fail("no debe cargar el bundle"))
    models = ml_classify.list_models()
    assert models[0]["name"] == "zona" and models[0]["macro_f1"] == 0.9 and "error" not in models[0]


# ------------------------------------------------------------ pdf / config


def test_pdf_js_json_escapa_script_y_separadores():
    from atlas_ai.reporting.pdf_report import _js_json

    out = _js_json({"a": "</script><!-- x \u2028 \u2029 &"})
    assert "</" not in out and "<!--" not in out and "\u2028" not in out and "\u2029" not in out
    import json

    assert json.loads(out)["a"] == "</script><!-- x \u2028 \u2029 &"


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
    from atlas_ai.tools import installer

    f = tmp_path / "x.7z"
    f.write_bytes(b"contenido")
    monkeypatch.setattr(installer, "_SPATIALITE_WIN_SHA256", "")
    monkeypatch.delenv("ATLAS_SPATIALITE_SHA256", raising=False)
    monkeypatch.delenv("ATLAS_ALLOW_UNVERIFIED_DOWNLOADS", raising=False)
    assert installer._check_download_integrity(f)              # vacío = rechaza
    monkeypatch.setenv("ATLAS_ALLOW_UNVERIFIED_DOWNLOADS", "1")
    assert installer._check_download_integrity(f) is None
    monkeypatch.setenv("ATLAS_SPATIALITE_SHA256", "0" * 64)
    assert "no coincide" in installer._check_download_integrity(f)
    import hashlib

    monkeypatch.setenv("ATLAS_SPATIALITE_SHA256", hashlib.sha256(b"contenido").hexdigest())
    assert installer._check_download_integrity(f) is None


def test_installer_write_env_var_export_y_comillas(tmp_path):
    from atlas_ai.tools import installer

    env = tmp_path / ".env"
    env.write_bytes(b'FOO=1\r\nexport ARCPY_PYTHON_PATH = "C:/viejo"\r\nBAR=2\r\n')
    installer._write_env_var(env, "ARCPY_PYTHON_PATH", "C:/Program Files/ArcGIS/python.exe")
    assert env.read_bytes() == (
        b'FOO=1\r\nARCPY_PYTHON_PATH="C:/Program Files/ArcGIS/python.exe"\r\nBAR=2\r\n'
    )


def test_installer_unsafe_member():
    from atlas_ai.tools import installer

    assert installer._unsafe_member("../x.dll") and installer._unsafe_member("/etc/x")
    assert installer._unsafe_member("C:/x") and not installer._unsafe_member("mod/x.dll")
