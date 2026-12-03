# ==============================================================================
# SCRIPT_ID: brain_wiring_tests
# DESCRIPTION: Tests de la integracion del cerebro en AtlasGeo (B2): BrainVault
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

from atlasgeo_ai.brain import Brain, GraphStore  # noqa: E402
from atlasgeo_ai.brain.hooks import learn_installed, search_memory_sync  # noqa: E402
from atlasgeo_ai.brain.vault_adapter import BrainVault, split_markdown  # noqa: E402
from atlasgeo_ai.core.event_bus import EventBus  # noqa: E402
from atlasgeo_ai.core.job_orchestrator import JobOrchestrator  # noqa: E402
from atlasgeo_ai.executor.sandbox import Sandbox  # noqa: E402
from atlasgeo_ai.gateway import local_tools  # noqa: E402
from atlasgeo_ai.tools import script_registry  # noqa: E402

HEADER = (
    "# ==============================================================================\n"
    "# SCRIPT_ID: {sid}\n# DESCRIPTION: {desc}\n# INPUTS: {{}}\n# OUTPUTS: {{}}\n"
    "# DEPENDENCIES: []\n# EPSG_TARGET: dynamic\n"
    "# ==============================================================================\n"
)


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    b = Brain(learning=GraphStore(tmp_path / "learning", "learning"),
              base=GraphStore(tmp_path / "base", "base", writable=False))
    monkeypatch.setattr("atlasgeo_ai.brain.get_brain", lambda: b)       # handlers y hooks usan get_brain()
    monkeypatch.setattr("atlasgeo_ai.brain.brain.get_brain", lambda: b)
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
    jid = v.log_execution(task="Análisis", status="ok", summary="listo", sources=["a.tif"], memory_note="Usa UTM.")
    doc = v.ingest_text("# Norma\n\n## Alcance\nTexto del alcance de la norma técnica.\n", "Norma", source="n.docx")
    ids = {n["id"] for n in brain.learning.nodes()}
    assert {jid, doc["full_doc"]} <= ids
    assert doc["section_count"] == 1 and doc["layer"] == "learning"
    recent = v.read_recent(5)
    assert "logs" not in recent                     # los trabajos no se cargan al iniciar: solo lecciones y scripts
    assert any(r["title"].startswith("Lección") for r in recent["memoria"])


# ------------------------------------------------------------------ tools MCP


def test_read_memory_y_search_memory(brain):
    v = BrainVault(None, brain)
    v.log_execution(task="Reproyección de capas", status="ok", summary="usé UTM 18S", memory_note="Siempre UTM.")
    assert _text(_run(local_tools._handle_read_memory(v, {"limit": 3})))["memoria"]
    res = _text(_run(local_tools._handle_memory_search({"query": "reproyeccion utm"})))
    assert res and res[0]["layer"] == "learning" and "id" in res[0]
    only_docs = _text(_run(local_tools._handle_memory_search({"query": "utm", "sources": ["docs"]})))
    assert only_docs == []


def test_los_trabajos_no_entran_en_las_busquedas_salvo_que_se_pidan(brain):
    """Son historial: sin pedirlos no tapan a las lecciones ni gastan contexto."""
    v = BrainVault(None, brain)
    v.log_execution(task="NDVI Landsat Oxapampa", status="ok", summary="ndvi landsat oxapampa listo",
                    memory_note="En Landsat el ndvi usa nir y red en reflectancia.")
    tipos = lambda res: {r["source"] for r in res}                                       # noqa: E731
    assert tipos(_text(_run(local_tools._handle_memory_search({"query": "ndvi landsat"})))) == {"lesson"}
    assert "job" in tipos(_text(_run(local_tools._handle_memory_search({"query": "ndvi landsat",
                                                                          "sources": ["logs"]}))))
    found = _text(_run(local_tools._handle_brain_search({"query": "ndvi landsat"})))["resultados"]
    assert {r["tipo"] for r in found} == {"lesson"}
    found = _text(_run(local_tools._handle_brain_search({"query": "ndvi landsat", "tipos": ["job"]})))["resultados"]
    assert {r["tipo"] for r in found} == {"job"}


def test_tools_del_cerebro_buscar_leer_listar(brain):
    n = brain.note("Trampa de CRS", "Nunca mezcles EPSG 4326 con métrico.", tags=["crs"])
    brain.add("script", "buffer_utm", node_id="script:buffer_utm", summary="Buffer en UTM")
    brain.link("script:buffer_utm", brain._ensure("mcp:executor", "mcp", "executor"), "part_of")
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
    runtime = tmp_path / "gen"
    monkeypatch.setattr(local_tools, "SCRIPTS_PATH", str(runtime))
    monkeypatch.setattr(script_registry, "brain_script_dirs", lambda: [])
    vault = BrainVault(None, brain)
    sandbox = Sandbox(logger=logging.getLogger("t"))
    code = HEADER.format(sid="hola_mundo", desc="Imprime hola") + "print('hola brain')\n"

    res = _run(local_tools._handle_validate_script(None, sandbox, vault,
                                                   {"script": code, "script_id": "hola_mundo", "save": True}))
    assert _text(res)["success"] is True
    node = brain.learning.get_node("script:executor_hola_mundo")
    assert node["summary"] == "Imprime hola" and node["meta"]["server"] == "executor"
    assert "print(" not in node["body"] and "run_generated_script(script_id='hola_mundo'" in node["body"]

    run = _run(local_tools._handle_run_script(None, sandbox, vault, {"script_id": "hola_mundo"}))
    assert _text(run)["success"] is True
    assert brain.learning.get_node("script:executor_hola_mundo")["uses"] == 1


# ------------------------------------------------------------------ orquestador


def test_lineage_del_job_queda_en_el_cerebro(brain, tmp_path):
    vault = BrainVault(None, brain)
    out = tmp_path / "o.png"
    out.write_bytes(b"png")
    orch = JobOrchestrator(EventBus(), vault=vault)

    async def fn(job):
        return {"isError": False, "output_files": [str(out)], "content": []}

    _run(orch.track("analisis_dem", fn, lineage=True, params={"epsg": 32718}))
    job = next(n for n in brain.learning.nodes(type="job"))
    assert "epsg: 32718" in job["body"] and "o.png" in job["summary"]


# ------------------------------------------------------------------ ingesta e instalaciones


@pytest.mark.parametrize("base,layer", [
    (False, "learning"),     # por defecto va a aprendizaje
    (True, "base"),          # solo con --base (documento del desarrollador)
])
def test_ingesta_por_defecto_entra_al_cerebro(brain, tmp_path, monkeypatch, base, layer):
    from atlasgeo_ai.tools import ingest

    brain.base.writable = base
    doc = tmp_path / "norma.docx"
    doc.write_bytes(b"x")
    rep = ingest.ingest_file(doc, destino="docs", base=base,
                             converter=lambda p: "# Norma\n\n## Alcance\nEl alcance de la norma técnica es amplio.\n")
    assert rep["layer"] == layer and rep["section_count"] == 1
    assert brain.layer(layer).get_node("doc:norma")


def test_learn_installed_registra_skill(brain):
    assert learn_installed("skill", "Mi_Skill", source="/tmp/s")
    ids = {n["id"] for n in brain.learning.nodes()}
    assert "skill:mi_skill" in ids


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

    from atlasgeo_ai.views.cli import handlers

    handlers._cmd_memory_save(SimpleNamespace(nota="Verifica siempre el CRS antes de unir capas", topic=None, tags="crs,capas"))
    assert "Nota guardada en el cerebro (learning)" in capsys.readouterr().out
    handlers._cmd_memory_search(SimpleNamespace(query="crs unir", sources=None, limit=5))
    assert "Verifica siempre el CRS" in capsys.readouterr().out or "verifica" in capsys.readouterr().out.lower()


def test_leer_nota_acepta_id_y_da_error_claro_sin_nota():
    from atlasgeo_ai.gateway import local_tools

    r = _run(local_tools._handle_brain_read({}))
    assert r["isError"] and "nota" in r["content"][0]["text"]
    r2 = _run(local_tools._handle_brain_read({"id": "zzzz_nada"}))
    assert r2["isError"] and "no existe" in r2["content"][0]["text"]   # `id` ya no revienta con KeyError
