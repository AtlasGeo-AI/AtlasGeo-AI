"""Repositorios del Code Editor contra repositorios bare locales (sin red ni Google): uno de tools de AtlasGeo-AI y uno
de analisis. Las lecturas de Gitiles se simulan con git sobre esos mismos repositorios."""
from __future__ import annotations

import os
import subprocess

import pytest

from atlasgeo_ai.tools import gee_refs
from atlasgeo_ai.tools import gee_scripts_repo as sr

TOOLS, ANALISIS = "users/u/AtlasGeo-AI", "users/u/Mios"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repos(tmp_path, monkeypatch):
    srv = tmp_path / "srv"
    for repo in (TOOLS, ANALISIS):
        bare = srv / repo
        bare.mkdir(parents=True)
        _git("init", "--bare", "-b", "master", str(bare))
    monkeypatch.setattr(sr, "HOST", srv.as_posix() + "/")
    monkeypatch.setattr(sr, "_env", lambda ee: dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    monkeypatch.setattr(gee_refs, "code_editor_user", lambda: "users/u")             # tools: users/u/AtlasGeo-AI por su nombre

    def tree(ee, repo):
        try:
            return sorted(_git("-C", str(srv / repo), "ls-tree", "-r", "--name-only", "HEAD").split())
        except subprocess.CalledProcessError:                       # repositorio vacio
            return []

    def read(ee, repo, rel):
        try:
            return _git("-C", str(srv / repo), "show", f"HEAD:{rel}")
        except subprocess.CalledProcessError:
            return None

    monkeypatch.setattr(sr, "_remote_repos", lambda ee, user: sorted(f"{user}/{p.name}" for p in (srv / user).iterdir()))
    monkeypatch.setattr(sr, "_remote_tree", tree)
    monkeypatch.setattr(sr, "_remote_file", read)
    return srv


def test_parse_repo_acepta_enlace_y_clone():
    assert sr.parse_repo("https://code.earthengine.google.com/?accept_repo=users/kriptom/KriptomGis") == "users/kriptom/KriptomGis"
    assert sr.parse_repo("git clone https://earthengine.googlesource.com/users/a/b") == "users/a/b"
    with pytest.raises(ValueError):
        sr.parse_repo("no es un repo")


@pytest.mark.parametrize("p", ["../x", "a/../b", ".git/x", "a b"])
def test_rutas_peligrosas(p):
    with pytest.raises(ValueError):
        sr.clean_path(p)


def test_ruta_sin_extension_como_el_code_editor():
    assert sr.clean_path("viejo.js") == "viejo" and sr.clean_path("Analisis/ndvi") == "Analisis/ndvi"


def test_lista_repositorios_y_resuelve_referencias(repos):
    assert [(r["name"], r["tools"]) for r in sr.list_repos(None)] == [("AtlasGeo-AI", True), ("Mios", False)]
    assert sr.resolve_ref(None, "Mios/Analisis/ndvi") == (ANALISIS, "Analisis/ndvi")
    assert sr.resolve_ref(None, "users/u/Mios:Analisis/ndvi") == (ANALISIS, "Analisis/ndvi")
    with pytest.raises(sr.RepoError, match="no es uno de tus repositorios"):
        sr.resolve_ref(None, "Otro/ndvi")
    with pytest.raises(sr.RepoError, match="Indica el script"):
        sr.resolve_ref(None, "Mios")


def test_guardar_en_carpeta_nueva_leer_y_no_sobrescribir(repos):
    r = sr.push_script(None, "Mios/Analisis/ndvi", "print(1);\n")
    assert r["ref"] == "Mios/Analisis/ndvi"                          # la carpeta Analisis se creo sola
    assert sr.browse(None, "Mios/Analisis/ndvi")["code"] == "print(1);\n"
    assert [s["ref"] for s in sr.browse(None, "Mios")["scripts"]] == ["Mios/Analisis/ndvi"]
    assert "ya existe" in sr.push_script(None, "Mios/Analisis/ndvi", "print(2);")["error"]
    assert sr.push_script(None, "Mios/Analisis/ndvi", "print(2);\n", overwrite=True)["status"] == "ok"
    assert sr.read_file(None, ANALISIS, "Analisis/ndvi") == "print(2);\n"


def test_el_repositorio_de_tools_solo_admite_tools_en_un_grupo(repos):
    assert "solo van tools" in sr.push_script(None, "AtlasGeo-AI/ndvi_agosto", "print(1);")["error"]
    assert "grupo de primer nivel" in sr.push_script(None, "AtlasGeo-AI/nubes", "x", tool=True)["error"]
    assert "repositorio de tools" in sr.push_script(None, "Mios/indices/ndvi", "x", tool=True)["error"]
    assert sr.push_script(None, "AtlasGeo-AI/indices/ndvi", "exports.f = 1;\n", tool=True)["status"] == "ok"


def test_mover_entre_repositorios_y_borrar(repos):
    sr.push_files(None, {"s2_indices": "var EXPORT = 1;\n"}, TOOLS, "viejo")      # analisis guardado donde no debia
    out = sr.move_script(None, "AtlasGeo-AI/s2_indices", "Mios/Analisis/s2_indices")
    assert out["to"] == "Mios/Analisis/s2_indices"
    assert sr.read_file(None, ANALISIS, "Analisis/s2_indices") == "var EXPORT = 1;\n"
    assert sr.read_file(None, TOOLS, "s2_indices") is None
    assert "repositorio de tools" in sr.move_script(None, "Mios/Analisis/s2_indices", "AtlasGeo-AI/s2")["error"]
    assert sr.delete_script(None, "Mios/Analisis/s2_indices")["status"] == "ok"
    assert "no existe" in sr.delete_script(None, "Mios/Analisis/s2_indices")["error"]


def test_push_files_actualiza_y_borra_en_un_commit(repos):
    sr.push_files(None, {"lib/nubes": "viejo\n"}, TOOLS, "lib vieja")
    out = sr.push_files(None, {"preproceso/nubes": "nuevo\n"}, TOOLS, "tools", delete=("lib/nubes",))
    assert out["updated"] == ["preproceso/nubes"] and out["deleted"] == ["lib/nubes"]
    assert sr.push_files(None, {"preproceso/nubes": "nuevo\n"}, TOOLS, "tools") == {
        "status": "ok", "repo": TOOLS, "updated": [], "deleted": []}                  # al dia: no hay commit


def test_guardar_mover_y_borrar_actualizan_el_cerebro(repos, tmp_path, monkeypatch):
    from atlasgeo_ai.brain import brain as brain_mod
    from atlasgeo_ai.tools import gee_brain

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    brain_mod.clear_brain_cache()
    store = brain_mod.get_brain().write_store
    sr.push_script(None, "Mios/Analisis/ndvi", "// NDVI mensual del area\nvar EXPORT = ee.Image(PARAMS.x);\n")
    assert store.get_node(gee_brain.node_id("Mios/Analisis/ndvi"))["summary"] == "NDVI mensual del area"
    sr.move_script(None, "Mios/Analisis/ndvi", "Mios/Indices/ndvi")
    assert store.get_node(gee_brain.node_id("Mios/Analisis/ndvi")) is None
    assert store.get_node(gee_brain.node_id("Mios/Indices/ndvi"))["meta"]["kind"] == "analisis"
    sr.delete_script(None, "Mios/Indices/ndvi")
    assert store.get_node(gee_brain.node_id("Mios/Indices/ndvi")) is None
    brain_mod.clear_brain_cache()


def test_solo_el_usuario_basta_y_la_configuracion_anterior_sigue_valiendo(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import gee_auth

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    assert sr.parse_user("kriptom") == sr.parse_user("users/kriptom/") == "users/kriptom"
    assert sr.parse_user("https://code.earthengine.google.com/?accept_repo=users/kriptom/Otro") == "users/kriptom"
    with pytest.raises(ValueError):
        sr.parse_user("no valido!")
    gee_auth.update_config(tools_repo="users/viejo/MiTools")                 # configuracion anterior: ruta de un repo
    assert gee_refs.code_editor_user() == "users/viejo" and sr.tools_repo() == "users/viejo/AtlasGeo-AI"
    assert sr.set_user("kriptom") == "users/kriptom" and sr.tools_repo() == "users/kriptom/AtlasGeo-AI"
