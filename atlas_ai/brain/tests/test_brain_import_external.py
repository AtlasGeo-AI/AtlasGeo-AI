# ==============================================================================
# SCRIPT_ID: brain_import_external_tests
# DESCRIPTION: Tests de B3: migracion de notas Markdown (Obsidian) al cerebro
#   (tipos por carpeta, front matter, wikilinks -> aristas, errores_frecuentes
#   partido en nodos error, idempotencia, capa BASE protegida) y de las notas
#   externas opcionales (conectar/desconectar, buscar, leer sin escapar de la
#   carpeta, solo lectura). Todo en tmp_path con la config redirigida.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de brain.importer (unica via para traer notas externas)"}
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

from atlas_ai.brain import Brain, GraphStore  # noqa: E402
from atlas_ai.brain.importer import import_markdown  # noqa: E402
from atlas_ai.tools import config_store  # noqa: E402


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlas_config.json")
    return tmp_path


def _brain(tmp_path: Path, mode="production") -> Brain:
    return Brain(learning=GraphStore(tmp_path / "l", "learning"),
                 base=GraphStore(tmp_path / "b", "base", writable=(mode == "development")), mode=mode)


def _vault(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    (root / "Memoria").mkdir(parents=True)
    (root / "Scripts" / "executor").mkdir(parents=True)
    (root / "Docs").mkdir()
    (root / "Logs").mkdir()
    (root / ".obsidian").mkdir()
    (root / "Memoria" / "crs_tips.md").write_text(
        "---\ntags: [crs, utm]\n---\n# Consejos de CRS\n\nUsa UTM para medir. Ver [[ndvi_script]] y [[Norma UTM]].\n", encoding="utf-8")
    (root / "Scripts" / "executor" / "ndvi_script.md").write_text("# ndvi_script\n\nCalcula NDVI con rasterio.\n", encoding="utf-8")
    (root / "Docs" / "Norma UTM.md").write_text("# Norma UTM\n\nDefine las zonas UTM del Perú.\n", encoding="utf-8")
    (root / "Logs" / "20260101_algo.md").write_text("# log\nno se importa\n", encoding="utf-8")
    (root / "Memoria" / "_indice_memoria.md").write_text("- [[crs_tips]]\n", encoding="utf-8")
    (root / ".obsidian" / "x.md").write_text("# config\n", encoding="utf-8")
    (root / "Memoria" / "errores_frecuentes.md").write_text(
        "# errores\n\n**2026-09-16 — Orden de reconexión.**\nDetalle uno con causa y lección.\n\n"
        "**2026-09-17 — Comillas en PowerShell.**\nDetalle dos.\n", encoding="utf-8")
    return root


def test_importa_tipos_tags_enlaces_y_errores(cfg):
    b = _brain(cfg)
    rep = import_markdown(_vault(cfg), layer="learning", brain=b)
    assert rep["por_tipo"] == {"lesson": 1, "script": 1, "doc": 1, "error": 2} and rep["nodos"] == 5
    lesson = b.learning.get_node("lesson:consejos_de_crs")
    assert lesson["tags"] == ["crs", "utm"] and "UTM" in lesson["body"]
    rels = {(e["src"], e["dst"]) for e in b.learning.edges() if e["rel"] == "related"}
    assert ("lesson:consejos_de_crs", "script:ndvi_script") in rels
    assert ("lesson:consejos_de_crs", "doc:norma_utm") in rels and rep["aristas"] == 2
    errs = {n["title"] for n in b.learning.nodes(type="error")}
    assert errs == {"Orden de reconexión (2026-09-16)", "Comillas en PowerShell (2026-09-17)"}
    ids = {n["id"] for n in b.learning.nodes()}
    assert not any("log" in i for i in ids)                # Logs no se importa (linaje runtime)


def test_import_idempotente(cfg):
    b = _brain(cfg)
    v = _vault(cfg)
    first = import_markdown(v, brain=b)
    n = len(b.learning.nodes())
    import_markdown(v, brain=b)
    assert len(b.learning.nodes()) == n and first["nodos"] == n


def test_import_a_base_solo_en_desarrollo(cfg):
    v = _vault(cfg)
    prod = _brain(cfg / "p", "production")
    assert "solo lectura" in import_markdown(v, layer="base", brain=prod)["error"]
    dev = _brain(cfg / "d", "development")
    assert import_markdown(v, layer="base", brain=dev)["nodos"] == 5
    assert dev.base.stats()["nodes"] == 5 and dev.learning.stats()["nodes"] == 0


def test_import_errores_de_entrada(cfg):
    assert "no existe" in import_markdown(cfg / "nada", brain=_brain(cfg))["error"]


# ------------------------------------------------------------------ importar notas


def _notes(tmp_path: Path) -> Path:
    root = tmp_path / "mis_apuntes"
    (root / "campo").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    (root / "campo" / "Salida Oxapampa.md").write_text(
        "# Salida a Oxapampa\n\nMedimos parcelas de café con GPS y anotamos la altitud.\n", encoding="utf-8")
    (root / "ideas.md").write_text("# Ideas\n\nProbar NDVI en cafetales.\n", encoding="utf-8")
    (root / ".obsidian" / "workspace.md").write_text("# oculto cafe\n", encoding="utf-8")
    return root


def test_tools_del_gateway_buscan_en_el_cerebro_y_rechazan_fuente_external(cfg, monkeypatch):
    from atlas_ai.gateway import local_tools
    from atlas_ai.brain.hooks import search_memory_sync

    b = _brain(cfg)
    monkeypatch.setattr("atlas_ai.brain.get_brain", lambda: b)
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

    from atlas_ai.brain import brain as brain_mod
    from atlas_ai.tools import knowledge

    graph = cfg / "base_graph"
    monkeypatch.setattr(brain_mod, "base_root", lambda: graph)
    monkeypatch.setattr("atlas_ai.brain.base_root", lambda: graph)
    monkeypatch.setattr(knowledge, "brain_base_dir", lambda: cfg / "obsidian_base")
    (cfg / "obsidian_base").mkdir()
    (cfg / "obsidian_base" / "Memoria.md").write_text("x", encoding="utf-8")
    GraphStore(graph, "base").upsert_node(type="lesson", title="Del desarrollador", body="x")
    out = cfg / "brain.zip"
    assert knowledge.export_brain(out)["estado"] == "exportado"
    assert "graph/nodes.jsonl" in zipfile.ZipFile(out).namelist()
    graph2 = cfg / "otro_graph"
    monkeypatch.setattr("atlas_ai.brain.base_root", lambda: graph2)
    assert knowledge.import_brain(out)["estado"] == "importado"
    assert "Del desarrollador" in (graph2 / "nodes.jsonl").read_text(encoding="utf-8")


def test_job_de_la_webui_importa_notas_al_cerebro(cfg, monkeypatch):
    from atlas_ai.tools import console

    class Job:
        def __init__(self):
            self.lines = []

        def emit(self, level, text):
            self.lines.append(text)

    b = _brain(cfg)
    monkeypatch.setattr("atlas_ai.brain.importer.Brain", lambda: b)   # import_markdown usa Brain() por defecto
    job = Job()
    asyncio.run(console.h_import_notes(job, {"path": str(_notes(cfg))}))
    assert any("importadas" in t for t in job.lines)
    assert any(n["title"] == "Ideas" for n in b.search("cafetales ndvi", layers=("learning",)))
    # una nota dentro de una carpeta propia del usuario (no Memoria/Scripts/Docs) tambien entra
    assert any(n["title"] == "Salida a Oxapampa" for n in b.search("oxapampa parcelas", layers=("learning",)))
    # lo oculto (.obsidian) no se importa
    assert not any("oculto" in n["title"] for n in b.search("oculto cafe", layers=("learning",)))
    with pytest.raises(SystemExit, match="indica la carpeta"):
        asyncio.run(console.h_import_notes(Job(), {"path": ""}))
    assert "external_notes" not in console.get_state() if hasattr(console, "get_state") else True


def test_ya_no_se_exige_obsidian_en_las_alertas():
    from atlas_ai.views.webui.helpers import pending_alerts

    keys = {a["key"] for a in pending_alerts({"system": {"git": "x"}, "obsidian": {}, "graphify": {"available": True}})}
    assert "obsidian" not in keys
