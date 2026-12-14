# ==============================================================================
# SCRIPT_ID: brain_import_external_tests
# DESCRIPTION: Tests del cerebro sin fuentes externas: las tools del gateway buscan solo
#   en el grafo, el BASE se exporta/importa como grafo de skills y documentos y
#   Obsidian ya no es requisito. Todo en tmp_path con la config redirigida.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de la busqueda y del export/import del BASE"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.brain import Brain, GraphStore
from atlasgeo_ai.tools import config_store


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


def _brain(tmp_path: Path, base_writable=False) -> Brain:
    return Brain(learning=GraphStore(tmp_path / "l", "learning"),
                 base=GraphStore(tmp_path / "b", "base", writable=base_writable))


def test_tools_del_gateway_buscan_en_el_cerebro_y_rechazan_fuente_external(cfg, monkeypatch):
    from atlasgeo_ai.brain.hooks import search_memory_sync
    from atlasgeo_ai.gateway import local_tools

    b = _brain(cfg)
    monkeypatch.setattr("atlasgeo_ai.brain.get_brain", lambda: b)
    b.note("Cafetales y NDVI", "propia del cerebro")
    res = asyncio.run(local_tools._handle_brain_search({"query": "cafetales ndvi"}))
    hits = json.loads(res["content"][0]["text"])["resultados"]
    assert {h["capa"] for h in hits} == {"learning"}
    read = asyncio.run(local_tools._handle_brain_read({"nota": hits[0]["id"]}))
    assert "propia del cerebro" in json.loads(read["content"][0]["text"])["body"]
    # "external" ya no existe como fuente: las notas del usuario se importan al cerebro.
    with pytest.raises(ValueError, match="desconocidas"):
        search_memory_sync("cafetales", sources=["external"])
    assert {r["layer"] for r in search_memory_sync("cafetales ndvi", sources=["learning"])} == {"learning"}


def test_export_import_del_grafo_base(cfg, monkeypatch):
    import zipfile

    from atlasgeo_ai.brain import brain as brain_mod
    from atlasgeo_ai.tools import knowledge

    graph = cfg / "base_graph"
    monkeypatch.setattr(brain_mod, "base_root", lambda: graph)
    monkeypatch.setattr("atlasgeo_ai.brain.base_root", lambda: graph)
    GraphStore(graph, "base").upsert_node(type="skill", title="Del desarrollador", body="x")
    out = cfg / "brain.zip"
    assert knowledge.export_brain(out)["estado"] == "exportado"
    assert "graph/nodes.jsonl" in zipfile.ZipFile(out).namelist()
    graph2 = cfg / "otro_graph"
    monkeypatch.setattr("atlasgeo_ai.brain.base_root", lambda: graph2)
    assert knowledge.import_brain(out)["estado"] == "importado"
    assert "Del desarrollador" in (graph2 / "nodes.jsonl").read_text(encoding="utf-8")


def test_import_rechaza_un_base_con_nodos_que_no_son_skill_ni_doc(cfg, monkeypatch):
    """Un zip con lecciones, errores o scripts en el grafo no se importa: el BASE solo publica skills y documentos."""
    import zipfile

    from atlasgeo_ai.tools import knowledge

    graph = cfg / "base_graph"
    monkeypatch.setattr("atlasgeo_ai.brain.base_root", lambda: graph)
    out = cfg / "malo.zip"
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("graph/nodes.jsonl", '{"id":"lesson:x","type":"lesson","title":"x","seq":1}\n')
    rep = knowledge.import_brain(out)
    assert rep["estado"] == "rechazado" and "lesson" in rep["motivo"]
    assert not (graph / "nodes.jsonl").exists()


def test_ya_no_se_exige_obsidian_en_las_alertas():
    from atlasgeo_ai.views.webui.helpers import pending_alerts

    keys = {a["key"] for a in pending_alerts({"system": {"git": "x"}, "obsidian": {}})}
    assert "obsidian" not in keys
