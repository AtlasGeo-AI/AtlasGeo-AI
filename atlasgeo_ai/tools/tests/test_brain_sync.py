# ==============================================================================
# SCRIPT_ID: brain_sync_tests
# DESCRIPTION: Sincronizacion de las referencias del cerebro con todas las fuentes locales y migracion del cerebro
#   viejo: reindex sin aplicar no toca nada; con aplicar quita los nodos sin referencia y las copias de codigo, y
#   conserva (actualizado) el nodo de un workflow registrado.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/brain_sync.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.tools import brain_sync, config_store, workflow_folder, workflows

RECIPE = {"atlasgeo_workflow": 1, "name": "Pendiente",
          "steps": [{"id": "slope", "tool": "run_processing", "arguments": {"algorithm": "native:slope"}}]}


@pytest.fixture()
def viejo(tmp_path, monkeypatch):
    """Un cerebro como el de antes: un script con codigo y id sin servidor, la ficha vieja de un workflow que sigue
    registrado y copias de codigo en brain_learning/scripts."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    brain_mod.clear_brain_cache()
    workflow_folder.set_folder(str(tmp_path / "wf"))
    path = tmp_path / "wf" / "atlas" / "pendiente.atlas.json"
    path.write_text(json.dumps(RECIPE), encoding="utf-8")
    workflows.add(str(path))
    store = brain_mod.get_brain().write_store
    store.upsert_node(type="script", title="ndvi", node_id="script:ndvi", body="```python\nprint(1)\n```",
                      meta={"server": "executor"})
    store.upsert_node(type="workflow", title="Pendiente", node_id="workflow:pendiente", meta={"software": "atlas"})
    copias = brain_sync.legacy_scripts_dir()
    copias.mkdir(parents=True)
    (copias / "ndvi.py").write_text("print(1)\n", encoding="utf-8")
    yield store
    brain_mod.clear_brain_cache()


def test_reindex_sin_aplicar_solo_informa(viejo):
    rep = brain_sync.reindex()
    assert rep["nodos_viejos"] == ["script:ndvi"] and rep["copias_de_codigo"] == ["ndvi.py"]
    assert viejo.get_node("script:ndvi") is not None and brain_sync.legacy_scripts_dir().is_dir()


def test_reindex_aplicado_quita_lo_viejo_y_conserva_el_workflow_registrado(viejo):
    rep = brain_sync.reindex(aplicar=True)
    assert rep["sincronizado"]["workflows"] == {"workflows": 1}
    assert viejo.get_node("script:ndvi") is None and not any(brain_sync.legacy_scripts_dir().iterdir())
    assert viejo.get_node("workflow:pendiente")["meta"]["ref"] == "Pendiente"
    assert brain_sync.reindex()["nodos_viejos"] == []                       # idempotente


def test_retira_los_trabajos_y_pasa_sus_lecciones_a_lo_que_usaban(viejo):
    viejo.upsert_node(type="job", title="corrida", node_id="job:1")
    viejo.upsert_node(type="job", title="otra", node_id="job:2")
    viejo.upsert_node(type="lesson", title="Leccion", node_id="lesson:l")
    viejo.add_edge("job:1", "workflow:pendiente", "uses")
    viejo.add_edge("lesson:l", "job:1", "learned_from")
    assert brain_sync.retire_jobs() == 2
    assert not viejo.nodes(type="job") and brain_sync.retire_jobs() == 0
    assert {(e["src"], e["rel"], e["dst"]) for e in viejo.edges()} >= {("lesson:l", "learned_from", "workflow:pendiente")}


def test_reindex_aplicado_conserva_las_metricas_de_uso(viejo):
    from atlasgeo_ai.paths import scripts_usage_path

    usage = scripts_usage_path()
    usage.parent.mkdir(parents=True, exist_ok=True)
    usage.write_text('{"ndvi": 3}', encoding="utf-8")
    assert usage.name not in brain_sync.reindex()["copias_de_codigo"]
    brain_sync.reindex(aplicar=True)
    assert usage.read_text(encoding="utf-8") == '{"ndvi": 3}'
