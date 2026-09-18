# ==============================================================================
# SCRIPT_ID: brain_wiring_tests
# DESCRIPTION: Tests de la integracion del cerebro en Atlas (B2): BrainVault
#   (sustituto de VaultManager), tools MCP de memoria/cerebro sobre el grafo,
#   validate/run de scripts que enlazan y hacen "latir" nodos, lineage de jobs con
#   su reporte, ingesta de documentos y ganchos de instalacion. Cerebro en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de brain.vault_adapter/hooks y su uso en el gateway"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.brain import Brain, GraphStore  # noqa: E402
from atlas_ai.brain.hooks import learn_installed, search_memory_sync  # noqa: E402
from atlas_ai.brain.vault_adapter import BrainVault, split_markdown  # noqa: E402
from atlas_ai.core.event_bus import EventBus  # noqa: E402
from atlas_ai.core.job_orchestrator import JobOrchestrator  # noqa: E402
from atlas_ai.executor.sandbox import Sandbox  # noqa: E402
from atlas_ai.gateway import local_tools  # noqa: E402
from atlas_ai.tools import script_registry  # noqa: E402

HEADER = (
    "# ==============================================================================\n"
    "# SCRIPT_ID: {sid}\n# DESCRIPTION: {desc}\n# INPUTS: {{}}\n# OUTPUTS: {{}}\n"
    "# DEPENDENCIES: []\n# EPSG_TARGET: dynamic\n"
    "# ==============================================================================\n"
)


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    b = Brain(learning=GraphStore(tmp_path / "learning", "learning"),
              base=GraphStore(tmp_path / "base", "base", writable=False), mode="production")
    monkeypatch.setattr("atlas_ai.brain.get_brain", lambda: b)       # handlers y hooks usan get_brain()
    monkeypatch.setattr("atlas_ai.brain.brain.get_brain", lambda: b)
    return b


def _run(coro):
    return asyncio.run(coro)


def _text(res) -> dict:
    return json.loads(res["content"][0]["text"])


# ------------------------------------------------------------------ BrainVault


def test_split_markdown_ignora_secciones_vacias():
    md = "# T\n\n## Alcance\nEsto define el alcance del documento completo.\n\n## Vacía\nx\n\n## Fin\nOtra sección con suficiente texto.\n"
    assert [t for t, _ in split_markdown(md)] == ["Alcance", "Fin"]


def test_brain_vault_interfaz_compatible(brain):
    v = BrainVault(logging.getLogger("t"), brain)
    assert v.ensure_structure()["estado"] == "ok"
    v.log_script(script_id="ndvi", server="executor", script_path="/x/ndvi.py", description="Calcula NDVI",
                 dependencies=["rasterio"], code="print(1)", inputs="{}", outputs="{}")
    jid = v.log_execution(task="Análisis", status="ok", summary="listo", sources=["a.tif"], memory_note="Usa UTM.",
                          script_id="ndvi")
    rid = v.record_report("Reporte X", "/r/x.pdf", job_node=jid)
    doc = v.ingest_text("# Norma\n\n## Alcance\nTexto del alcance de la norma técnica.\n", "Norma", source="n.docx")
    ids = {n["id"] for n in brain.learning.nodes()}
    assert {"script:ndvi", "mcp:executor", jid, rid, doc["full_doc"]} <= ids
    assert any(e["rel"] == "produced" and e["src"] == jid and e["dst"] == rid for e in brain.learning.edges())
    assert doc["section_count"] == 1 and doc["layer"] == "learning"
    recent = v.read_recent(5)
    assert recent["scripts"][0]["id"] == "script:ndvi" and recent["logs"][0]["id"] == jid
    assert any(r["title"].startswith("Lección") for r in recent["memoria"])


def test_script_used_hace_latir_el_nodo(brain):
    v = BrainVault(None, brain)
    v.log_script(script_id="s1", server="qgis", script_path="", description="d")
    before = brain.learning.get_node("script:s1")
    v.script_used("s1")
    after = brain.learning.get_node("script:s1")
    assert after["uses"] == 1 and after["seq"] > before["seq"]


# ------------------------------------------------------------------ tools MCP


def test_read_memory_y_search_memory(brain):
    v = BrainVault(None, brain)
    v.log_execution(task="Reproyección de capas", status="ok", summary="usé UTM 18S", memory_note="Siempre UTM.")
    assert _text(_run(local_tools._handle_read_memory(v, {"limit": 3})))["logs"]
    res = _text(_run(local_tools._handle_memory_search({"query": "reproyeccion utm"})))
    assert res and res[0]["layer"] == "learning" and "id" in res[0]
    only_docs = _text(_run(local_tools._handle_memory_search({"query": "utm", "sources": ["docs"]})))
    assert only_docs == []


def test_tools_del_cerebro_buscar_leer_listar(brain):
    n = brain.note("Trampa de CRS", "Nunca mezcles EPSG 4326 con métrico.", tags=["crs"])
    brain.learn_script("buffer_utm", "executor", description="Buffer en UTM")
    found = _text(_run(local_tools._handle_brain_search({"query": "crs", "brain": "learning"})))
    assert found["resultados"][0]["id"] == n["id"] and "_nota" in found
    read = _text(_run(local_tools._handle_brain_read({"nota": n["id"]})))
    assert read["title"] == "Trampa de CRS" and "EPSG" in read["body"]
    by_title = _text(_run(local_tools._handle_brain_read({"nota": "trampa crs"})))
    assert by_title["id"] == n["id"]
    scr = _text(_run(local_tools._handle_brain_read({"nota": "script:buffer_utm"})))
    assert scr["enlaces"] and scr["enlaces"][0]["rel"] == "part_of"
    assert _run(local_tools._handle_brain_read({"nota": "zzzz_nada"}))["isError"]
    listing = _text(_run(local_tools._handle_brain_list({"brain": "ambos"})))
    assert listing["learning"]["nodos"] >= 3 and listing["base"]["nodos"] == 0


# ------------------------------------------------------------------ validate / run


def test_validate_y_run_enlazan_y_hacen_latir(brain, tmp_path, monkeypatch):
    import atlas_ai.tools.graphify_mgr as gm

    monkeypatch.setattr(gm, "schedule_update", lambda logger=None: {"estado": "programado"})
    monkeypatch.setattr(local_tools, "register_validated", lambda *a, **k: {"estado": "ok"})
    runtime = tmp_path / "gen"
    monkeypatch.setattr(local_tools, "SCRIPTS_PATH", str(runtime))
    monkeypatch.setattr(script_registry, "brain_script_dirs", lambda: [])
    vault = BrainVault(None, brain)
    sandbox = Sandbox(logger=logging.getLogger("t"))
    code = HEADER.format(sid="hola_mundo", desc="Imprime hola") + "print('hola brain')\n"

    res = _run(local_tools._handle_validate_script(None, sandbox, vault,
                                                   {"script": code, "script_id": "hola_mundo", "save": True}))
    assert _text(res)["success"] is True
    node = brain.learning.get_node("script:hola_mundo")
    assert node and "hola" in node["body"] and node["meta"]["server"] == "executor"

    run = _run(local_tools._handle_run_script(None, sandbox, vault, {"script_id": "hola_mundo"}))
    assert _text(run)["success"] is True
    assert brain.learning.get_node("script:hola_mundo")["uses"] == 1


# ------------------------------------------------------------------ orquestador


def test_lineage_del_job_y_su_reporte_quedan_en_el_cerebro(brain, tmp_path):
    vault = BrainVault(None, brain)
    report = tmp_path / "rep.pdf"
    report.write_bytes(b"%PDF")
    out = tmp_path / "o.png"
    out.write_bytes(b"png")

    async def hook(job):
        return str(report)

    orch = JobOrchestrator(EventBus(), vault=vault, report_hook=hook)

    async def fn(job):
        return {"isError": False, "output_files": [str(out)], "content": []}

    _run(orch.track("analisis_dem", fn, lineage=True, report=True, params={"epsg": 32718}))
    types = {n["type"] for n in brain.learning.nodes()}
    assert {"job", "report"} <= types
    job = next(n for n in brain.learning.nodes(type="job"))
    assert "epsg: 32718" in job["body"] and "o.png" in job["summary"]
    assert any(e["rel"] == "produced" and e["src"] == job["id"] for e in brain.learning.edges())


# ------------------------------------------------------------------ ingesta e instalaciones


@pytest.mark.parametrize("mode", ["development", "production"])
def test_ingesta_por_defecto_entra_al_cerebro(brain, tmp_path, monkeypatch, mode):
    from atlas_ai.tools import ingest

    if mode == "development":
        brain.mode = "development"
        brain.base.writable = True
    doc = tmp_path / "norma.docx"
    doc.write_bytes(b"x")
    rep = ingest.ingest_file(doc, mode=mode, destino="docs",
                             converter=lambda p: "# Norma\n\n## Alcance\nEl alcance de la norma técnica es amplio.\n")
    layer = "base" if mode == "development" else "learning"
    assert rep["layer"] == layer and rep["section_count"] == 1
    assert brain.layer(layer).get_node("doc:norma")


def test_learn_installed_registra_mcp_y_skill(brain):
    assert learn_installed("mcp", "mi_mcp", source="https://x/y", description="externo", body="Tools: a, b")
    assert learn_installed("skill", "Mi_Skill", source="/tmp/s")
    ids = {n["id"] for n in brain.learning.nodes()}
    assert {"mcp:mi_mcp", "skill:mi_skill"} <= ids


def test_search_memory_sync_respeta_capas_y_fuentes(brain):
    brain.base.writable = True
    brain.base.upsert_node(type="lesson", title="Principio base de NDVI", body="ndvi base")
    brain.base.writable = False
    brain.note("NDVI local", "ndvi del usuario")
    both = search_memory_sync("ndvi")
    assert {r["layer"] for r in both} == {"base", "learning"}
    only = search_memory_sync("ndvi", sources=["learning"])
    assert {r["layer"] for r in only} == {"learning"}


def test_cli_memory_save_y_search(brain, capsys):
    from types import SimpleNamespace

    from atlas_ai.views.cli import handlers

    handlers._cmd_memory_save(SimpleNamespace(nota="Verifica siempre el CRS antes de unir capas", topic=None, tags="crs,capas"))
    assert "Nota guardada en el cerebro (learning)" in capsys.readouterr().out
    handlers._cmd_memory_search(SimpleNamespace(query="crs unir", sources=None, limit=5))
    assert "Verifica siempre el CRS" in capsys.readouterr().out or "verifica" in capsys.readouterr().out.lower()
