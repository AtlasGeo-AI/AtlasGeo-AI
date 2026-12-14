"""Tests de (1) zona UTM por workspace (.atlasgeo/workspace.json + registro del perfil, CLI/WebUI/edicion) y (2)
persistencia de scripts reutilizables sin duplicados, con contrato, soporte .js (GEE) e indice en el cerebro.
Perfil y config del usuario redirigidos a tmp_path."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.core import config_store
from atlasgeo_ai.executor.sandbox import parse_contract_header
from atlasgeo_ai.tools import resources
from atlasgeo_ai.tools import script_registry as reg
from atlasgeo_ai.views.webui import jobs
from atlasgeo_ai.workspaces import workspace as ws


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


# ------------------------------------------------------------------ zona UTM

@pytest.mark.parametrize("texto, zona, epsg", [
    ("18S", "18S", 32718), ("18 sur", "18S", 32718), ("Zona 19 Sur", "19S", 32719), ("17N", "17N", 32617),
    ("18norte", "18N", 32618), ("32718", "18S", 32718), ("EPSG:32617", "17N", 32617), (" 5s ", "5S", 32705),
])
def test_parse_utm_acepta_las_formas_habituales(texto, zona, epsg):
    got = ws.parse_utm(texto)
    assert got["utm_zone"] == zona and got["epsg"] == epsg


@pytest.mark.parametrize("malo", ["99S", "0N", "abc", "4326", "18X", "EPSG:3857"])
def test_parse_utm_rechaza_lo_invalido(malo):
    with pytest.raises(ValueError):
        ws.parse_utm(malo)


def test_parse_utm_vacio_es_sin_definir():
    assert ws.parse_utm("") == {} and ws.parse_utm(None) == {}


def test_crear_workspace_guarda_la_zona_en_su_carpeta_y_en_el_registro(profile):
    root = profile / "catastro"
    rep = resources.add_workspace("catastro", str(root), create=True, utm_zone="18S")
    assert rep["utm_zone"] == "18S" and rep["epsg"] == 32718
    meta = json.loads((root / ".atlasgeo" / "workspace.json").read_text(encoding="utf-8"))
    assert meta["utm_zone"] == "18S" and meta["epsg"] == 32718 and meta["name"] == "catastro" and meta["created"]
    entry = resources.list_workspaces(config_store.AtlasConfig())["catastro"]
    assert entry["utm_zone"] == "18S" and entry["epsg"] == 32718


def test_la_zona_sobrevive_al_re_escaneo_y_al_registro_de_proyecto(profile):
    root = profile / "p"
    resources.add_workspace("p", str(root), create=True, utm_zone="19S")
    resources.rescan_workspace("p")                               # projects.register reescribe la ficha
    entry = resources.list_workspaces(config_store.AtlasConfig())["p"]
    assert entry["epsg"] == 32719
    assert "Zona UTM de trabajo" in (root / ".atlasgeo" / "ATLASGEO.md").read_text(encoding="utf-8")


def test_mapear_una_carpeta_que_ya_trae_su_zona_la_hereda(profile):
    root = profile / "compartida"
    (root / ".atlasgeo").mkdir(parents=True)
    (root / ".atlasgeo" / "workspace.json").write_text(json.dumps({"utm_zone": "17S"}), encoding="utf-8")
    rep = resources.add_workspace("compartida", str(root))
    assert rep["utm_zone"] == "17S" and rep["epsg"] == 32717


def test_zona_invalida_no_registra_el_workspace(profile):
    rep = resources.add_workspace("x", str(profile / "x"), create=True, utm_zone="99S")
    assert rep["estado"] == "sin_nombre" and "99" in rep["detalle"]
    assert "x" not in resources.list_workspaces(config_store.AtlasConfig())


def test_cambiar_y_quitar_la_zona(profile):
    resources.add_workspace("w", str(profile / "w"), create=True)
    assert resources.set_workspace_utm("w", "18N")["epsg"] == 32618
    assert resources.list_workspaces(config_store.AtlasConfig())["w"]["epsg"] == 32618
    resources.set_workspace_utm("w", "")
    assert "epsg" not in resources.list_workspaces(config_store.AtlasConfig())["w"]
    assert resources.set_workspace_utm("w", "zzz")["estado"] == "utm_invalida"
    assert resources.set_workspace_utm("nada", "18S")["estado"] == "no_registrado"


def test_webui_job_crear_y_editar_con_zona(profile):
    class Job:
        def __init__(self):
            self.lines = []

        def emit(self, kind, msg):
            self.lines.append((kind, msg))

    j = Job()
    asyncio.run(jobs.h_add_workspace(j, {"name": "web", "path": str(profile / "web"), "create": True, "utm_zone": "18S"}))
    assert any("18S" in m for _, m in j.lines)
    asyncio.run(jobs.h_edit_workspace(Job(), {"name": "web", "new_name": "", "utm_zone": "17S"}))
    assert resources.list_workspaces(config_store.AtlasConfig())["web"]["epsg"] == 32717
    with pytest.raises(SystemExit):
        asyncio.run(jobs.h_edit_workspace(Job(), {"name": "web", "utm_zone": "99S"}))


def test_el_llm_ve_la_zona_en_workspace_list(profile):
    from atlasgeo_ai.gateway import local_tools

    resources.add_workspace("llm", str(profile / "llm"), create=True, utm_zone="18S")
    out = asyncio.run(local_tools._handle_workspace_list({}))
    data = json.loads(out["content"][0]["text"])
    assert data["workspaces"]["llm"]["epsg"] == 32718


# ------------------------------------------------------------ scripts sin duplicados

PY = "import os\nprint('hola')\n" + "\n".join(f"v{i} = {i}" for i in range(5)) + "\n"


@pytest.fixture()
def aislado(profile, monkeypatch):
    registered = []
    monkeypatch.setattr(reg, "remember", lambda path, server: registered.append((Path(path).stem, Path(path).suffix)) or "")
    # Sin los scripts reales del cerebro BASE del repo (ya se resuelven: antes fallaban con KeyError).
    return registered


def test_persist_reusable_guarda_con_contrato_y_lo_indexa(profile, aislado):
    root = profile / "gs"
    res = reg.persist_reusable(PY, "mi_script", "qgis", "Calcula algo util", runtime_root=root)
    assert res["saved"] and Path(res["path"]).parent == root / "qgis"
    c = parse_contract_header(Path(res["path"]).read_text(encoding="utf-8"))
    assert c["SCRIPT_ID"] == "mi_script" and c["DESCRIPTION"] == "Calcula algo util"
    assert aislado == [("mi_script", ".py")]
    assert [e["script_id"] for e in reg.iter_scripts(root)] == ["mi_script"]       # y el registro lo ve


def test_persist_reusable_no_repite_el_mismo_codigo_con_otro_nombre(profile, aislado):
    root = profile / "gs"
    first = reg.persist_reusable(PY, "uno", "qgis", "a", runtime_root=root)
    again = reg.persist_reusable("# otro comentario\n" + PY, "dos", "qgis", "b", runtime_root=root)
    assert again["saved"] is False and again["duplicate_of"] == "uno"
    assert list((root / "qgis").glob("*.py")) == [Path(first["path"])]
    assert len(aislado) == 1


def test_persist_reusable_versiona_y_detecta_sin_cambios(profile, aislado):
    root = profile / "gs"
    reg.persist_reusable(PY, "s", "qgis", "d", runtime_root=root)
    same = reg.persist_reusable(PY, "s", "qgis", "d", runtime_root=root)
    assert same["saved"] is False and same.get("unchanged")
    new = reg.persist_reusable(PY + "w = 1\n", "s", "qgis", "d", runtime_root=root)
    assert new["saved"] and new["replaced_version"] and (root / "qgis" / "_versions").is_dir()


def test_los_scripts_js_de_gee_se_indexan_y_no_se_ejecutan(profile, aislado):
    root = profile / "gs"
    js = "var region = ee.Geometry.Point([0, 0]);\nMap.addLayer(region);\n"
    res = reg.persist_reusable(js, "gee_ndvi", "gee", "NDVI de prueba", lang="js", runtime_root=root)
    assert res["saved"] and res["path"].endswith(".js")
    text = Path(res["path"]).read_text(encoding="utf-8")
    assert text.startswith("// ====") and parse_contract_header(text)["SCRIPT_ID"] == "gee_ndvi"
    assert aislado == [("gee_ndvi", ".js")]
    ids = {e["script_id"]: e for e in reg.iter_scripts(root)}
    assert "gee_ndvi" in ids and ids["gee_ndvi"]["contract"]["DESCRIPTION"] == "NDVI de prueba"


def test_run_generated_script_rechaza_javascript(profile, aislado, monkeypatch):
    from atlasgeo_ai.gateway import local_tools

    root = profile / "gs"
    reg.persist_reusable("var a = 1;\n", "solo_js", "gee", "d", lang="js", runtime_root=root)
    monkeypatch.setattr(local_tools.scripts, "_scripts_root", lambda: Path(root))
    out = asyncio.run(local_tools._handle_run_script(None, None, None, {"script_id": "solo_js"}))
    assert out["isError"] and "JavaScript" in out["content"][0]["text"]


# --------------------------------------------------- la zona UTM es OBLIGATORIA al crear/registrar

def test_crear_sin_zona_se_rechaza_y_no_toca_el_disco(profile):
    root = profile / "sin_zona"
    rep = resources.add_workspace("sin_zona", str(root), create=True, require_utm=True)
    assert rep["estado"] == "utm_requerida" and "obligatoria" in rep["detalle"]
    assert not root.exists()                                                     # ni carpeta ni .atlasgeo/
    assert "sin_zona" not in resources.list_workspaces(config_store.AtlasConfig())


def test_registrar_carpeta_existente_sin_zona_se_rechaza(profile):
    root = profile / "existente"
    root.mkdir()
    rep = resources.add_workspace("existente", str(root), require_utm=True)
    assert rep["estado"] == "utm_requerida" and not (root / ".atlasgeo").exists()


def test_registrar_carpeta_que_ya_trae_su_zona_cumple_la_obligacion(profile):
    root = profile / "compartida2"
    (root / ".atlasgeo").mkdir(parents=True)
    (root / ".atlasgeo" / "workspace.json").write_text(json.dumps({"utm_zone": "19S"}), encoding="utf-8")
    rep = resources.add_workspace("compartida2", str(root), require_utm=True)
    assert rep.get("estado") is None and rep["epsg"] == 32719


def test_con_zona_valida_se_crea(profile):
    rep = resources.add_workspace("ok", str(profile / "ok"), create=True, utm_zone="18S", require_utm=True)
    assert rep["epsg"] == 32718 and (profile / "ok" / ".atlasgeo" / "workspace.json").is_file()


def test_webui_y_cli_exigen_la_zona(profile):
    class Job:
        def emit(self, *a):
            pass

    with pytest.raises(SystemExit) as e:
        asyncio.run(jobs.h_add_workspace(Job(), {"name": "w", "path": str(profile / "w"), "create": True}))
    assert "obligatoria" in str(e.value)
    assert not (profile / "w").exists()

    from types import SimpleNamespace

    from atlasgeo_ai.commands import workspace_cmd

    workspace_cmd.workspace_create(SimpleNamespace(nombre="c", path=str(profile / "c"), utm=""))
    assert not (profile / "c").exists()
    workspace_cmd.workspace_create(SimpleNamespace(nombre="c", path=str(profile / "c"), utm="18S"))
    assert (profile / "c" / ".atlasgeo" / "workspace.json").is_file()


def test_api_upload_ya_no_crea_proyectos(profile):
    """El alta de un workspace pasa por el job add-workspace (exige UTM); /api/upload solo sube a uno registrado."""
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    c = TestClient(app)
    r = c.post("/api/upload", files={"files": ("a.txt", b"hola")},
               data={"project": "nuevo", "target_path": str(profile / "nuevo"), "utm_zone": "18S", "ingest": "0"})
    assert r.status_code == 400
    assert not (profile / "nuevo").exists()


def test_persist_reusable_registra_el_servidor_de_su_carpeta(profile, monkeypatch):
    """Un servidor con caracteres raros se guarda en su carpeta saneada y se registra con ESE nombre: si no,
    sync_brain crearia otro nodo y marcaria el primero como perdido."""
    seen = []
    monkeypatch.setattr(reg, "remember", lambda path, server: seen.append(server) or "")
    res = reg.persist_reusable(PY, "mi_script", "Mi Server", "Calcula algo util", runtime_root=profile / "gs")
    assert Path(res["path"]).parent.name == "Mi_Server" and seen == ["Mi_Server"]
