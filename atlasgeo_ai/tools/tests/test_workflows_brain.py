# ==============================================================================
# SCRIPT_ID: workflows_brain_tests
# DESCRIPTION: Workflows en el cerebro: un solo nodo por flujo colgado de workflows -> subcarpeta, con lo que hace,
#   necesita y produce dentro del nodo (sin nodos por paso ni por corrida); se borra al quitarlo con AtlasGeo, queda
#   `missing` si su archivo desaparece por fuera y cada corrida terminada suma un uso.
# INPUTS: {}
# OUTPUTS: {"asserts": "brain_reference/sync_brain/record_run/remove de tools/workflows.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json

import pytest

from atlasgeo_ai.brain import brain as brain_mod
from atlasgeo_ai.brain import references
from atlasgeo_ai.tools import config_store, workflow_folder, workflows

RECIPE = {"atlasgeo_workflow": 1, "name": "Pendiente",
          "steps": [{"id": "slope", "tool": "run_processing", "arguments": {"algorithm": "native:slope"}},
                    {"id": "save", "tool": "export_layers_to_gpkg", "arguments": {"layers": ["${slope}"]}}]}


@pytest.fixture()
def flujo(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    brain_mod.clear_brain_cache()
    workflow_folder.set_folder(str(tmp_path / "wf"))
    path = tmp_path / "wf" / "atlas" / "pendiente.atlas.json"
    path.write_text(json.dumps(RECIPE), encoding="utf-8")
    assert workflows.add(str(path))["estado"] == "ok"
    yield brain_mod.get_brain().write_store, path
    brain_mod.clear_brain_cache()


def test_un_nodo_por_flujo_bajo_workflows_y_su_subcarpeta(flujo):
    store, _ = flujo
    node = store.get_node("workflow:pendiente")
    assert node["meta"]["run_with"] == "workflow_run(name='Pendiente', parameters={...})"
    assert "run_processing -> export_layers_to_gpkg" in node["body"]
    sub, raiz = references.folder_id("workflows", "workflows/atlas"), references.folder_id("workflows", "workflows")
    part_of = {(e["src"], e["dst"]) for e in store.edges() if e["rel"] == "part_of"}
    assert part_of == {(node["id"], sub), (sub, raiz)}                  # nada por paso, nada colgado del flujo
    assert {n["type"] for n in store.nodes()} == {"workflow", "folder"}


def test_la_corrida_queda_en_su_nodo_sin_crear_nodos(flujo):
    store, _ = flujo
    workflows.record_run("Pendiente", {"job_id": "j1", "state": "done"})
    workflows.record_run("Pendiente", {"job_id": "j2", "state": "error", "error": "fallo"})
    node = store.get_node("workflow:pendiente")
    assert "Ultima corrida:** error" in node["body"]
    assert not store.nodes(type="job")


def test_la_corrida_va_al_linaje_y_su_error_al_cerebro(flujo):
    """Regla 3.1: cada corrida de un workflow queda en lineage.jsonl; si falla, su error se conecta al workflow."""
    from atlasgeo_ai.brain import lineage

    store, _ = flujo
    workflows.record_run("Pendiente", {"job_id": "j1", "state": "done", "params": {"dem": "a.tif"}, "duration_s": 3.2})
    workflows.record_run("Pendiente", {"job_id": "j2", "state": "error", "error": "sin memoria", "paso_fallido": 2})
    workflows.record_run("Pendiente", {"job_id": "j3", "state": "cancelled"})
    runs = [r for r in lineage.recent(10) if r.get("name") == "Pendiente"]
    assert [r["status"] for r in runs] == ["ok", "error", "cancelled"]
    assert runs[0]["params"] == {"dem": "a.tif"} and runs[0]["duration_s"] == 3.2
    errores = store.nodes(type="error")
    assert len(errores) == 1 and "paso 2" in errores[0]["body"]
    assert ("learned_from", "workflow:pendiente") in {(e["rel"], e["dst"]) for e in store.edges()
                                                       if e["src"] == errores[0]["id"]}


def test_quitar_borra_y_perder_el_archivo_marca_missing(flujo):
    store, path = flujo
    path.unlink()
    assert workflows.sync_all_brain() == {"workflows": 0}
    assert store.get_node("workflow:pendiente")["meta"]["missing"] is True
    assert references.lookup("pendiente slope export") is None
    workflows.remove("Pendiente")
    assert store.get_node("workflow:pendiente") is None


def test_registrar_un_flujo_sin_descripcion_avisa(flujo, tmp_path):
    con = tmp_path / "wf" / "atlas" / "con.atlas.json"
    con.write_text(json.dumps({**RECIPE, "name": "Con", "description": "Pendiente del DEM en grados"}), encoding="utf-8")
    assert "aviso_descripcion" not in workflows.add(str(con))
    sin = tmp_path / "wf" / "atlas" / "sin.atlas.json"
    sin.write_text(json.dumps({**RECIPE, "name": "Sin"}), encoding="utf-8")
    assert "Sin descripcion" in workflows.add(str(sin))["aviso_descripcion"]
