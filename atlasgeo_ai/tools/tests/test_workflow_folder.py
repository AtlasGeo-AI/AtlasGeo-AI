# ==============================================================================
# SCRIPT_ID: workflow_folder_tests
# DESCRIPTION: Carpeta de workflows del usuario: subcarpetas por programa, registro automatico de lo que se deja
#   ahi (y no de lo que el usuario quito), mover los workflows del perfil y de la carpeta anterior, copiar al
#   registrar, aviso de archivo mal ubicado, problemas de la receta en el listado, editor y abrir.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools/workflow_folder.py y la carpeta en tools/workflows.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from atlasgeo_ai.tools import config_store, workflow_folder, workflows

RECIPE = {"atlasgeo_workflow": 1, "name": "Pendiente",
          "steps": [{"id": "slope", "tool": "run_processing", "arguments": {"algorithm": "native:slope"}}]}
MODEL3 = '<!DOCTYPE model>\n<Option type="Map"><Option type="Map" name="children"/></Option>\n'


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


def test_carpeta_subcarpetas_y_registro_automatico(perfil):
    assert workflows.folder() is None and workflows.recipes_dir() is None
    res = workflow_folder.set_folder(str(perfil / "wf"))
    assert res["estado"] == "ok" and res["subcarpetas"] == sorted(workflows.SOFTWARE_DIRS.values())
    for sub in workflows.SOFTWARE_DIRS.values():
        assert (perfil / "wf" / sub).is_dir()
    (perfil / "wf" / "atlas" / "pendiente.atlas.json").write_text(json.dumps(RECIPE), encoding="utf-8")
    (perfil / "wf" / "qgis" / "cuencas.model3").write_text(MODEL3, encoding="utf-8")
    (perfil / "wf" / "arcgis" / "mal.model3").write_text(MODEL3, encoding="utf-8")     # en la subcarpeta equivocada
    (perfil / "wf" / "atlas" / "notas.json").write_text("{}", encoding="utf-8")          # no es un workflow
    items = {i["nombre"]: i for i in workflows.listing()}
    assert set(items) == {"Pendiente", "cuencas", "mal"}
    assert items["Pendiente"]["software"] == "atlas" and items["Pendiente"]["problemas"] == []
    assert items["cuencas"]["en_carpeta"] and "mal_ubicado" not in items["cuencas"]
    assert "va en 'qgis'" in items["mal"]["mal_ubicado"]
    nota = workflows.remove("mal")["nota"]
    assert "no se volvera a registrar solo" in nota
    assert "mal" not in {i["nombre"] for i in workflows.listing()}                     # quitado: no vuelve solo
    assert workflows.add(str(perfil / "wf" / "arcgis" / "mal.model3"))["estado"] == "ok"   # salvo que lo registre


def test_mover_del_perfil_y_copiar_al_registrar(perfil):
    legacy = workflows.legacy_recipes_dir()
    legacy.mkdir(parents=True)
    (legacy / "vieja.atlas.json").write_text(json.dumps({**RECIPE, "name": "Vieja"}), encoding="utf-8")
    assert workflows.add(str(legacy / "vieja.atlas.json"))["estado"] == "ok"
    res = workflow_folder.set_folder(str(perfil / "wf"))                               # las del perfil, siempre
    assert res["movidos"] == ["Vieja"] and not (legacy / "vieja.atlas.json").exists()
    assert Path(workflows.info("Vieja")["path"]) == (perfil / "wf" / "atlas" / "vieja.atlas.json").resolve()
    assert workflow_folder.set_folder(str(perfil / "wf2"))["movidos"] == []            # la anterior, solo con mover
    workflow_folder.set_folder(str(perfil / "wf"))
    res = workflow_folder.set_folder(str(perfil / "wf2"), mover=True)
    assert res["movidos"] == ["Vieja"] and workflows.info("Vieja")["path"].startswith(str((perfil / "wf2").resolve()))
    fuera = perfil / "descargas" / "cuencas.model3"
    fuera.parent.mkdir()
    fuera.write_text(MODEL3, encoding="utf-8")
    res = workflows.add(str(fuera), copiar=True)
    assert res["estado"] == "ok" and res["path"] == str((perfil / "wf2" / "qgis" / "cuencas.model3").resolve())
    assert fuera.exists()                                                               # copia: el original queda
    assert "Ya existe" in workflows.add(str(fuera), "otro", copiar=True)["error"]       # nunca sobrescribe


def test_editor_y_abrir(perfil, monkeypatch):
    workflow_folder.set_folder(str(perfil / "wf"))
    (perfil / "wf" / "atlas" / "p.atlas.json").write_text(json.dumps(RECIPE), encoding="utf-8")
    (perfil / "wf" / "qgis" / "cuencas.model3").write_text(MODEL3, encoding="utf-8")
    workflows.listing()
    launched, opened = [], []
    monkeypatch.setattr(workflow_folder, "_launch", launched.append)
    monkeypatch.setattr(workflow_folder, "_system_open", lambda path, reveal=False: opened.append((path, reveal)))
    assert "No encuentro el editor" in workflow_folder.set_editor("editor-que-no-existe")["error"]
    exe = perfil / "miedit.exe"
    exe.write_bytes(b"")
    assert workflow_folder.set_editor(str(exe))["estado"] == "ok"
    res = workflow_folder.open_workflow("Pendiente")
    assert res["estado"] == "ok" and launched[-1] == [str(exe.resolve()), str((perfil / "wf" / "atlas" / "p.atlas.json").resolve())]
    workflow_folder.open_workflow("cuencas")                                            # de un programa: app del sistema
    assert opened[-1][0].name == "cuencas.model3" and len(launched) == 1
    workflow_folder.open_workflow("Pendiente", carpeta=True)
    assert opened[-1][1] is True
    workflow_folder.open_workflow("", carpeta=True)
    assert opened[-1][0] == (perfil / "wf").resolve()
    assert "No hay un workflow" in workflow_folder.open_workflow("nada")["error"]


def test_webui_muestra_la_carpeta_y_los_botones(perfil):
    from atlasgeo_ai.tools import console
    from atlasgeo_ai.views.webui.views import registry

    html = registry.render("workflows", console.state())
    assert 'data-modal-tpl="tpl-wf-folder"' in html and "Aún no hay carpeta de workflows" in html
    assert html.count('data-kind="set-workflows-folder"') == 2 and 'name="nombre"' in html     # usar o crear
    assert "set-workflows-editor" not in html and 'id="wf-editor"' not in html       # sin elegir editor de texto
    (perfil / "base").mkdir()
    job = type("Job", (), {"emit": lambda self, *a: None})()
    asyncio.run(console.h_set_workflows_folder(job, {"path": str(perfil / "base"), "nombre": "Mis workflows"}))
    assert workflows.folder() == (perfil / "base" / "Mis workflows").resolve()
    with pytest.raises(SystemExit, match="Ya existe"):
        asyncio.run(console.h_set_workflows_folder(job, {"path": str(perfil / "base"), "nombre": "Mis workflows"}))
    (workflows.folder() / "atlas" / "p.atlas.json").write_text(json.dumps(RECIPE), encoding="utf-8")
    html = registry.render("workflows", console.state())
    assert "Pendiente" in html and 'data-job="open-workflow"' in html and 'data-job="open-workflow-folder"' in html
    assert 'data-kind="add-workflow"' in html and "Mis workflows" in html
    for kind in ("set-workflows-folder", "open-workflow", "open-workflow-folder"):
        assert kind in console.HANDLERS and kind in console.TITLES


def test_abrir_receta_desde_un_archivo(tmp_path, monkeypatch):
    import json

    from atlasgeo_ai.tools import config_store, workflow_folder, workflows

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    workflow_folder.set_folder(str(tmp_path / "wf"))
    receta = {"atlasgeo_workflow": 1, "steps": [{"id": "a", "tool": "gee_search", "arguments": {}}]}
    en_carpeta = tmp_path / "wf" / "atlas" / "ndvi.atlas.json"
    en_carpeta.write_text(json.dumps({**receta, "name": "NDVI"}), encoding="utf-8")
    res = workflows.open_recipe_file(str(en_carpeta))
    assert res["nombre"] == "NDVI" and res["recipe"]["steps"][0]["id"] == "a"
    fuera = tmp_path / "otra" / "suelo.atlas.json"                  # fuera de la carpeta: se registra donde esta
    fuera.parent.mkdir()
    fuera.write_text(json.dumps({**receta, "name": "Suelo"}), encoding="utf-8")
    res = workflows.open_recipe_file(str(fuera))
    assert res["nombre"] == "Suelo" and workflows.info("Suelo")["path"] == str(fuera.resolve())
    assert workflows.open_recipe_file(str(fuera))["nombre"] == "Suelo"   # la segunda vez no se duplica
    (tmp_path / "x.json").write_text("{}", encoding="utf-8")
    assert "no es una receta" in workflows.open_recipe_file(str(tmp_path / "x.json"))["error"]
    assert "No existe" in workflows.open_recipe_file(str(tmp_path / "nada.atlas.json"))["error"]


def test_el_llm_edita_la_receta_abierta_sin_pisar_cambios(tmp_path, monkeypatch):
    import asyncio
    import json

    from atlasgeo_ai.gateway import local_tools
    from atlasgeo_ai.tools import config_store, workflow_folder, workflow_live, workflows

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    workflow_folder.set_folder(str(tmp_path / "wf"))
    guardada = {"steps": [{"id": "a", "tool": "gee_search", "arguments": {}}]}
    stamp = workflows.write_recipe("NDVI", guardada)["stamp"]
    # El editor tiene abierta NDVI con un cambio sin guardar (otra caja): el LLM parte de eso, no del archivo.
    en_pantalla = {"steps": guardada["steps"] + [{"id": "b", "tool": "gee_export", "arguments": {}}]}
    workflow_live.publish_editor("NDVI", en_pantalla, True, stamp)

    def call(args):
        res = asyncio.run(local_tools._handle_workflow_canvas(None, args))
        return res, json.loads(res["content"][0]["text"])

    _, abierta = call({"action": "open"})
    assert abierta["open"] and abierta["name"] == "NDVI" and abierta["dirty"]
    _, begun = call({"action": "begin", "name": "NDVI"})
    assert begun["base"] == "editor" and [s["id"] for s in begun["recipe"]["steps"]] == ["a", "b"]
    _, otra = call({"action": "begin", "name": "Otra"})
    assert otra["base"] == "nueva"
    # Con el editor abierto, workflow_save se niega: crear o editar se hace en vivo, a la vista del usuario
    for nombre in ("NDVI", "Otra"):
        res = asyncio.run(local_tools._handle_workflow_save({"name": nombre, "recipe": guardada, "overwrite": True}))
        assert res["isError"] and "EN VIVO con workflow_canvas" in res["content"][0]["text"]
    monkeypatch.setattr(workflow_live, "editor_open", lambda: None)                 # editor cerrado: si guarda
    res = asyncio.run(local_tools._handle_workflow_save({"name": "Otra", "recipe": guardada}))
    assert not res.get("isError"), res
    # Si el archivo cambia fuera del editor, guardar con la huella vieja da conflicto (y sin huella se sobrescribe).
    workflows.write_recipe("NDVI", {"steps": [{"id": "z", "tool": "gee_search", "arguments": {}}]})
    conflict = workflows.write_recipe("NDVI", en_pantalla, expected_stamp=stamp)
    assert conflict["conflict"] and "cambio fuera del editor" in conflict["error"]
    assert workflows.write_recipe("NDVI", en_pantalla)["estado"] == "ok"
