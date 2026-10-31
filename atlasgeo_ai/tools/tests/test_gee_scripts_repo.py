"""Scripts del Code Editor por git: contra un repositorio bare local (sin red ni Google)."""
from __future__ import annotations

import os
import subprocess

import pytest

from atlasgeo_ai.tools import gee_scripts_repo as sr


@pytest.fixture
def repo(tmp_path, monkeypatch):
    bare = tmp_path / "srv" / "users" / "u" / "r"
    bare.mkdir(parents=True)
    subprocess.run(["git", "init", "--bare", "-b", "master", str(bare)], check=True, capture_output=True)
    monkeypatch.setattr(sr, "HOST", (tmp_path / "srv").as_posix() + "/")
    monkeypatch.setattr(sr, "_env", lambda ee: dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    return "users/u/r"


def test_parse_repo_acepta_enlace_y_clone():
    assert sr.parse_repo("https://code.earthengine.google.com/?accept_repo=users/kriptom/KriptomGis") == "users/kriptom/KriptomGis"
    assert sr.parse_repo("git clone https://earthengine.googlesource.com/users/a/b") == "users/a/b"
    with pytest.raises(ValueError):
        sr.parse_repo("no es un repo")


@pytest.mark.parametrize("p", ["../x.js", "a/../b", ".git/x", "a b"])
def test_rutas_peligrosas(p):
    with pytest.raises(ValueError):
        sr.clean_path(p)


def test_sin_carpeta_va_a_atlasgeo():
    assert sr.clean_path("ndvi") == "atlasgeo/ndvi.js"


def test_subir_listar_leer_y_no_sobrescribir(repo):
    assert sr.list_scripts(None, repo)["scripts"] == []                 # repo vacio
    r = sr.push_script(None, "ndvi", "print(1);\n", repo)
    assert r["pushed"] == "atlasgeo/ndvi.js"
    assert [s["path"] for s in sr.list_scripts(None, repo)["scripts"]] == ["atlasgeo/ndvi.js"]
    assert sr.read_script(None, "atlasgeo/ndvi", repo)["code"] == "print(1);\n"
    assert "ya existe" in sr.push_script(None, "ndvi", "print(2);", repo)["error"]
    assert sr.push_script(None, "ndvi", "print(2);\n", repo, overwrite=True)["status"] == "ok"
    assert sr.read_script(None, "ndvi", repo)["code"] == "print(2);\n"
