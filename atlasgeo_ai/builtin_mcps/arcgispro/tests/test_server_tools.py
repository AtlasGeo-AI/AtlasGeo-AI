"""Prueba las tools de Layer A (server.py) end-to-end a nivel de funcion
Python (sin levantar el transporte stdio de FastMCP), sustituyendo
arcgis_mcp.bridge.run_job por un doble en memoria. @mcp.tool() en la
libreria mcp.server.fastmcp devuelve la funcion original sin envolverla,
asi que las tools se pueden invocar directamente como corutinas.
"""

from __future__ import annotations

import asyncio
import os

BS = chr(92)

import pytest

from arcgis_mcp import server
from arcgis_mcp.bridge import WorkerFailure


@pytest.fixture(autouse=True)
def _reset_path_guard():
    server._path_guard_singleton = None
    yield
    server._path_guard_singleton = None


@pytest.fixture(autouse=True)
def _sin_pro_real(monkeypatch):
    """Los tests no deben depender de que ArcGISPro.exe corra en la maquina de desarrollo."""
    monkeypatch.setattr(server, "_pro_running", lambda: False)


@pytest.fixture()
def allowed_root(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", str(tmp_path))
    return tmp_path


def _install_fake_run_job(monkeypatch, calls, *, result=None, raises=None):
    async def _fake_run_job(action, params=None, *, timeout=300.0, **kwargs):
        calls.append((action, params, timeout))
        if raises is not None:
            raise raises
        return result

    monkeypatch.setattr(server, "run_job", _fake_run_job)


def test_health_check_reports_missing_arcpy_python_path(monkeypatch, allowed_root):
    monkeypatch.delenv("ARCPY_PYTHON_PATH", raising=False)
    outcome = asyncio.run(server.health_check())
    assert outcome["status"] == "error" and outcome["error_type"] == "BridgeConfigError"
    assert outcome["arcpy_python_path_configured"] is False
    assert outcome["allowed_roots"] == [str(allowed_root.resolve())]


def test_run_arcpy_tool_requires_confirm_for_destructive_name(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"whatever": True})
    # run_arcpy_tool no valida el regex el mismo (eso lo hace worker.py), pero
    # confirmamos que sin confirm=true una tool "destructiva" no llega al worker.
    outcome = asyncio.run(
        server.run_arcpy_tool(toolbox="management", tool_name="DeleteRows", params={})
    )
    assert outcome["status"] == "confirmation_required"
    assert calls == []


def test_run_arcpy_tool_confirmed_destructive_reaches_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="management", tool_name="DeleteRows", params={}, confirm=True
        )
    )
    assert outcome == {"status": "ok", "result": "deleted"}
    assert calls == [("run_generic_tool", {"toolbox": "management", "tool_name": "DeleteRows", "params": {}}, 300.0)]


def test_run_arcpy_tool_resolves_declared_path_params(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    out_file = allowed_root / "out.shp"
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="analysis",
            tool_name="Buffer",
            params={"in_features": "roads", "out_feature_class": str(out_file)},
            path_params=["out_feature_class"],
        )
    )
    assert outcome["status"] == "ok"
    action, params, _timeout = calls[0]
    assert params["params"]["out_feature_class"] == str(out_file.resolve())


def test_run_arcpy_tool_rejects_path_outside_allowed_roots(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outside = tmp_path_factory.mktemp("outside") / "evil.shp"
    outcome = asyncio.run(
        server.run_arcpy_tool(
            toolbox="analysis",
            tool_name="Buffer",
            params={"out_feature_class": str(outside)},
            path_params=["out_feature_class"],
        )
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "PathAccessError"
    assert calls == []


def test_delete_dataset_requires_confirm(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    outcome = asyncio.run(server.delete_dataset(path=str(allowed_root / "x.gdb")))
    assert outcome["status"] == "confirmation_required"
    assert calls == []


def test_delete_dataset_confirmed_calls_worker_with_resolved_path(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="deleted")
    target = allowed_root / "x.gdb"
    outcome = asyncio.run(server.delete_dataset(path=str(target), confirm=True))
    assert outcome == {"status": "ok", "result": "deleted"}
    action, params, _timeout = calls[0]
    assert action == "curated:delete_dataset"
    assert params["path"] == str(target.resolve())


def test_buffer_features_translates_worker_failure_to_error_envelope(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(
        monkeypatch, calls, raises=WorkerFailure({"type": "ArcpyExecutionError", "message": "boom"})
    )
    outcome = asyncio.run(
        server.buffer_features(
            in_path=str(allowed_root / "roads.shp"),
            out_path=str(allowed_root / "buf.shp"),
            distance="10 Meters",
        )
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "ArcpyExecutionError"


def test_buffer_features_without_allowed_roots_fails_closed(monkeypatch):
    monkeypatch.delenv("ARCGIS_MCP_ALLOWED_ROOTS", raising=False)
    server._path_guard_singleton = None
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outcome = asyncio.run(
        server.buffer_features(in_path="roads.shp", out_path="buf.shp", distance="10 Meters")
    )
    assert outcome["status"] == "error"
    assert outcome["error_type"] == "PathAccessError"
    assert calls == []


def test_list_arcpy_toolboxes_delegates_to_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"toolboxes": ["management", "analysis"]})
    outcome = asyncio.run(server.list_arcpy_toolboxes())
    assert outcome == {"status": "ok", "result": {"toolboxes": ["management", "analysis"]}}
    assert calls[0][0] == "list_toolbox_members"


def test_search_arcpy_tools_delegates_to_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"query": "buffer", "total": 1, "matches": []})
    outcome = asyncio.run(server.search_arcpy_tools(query="buffer"))
    assert outcome["status"] == "ok"
    assert calls[0] == ("curated:search_tools", {"query": "buffer"}, 60.0)


def test_define_raster_projection_resuelve_ruta_y_llama_al_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"raster_path": "img.tif", "spatial_reference": "4326"})
    raster = allowed_root / "img.tif"
    outcome = asyncio.run(server.define_raster_projection(raster_path=str(raster), spatial_reference="4326"))
    assert outcome["status"] == "ok"
    action, params, _ = calls[0]
    assert action == "curated:define_raster_projection"
    assert params["raster_path"] == str(raster.resolve())


def test_georeference_raster_resuelve_rutas_y_pasa_puntos_de_control(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"out_path": "b.tif"})
    in_raster = allowed_root / "a.tif"
    out_raster = allowed_root / "b.tif"
    outcome = asyncio.run(
        server.georeference_raster(
            in_path=str(in_raster), out_path=str(out_raster),
            source_control_points=[[0, 0], [10, 0], [0, 10]],
            target_control_points=[[100, 200], [110, 200], [100, 210]],
        )
    )
    assert outcome["status"] == "ok"
    action, params, _ = calls[0]
    assert action == "curated:georeference_raster"
    assert params["in_path"] == str(in_raster.resolve()) and params["out_path"] == str(out_raster.resolve())
    assert params["source_control_points"] == [[0, 0], [10, 0], [0, 10]]


def test_repair_data_sources_resuelve_proyecto_y_ruta_nueva(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"still_broken": [], "repaired": True})
    project = allowed_root / "p.aprx"
    new_path = allowed_root / "datos"
    outcome = asyncio.run(
        server.repair_data_sources(project_path=str(project), old_path="D:/movido", new_path=str(new_path))
    )
    assert outcome["status"] == "ok"
    action, params, _ = calls[0]
    assert action == "curated:repair_data_sources"
    assert params["project_path"] == str(project.resolve())
    assert params["new_path"] == str(new_path.resolve())
    assert params["old_path"] == "D:/movido"


def test_repair_data_sources_respeta_pathguard_en_new_path(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"still_broken": []})
    fuera = tmp_path_factory.mktemp("fuera") / "datos"
    outcome = asyncio.run(
        server.repair_data_sources(project_path=str(allowed_root / "p.aprx"), old_path="D:/x", new_path=str(fuera))
    )
    assert outcome["status"] == "error" and outcome["error_type"] == "PathAccessError"
    assert calls == []


# ---------------------------------------------------------------- cargar capas en ArcGIS Pro


def test_load_layers_in_arcgis_crea_proyecto_y_lo_abre(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [{"data": "x", "layer": "x"}], "errors": []})
    opened: list = []
    monkeypatch.setattr(server.os, "startfile", lambda p: opened.append(p), raising=False)
    shp = allowed_root / "zona.shp"
    out = asyncio.run(server.load_layers_in_arcgis([str(shp)]))
    assert out["status"] == "ok" and out["opened_in_pro"]["opened"] is True
    action, params, _ = calls[0]
    assert action == "curated:add_layers_to_project"
    assert params["project_path"].endswith("AtlasGeoAI.aprx") and params["data_paths"] == [str(shp.resolve())]
    assert opened == [params["project_path"]]


def test_load_layers_in_arcgis_no_abre_si_no_anadio_nada_y_respeta_pathguard(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [], "errors": [{"data": "x", "error": "no existe"}]})
    opened: list = []
    monkeypatch.setattr(server.os, "startfile", lambda p: opened.append(p), raising=False)
    out = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    assert out["status"] == "ok" and "opened_in_pro" not in out and opened == []
    fuera = tmp_path_factory.mktemp("fuera") / "b.shp"
    bad = asyncio.run(server.load_layers_in_arcgis([str(fuera)]))
    assert bad["error_type"] == "PathAccessError" and len(calls) == 1


def _fake_bridge(monkeypatch, tmp_path, *, alive=True, result=None):
    """Puente en vivo simulado en un perfil temporal: latido fresco y, opcionalmente, una respuesta lista."""
    import json
    import time

    from atlasgeo_ai.paths import ENV_ATLASGEO_HOME, bridge_dir

    monkeypatch.setenv(ENV_ATLASGEO_HOME, str(tmp_path / "perfil"))
    folder = bridge_dir("arcgis")
    (folder / "results").mkdir(parents=True)
    (folder / "heartbeats").mkdir()
    if alive:
        (folder / "heartbeats" / "111.json").write_text(
            json.dumps({"time": time.time(), "pid": 111, "started": 100, "project": "C:/p.aprx"}), encoding="utf-8")
    if result is not None:
        orig = server.live_bridge.submit

        def submit(*a, **k):
            rid = orig(*a, **k)
            (folder / "results" / f"{rid}.json").write_text(json.dumps({**result, "id": rid}), encoding="utf-8")
            return rid

        monkeypatch.setattr(server.live_bridge, "submit", submit)
    return folder


def test_con_puente_activo_las_capas_van_a_la_sesion_abierta_sin_proyecto(monkeypatch, allowed_root, tmp_path):

    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={})
    folder = _fake_bridge(monkeypatch, tmp_path, result={"map": "Map", "added": [{"data": "x", "layer": "Zona"}], "errors": []})
    shp = allowed_root / "zona.shp"
    out = asyncio.run(server.load_layers_in_arcgis([str(shp)], layer_names=["Zona"]))
    assert out["status"] == "ok" and out["mode"] == "live" and out["result"]["added"][0]["layer"] == "Zona"
    assert calls == []                                            # no se lanzo arcpy ni se creo ningun .aprx
    assert len(list((folder / "queue").glob("*.json"))) == 1       # la peticion quedo en la cola para el add-in


def test_la_peticion_al_puente_lleva_rutas_validadas_y_nombres(monkeypatch, allowed_root, tmp_path):

    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit", lambda *a, **k: sent.append((a, k)) or "id1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"added": [{"data": "d", "layer": "L"}], "errors": []})
    asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")], map_name="ZEE", layer_names=["A"]))
    assert sent[0][0] == ([str((allowed_root / "a.shp").resolve())], "ZEE", ["A"])


def test_puente_sin_respuesta_da_timeout_claro(monkeypatch, allowed_root, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: None)
    out = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    assert out["error_type"] == "BridgeTimeout"


def test_mode_live_sin_puente_explica_como_instalarlo_y_auto_cae_al_proyecto(monkeypatch, allowed_root, tmp_path):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [{"data": "x", "layer": "x"}], "errors": []})
    monkeypatch.setattr(server.os, "startfile", lambda p: None, raising=False)
    _fake_bridge(monkeypatch, tmp_path, alive=False)
    live = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")], mode="live"))
    assert live["error_type"] == "BridgeNotActive" and "install-addin" in live["message"]
    auto = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    assert auto["mode"] == "project" and calls[0][0] == "curated:add_layers_to_project" and "install-addin" in auto["tip"]
    assert asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")], mode="raro"))["error_type"] == "ValueError"


def test_un_latido_viejo_no_cuenta_como_puente_vivo(monkeypatch, tmp_path):
    import json
    import time

    folder = _fake_bridge(monkeypatch, tmp_path, alive=False)
    beat = folder / "heartbeats" / "7.json"
    beat.write_text(json.dumps({"time": time.time() - 60, "pid": 7}), encoding="utf-8")
    assert asyncio.run(server.arcgis_bridge_status())["bridge_alive"] is False
    beat.write_text(json.dumps({"time": time.time(), "pid": 7, "project": "P"}), encoding="utf-8")
    assert asyncio.run(server.arcgis_bridge_status())["bridge_alive"] is True


def test_varias_sesiones_de_pro_van_a_la_mas_antigua_con_proyecto_y_se_puede_elegir(monkeypatch, allowed_root, tmp_path):
    import json
    import time

    folder = _fake_bridge(monkeypatch, tmp_path)          # sesion 111 (started=100, con proyecto)
    now = time.time()
    (folder / "heartbeats" / "222.json").write_text(json.dumps({"time": now, "pid": 222, "started": 900, "project": "otro.aprx"}), encoding="utf-8")
    (folder / "heartbeats" / "333.json").write_text(json.dumps({"time": now, "pid": 333, "started": 50, "project": None}), encoding="utf-8")
    status = asyncio.run(server.arcgis_bridge_status())
    assert status["target_pid"] == 111 and [x["pid"] for x in status["sessions"]] == [111, 222, 333]
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit", lambda *a, **k: sent.append(k) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"added": [{"data": "d", "layer": "L"}], "errors": []})
    asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")], session_pid=222))
    assert [k["pid"] for k in sent] == [111, 222]
    gone = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")], mode="live", session_pid=999))
    assert gone["error_type"] == "BridgeNotActive"


def test_contenedores_gpkg_gdb_se_resuelven_con_arcpy_antes_de_enviar_al_puente(monkeypatch, allowed_root, tmp_path):
    calls: list = []
    gpkg = allowed_root / "datos.gpkg"
    base = str(gpkg.resolve())
    resolved = {"resolved": [{"input": base + BS + "capa", "path": base + BS + "main.capa"}],
                "errors": [{"data": "x", "error": "No hay una capa 'y'"}]}
    _install_fake_run_job(monkeypatch, calls, result=resolved)
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit", lambda paths, *a, **k: sent.append((paths, a)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"added": [{"data": "d", "layer": "Capa"}], "errors": []})
    out = asyncio.run(server.load_layers_in_arcgis([str(gpkg) + BS + "capa", str(gpkg) + BS + "y"], layer_names=["Capa"]))
    assert calls[0][0] == "curated:resolve_datasets"       # no se exige que el gpkg\capa exista como archivo
    assert sent[0][0] == [base + BS + "main.capa"] and sent[0][1][1] == ["Capa"]
    assert out["status"] == "ok" and out["result"]["errors"][0]["error"].startswith("No hay una capa")


def test_rutas_planas_no_pasan_por_arcpy_para_resolver(monkeypatch, allowed_root, tmp_path):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={})
    _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"added": [{"data": "d", "layer": "L"}], "errors": []})
    asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "zona.shp")]))
    assert calls == []


# ---------------------------------------------------------------- simbologia, etiquetas, guardar, layout, cerrar


def test_zoom_to_layer_envia_accion_al_puente(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "layer": "Zona", "errors": []})
    out = asyncio.run(server.zoom_to_layer_arcgis(layer="Zona"))
    assert out == {"status": "ok", "result": {"ok": True, "layer": "Zona", "errors": []}}
    assert sent == [("zoom_to_layer", {"layer": "Zona", "map": None}, 111)]


def test_set_layer_symbology_envia_accion_al_puente_y_reporta_ok(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []

    def submit_action(action, payload, pid=None, **k):
        sent.append((action, payload, pid))
        return "r1"

    monkeypatch.setattr(server.live_bridge, "submit_action", submit_action)
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "layer": "Zona", "errors": []})
    out = asyncio.run(server.set_layer_symbology(layer="Zona", fill_color=[255, 0, 0]))
    assert out == {"status": "ok", "result": {"ok": True, "layer": "Zona", "errors": []}}
    assert sent == [("set_symbology", {"layer": "Zona", "map": None, "mode": "single", "field": None, "field_colors": None,
                                        "fill_color": [255, 0, 0], "outline_color": None, "outline_width": None,
                                        "color_ramp": None, "colors": None, "invert": False}, 111)]


def test_set_layer_labels_reporta_error_si_el_add_in_devuelve_uno(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result",
                         lambda rid, t: {"ok": False, "errors": [{"data": "", "error": "No se encontro la capa 'X'."}]})
    out = asyncio.run(server.set_layer_labels(layer="X", label_field="nombre"))
    assert out["status"] == "error" and out["error_type"] == "LiveBridgeError"
    assert "No se encontro la capa" in out["message"]


def test_acciones_en_vivo_sin_puente_devuelven_bridge_not_active(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path, alive=False)
    out = asyncio.run(server.save_arcgis_project())
    assert out["error_type"] == "BridgeNotActive" and "install-addin" in out["message"]


def test_save_arcgis_project_y_create_arcgis_layout_envian_su_accion(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})

    asyncio.run(server.save_arcgis_project())
    asyncio.run(server.create_arcgis_layout(layout_name="Mapa A3", page_width=42.0, page_height=29.7))

    assert sent[0][0] == "save_project" and sent[0][2] == 111
    # sin project_path el servidor propone el .aprx por defecto (o None si no hay workspace claro): nunca el dialogo de Pro
    assert set(sent[0][1]) == {"project_path"}
    assert sent[1] == ("create_layout", {"layout_name": "Mapa A3", "map": None, "page_width": 42.0,
                                          "page_height": 29.7, "page_units": "Centimeters"}, 111)


def test_add_map_surround_envia_accion_al_puente(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "layout": "Mapa A3", "errors": []})
    out = asyncio.run(server.add_map_surround(layout_name="Mapa A3", surround_type="legend"))
    assert out == {"status": "ok", "result": {"ok": True, "layout": "Mapa A3", "errors": []}}
    assert sent == [("add_map_surround", {"layout_name": "Mapa A3", "surround_type": "legend", "layer": None,
                                           "map": None, "map_frame": None, "x": None, "y": None,
                                           "width": None, "height": None}, 111)]


def test_add_layout_text_envia_accion_al_puente(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
    out = asyncio.run(server.add_layout_text(layout_name="Mapa A3", text="Zona de estudio"))
    assert out["status"] == "ok"
    assert sent == [("add_layout_text", {"layout_name": "Mapa A3", "text": "Zona de estudio", "x": None, "y": None,
                                          "font_size": 18.0, "text_color": None, "halo": True,
                                          "halo_color": None, "halo_size": 1.5}, 111)]


def test_add_map_grid_envia_accion_al_puente(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
    out = asyncio.run(server.add_map_grid(layout_name="Mapa A3", grid_spacing=1000.0, grid_type="graticule"))
    assert out["status"] == "ok"
    assert sent == [("add_map_grid", {"layout_name": "Mapa A3", "grid_type": "graticule", "grid_spacing": 1000.0,
                                       "grid_name": None, "map_frame": None}, 111)]


def test_close_arcgis_pro_exige_confirm_antes_de_enviar_nada(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})

    out = asyncio.run(server.close_arcgis_pro())
    assert out["status"] == "confirmation_required" and sent == []

    out = asyncio.run(server.close_arcgis_pro(confirm=True, save=True))
    assert out["status"] == "ok" and sent == [("close_pro", {"save": True}, 111)]


def test_puente_con_timeout_en_accion_en_vivo_da_bridgetimeout(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: None)
    out = asyncio.run(server.save_arcgis_project())
    assert out["error_type"] == "BridgeTimeout"


# ---------------------------------------------------------------- Tanda B: seguridad de run_arcpy_tool y puente


def test_run_arcpy_tool_rechaza_toolbox_fuera_de_la_lista(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="x")
    for bad in ("os", "sys", "subprocess", "__class__"):
        out = asyncio.run(server.run_arcpy_tool(toolbox=bad, tool_name="system", params={}))
        assert out["status"] == "error" and out["error_type"] == "ToolboxNotAllowed"
    assert calls == []
    monkeypatch.setenv("ARCGIS_MCP_EXTRA_TOOLBOXES", "custom")
    out = asyncio.run(server.run_arcpy_tool(toolbox="custom", tool_name="Algo", params={}))
    assert out["status"] == "ok" and len(calls) == 1


def test_run_arcpy_tool_valida_rutas_no_declaradas_en_path_params(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outside = tmp_path_factory.mktemp("fuera")
    for evil in (str(outside / "x.shp"), "C:/Windows/System32/config", str(outside / "a.gdb" / "fc"),
                 f"{allowed_root / 'ok.shp'};{outside / 'otro.shp'}"):
        out = asyncio.run(server.run_arcpy_tool(
            toolbox="management", tool_name="Copy", params={"in_data": str(allowed_root / "in.shp"), "out_data": evil}))
        assert out["error_type"] == "PathAccessError", evil
    assert calls == []
    inside = asyncio.run(server.run_arcpy_tool(
        toolbox="management", tool_name="Copy",
        params={"in_data": str(allowed_root / "in.shp"), "out_data": "memory\\tmp", "where_clause": "A/B > 3"}))
    assert inside["status"] == "ok"        # in_memory y expresiones no se confunden con rutas


def test_run_arcpy_tool_valida_rutas_anidadas_en_listas(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    outside = tmp_path_factory.mktemp("fuera2") / "a.shp"
    out = asyncio.run(server.run_arcpy_tool(
        toolbox="management", tool_name="Merge", params={"inputs": [str(allowed_root / "a.shp"), str(outside)]}))
    assert out["error_type"] == "PathAccessError" and calls == []


@pytest.mark.parametrize("name", ["Rename", "TruncateTable", "DeleteFeatures", "Append", "DeleteRows"])
def test_looks_destructive_amplia(name):
    assert server._looks_destructive(name) is True


def test_looks_destructive_merge_solo_si_la_salida_existe(tmp_path):
    existente = tmp_path / "salida.shp"
    existente.write_text("x", encoding="utf-8")
    assert server._looks_destructive("Merge", {"output": str(existente)}) is True
    assert server._looks_destructive("Merge", {"output": str(tmp_path / "nuevo.shp")}) is False
    assert server._looks_destructive("Buffer", {"output": str(existente)}) is False


def test_run_arcpy_tool_pasa_extensions_al_worker(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    asyncio.run(server.run_arcpy_tool(toolbox="sa", tool_name="Slope", params={}, extensions=["Spatial"]))
    assert calls[0][1]["extensions"] == ["Spatial"]


def test_timeout_en_vivo_respeta_el_pedido_con_tope_por_entorno(monkeypatch):
    monkeypatch.delenv("ATLASGEO_ARCGIS_LIVE_MAX_WAIT", raising=False)
    assert server._live_wait(45) == 45 and server._live_wait(900) == 300
    monkeypatch.setenv("ATLASGEO_ARCGIS_LIVE_MAX_WAIT", "120")
    assert server._live_wait(900) == 120 and server._live_wait(30) == 30


def test_timeout_del_puente_cancela_la_peticion_en_cola(monkeypatch, tmp_path):

    folder = _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: None)
    out = asyncio.run(server.save_arcgis_project(timeout=1))
    assert out["error_type"] == "BridgeTimeout" and out["cancelled"] is True
    assert list((folder / "queue").glob("*.json")) == []          # no queda nada para ejecutarse horas despues
    assert "cancel" in out["message"]


def test_peticion_en_vivo_lleva_caducidad_y_timeout_del_addin(monkeypatch, tmp_path):
    import json
    import time

    folder = _fake_bridge(monkeypatch, tmp_path)
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
    before = time.time()
    asyncio.run(server.save_arcgis_project(timeout=40))
    body = json.loads(next((folder / "queue").glob("*.json")).read_text(encoding="utf-8"))
    assert body["action"] == "save_project"
    assert before + 40 <= body["expires_at"] <= time.time() + 40 + server.live_bridge.EXPIRY_MARGIN_S + 1
    assert body["timeout_s"] == 40 + server.live_bridge.ADDIN_WATCHDOG_MARGIN_S    # watchdog del add-in > espera de Python


def test_purge_results_borra_respuestas_antiguas(monkeypatch, tmp_path):
    import os
    import time

    folder = _fake_bridge(monkeypatch, tmp_path)
    old, new = folder / "results" / "viejo.json", folder / "results" / "nuevo.json"
    old.write_text("{}", encoding="utf-8")
    new.write_text("{}", encoding="utf-8")
    os.utime(old, (time.time() - 7200, time.time() - 7200))
    assert server.live_bridge.purge_results(3600) == 1
    assert not old.exists() and new.exists()


def test_purge_results_limpia_code_de_mas_de_un_dia(monkeypatch, tmp_path):
    """run_arcpy_code deja code/<stem>.result.json si Pro respondio despues del timeout: se borra al dia."""
    import os
    import time

    folder = _fake_bridge(monkeypatch, tmp_path)
    code = folder / "code"
    code.mkdir(exist_ok=True)
    viejo, de_hoy = code / "abc.result.json", code / "def.py"
    viejo.write_text("{}", encoding="utf-8")
    de_hoy.write_text("x = 1", encoding="utf-8")
    os.utime(viejo, (time.time() - 30 * 3600,) * 2)
    os.utime(de_hoy, (time.time() - 2 * 3600,) * 2)     # mas viejo que results/ (1 h) pero de hoy: se conserva
    assert server.live_bridge.purge_results(3600) == 1
    assert not viejo.exists() and de_hoy.exists()


def test_close_arcgis_pro_con_discard_changes(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
    asyncio.run(server.close_arcgis_pro(confirm=True, discard_changes=True))
    asyncio.run(server.close_arcgis_pro(confirm=True, save=True, discard_changes=True))   # save gana: nada que descartar
    assert sent == [("close_pro", {"save": False, "discard_changes": True}, 111), ("close_pro", {"save": True}, 111)]


def test_no_abre_otra_instancia_de_pro_si_ya_hay_una_sin_puente(monkeypatch, allowed_root, tmp_path):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"added": [{"data": "x", "layer": "x"}], "errors": []})
    opened: list = []
    monkeypatch.setattr(server.os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(server, "_pro_running", lambda: True)
    _fake_bridge(monkeypatch, tmp_path, alive=False)
    out = asyncio.run(server.load_layers_in_arcgis([str(allowed_root / "a.shp")]))
    assert opened == []
    assert out["opened_in_pro"]["opened"] is False and out["opened_in_pro"]["path"].endswith("AtlasGeoAI.aprx")


def test_proyecto_por_defecto_exige_project_path_con_varias_raices_sin_workspace_activo(monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv("ARCGIS_MCP_ALLOWED_ROOTS", os.pathsep.join([str(a), str(b)]))
    monkeypatch.delenv("ATLASGEO_ARCGIS_DEFAULT_PROJECT", raising=False)
    monkeypatch.setattr(server, "_active_workspace_root", lambda roots, preferred=None: None)
    with pytest.raises(server.PathAccessError):
        server._default_project_path()
    monkeypatch.setattr(server, "_active_workspace_root", lambda roots, preferred=None: str(b))
    assert server._default_project_path() == os.path.join(str(b), "AtlasGeo AI", "AtlasGeoAI.aprx")
    monkeypatch.setenv("ATLASGEO_ARCGIS_DEFAULT_PROJECT", "X:/p.aprx")
    assert server._default_project_path() == "X:/p.aprx"


def test_repair_data_sources_rechaza_proyecto_abierto_en_pro(monkeypatch, allowed_root, tmp_path):
    import json
    import time

    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"still_broken": []})
    project = allowed_root / "p.aprx"
    folder = _fake_bridge(monkeypatch, tmp_path, alive=False)
    (folder / "heartbeats" / "5.json").write_text(
        json.dumps({"time": time.time(), "pid": 5, "project": str(project)}), encoding="utf-8")
    out = asyncio.run(server.repair_data_sources(str(project), "D:/x", str(allowed_root / "n")))
    assert out["error_type"] == "ProjectOpenInPro" and calls == []


def test_list_arcpy_toolboxes_pasa_prefix_y_limit(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result={"members": []})
    asyncio.run(server.list_arcpy_toolboxes(toolbox="management", prefix="Buf", limit=5))
    assert calls[0][1] == {"toolbox": "management", "prefix": "Buf", "limit": 5}


def test_bridge_status_avisa_addin_desactualizado(monkeypatch, tmp_path):
    import json
    import time

    folder = _fake_bridge(monkeypatch, tmp_path, alive=False)
    (folder / "heartbeats" / "9.json").write_text(
        json.dumps({"time": time.time(), "pid": 9, "project": None, "version": "1.4.0"}), encoding="utf-8")
    out = asyncio.run(server.arcgis_bridge_status())
    assert out["sessions"][0]["outdated"] is True and "warning" in out and out["bridge_dir"].endswith("arcgis")


def test_run_arcpy_tool_out_name_con_extension_es_un_nombre_no_una_ruta(monkeypatch, allowed_root, tmp_path_factory):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    out = asyncio.run(server.run_arcpy_tool(
        toolbox="management", tool_name="CreateFileGDB",
        params={"out_folder_path": str(allowed_root), "out_name": "t.gdb"}, path_params=["out_folder_path"]))
    assert out["status"] == "ok"
    # ... pero un out_name con separadores o '..' sigue pasando por PathGuard
    outside = tmp_path_factory.mktemp("fuera3")
    for evil in (str(outside / "x.gdb"), "../x.gdb", "sub/x.gdb"):
        bad = asyncio.run(server.run_arcpy_tool(
            toolbox="management", tool_name="CreateFileGDB",
            params={"out_folder_path": str(allowed_root), "out_name": evil}, path_params=["out_folder_path"]))
        assert bad["error_type"] == "PathAccessError", evil
    # y un parametro que NO es de nombre con ".gdb" suelto sigue validandose
    other = asyncio.run(server.run_arcpy_tool(
        toolbox="management", tool_name="Copy", params={"in_data": "t.gdb", "out_data": str(allowed_root / "o.shp")}))
    assert other["error_type"] == "PathAccessError"


def test_copy_dataset_acepta_workspace_memory(monkeypatch, allowed_root):
    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="ok")
    out = asyncio.run(server.copy_dataset(in_path=str(allowed_root / "a.shp"), out_path="memory/copia"))
    assert out["status"] == "ok"
    assert calls[-1][1]["out_path"] == "memory/copia"


def test_set_layer_labels_envia_la_mascara_de_texto(monkeypatch, tmp_path):
    _fake_bridge(monkeypatch, tmp_path)
    sent: list = []
    monkeypatch.setattr(server.live_bridge, "submit_action", lambda a, p, pid=None, **k: sent.append((a, p, pid)) or "r1")
    monkeypatch.setattr(server.live_bridge, "wait_result", lambda rid, t: {"ok": True, "errors": []})
    asyncio.run(server.set_layer_labels(layer="X", label_field="n", halo_color=[255, 255, 200], halo_size=2.0))
    asyncio.run(server.set_layer_labels(layer="X", label_field="n", halo=False))
    assert sent[0][1]["halo"] is True and sent[0][1]["halo_color"] == [255, 255, 200] and sent[0][1]["halo_size"] == 2.0
    assert sent[1][1]["halo"] is False


def test_workspace_en_foco_decide_la_carpeta_del_proyecto_por_defecto(monkeypatch, tmp_path):
    """El foco de la sesion gana al primer workspace activo (antes el .aprx caia en el workspace equivocado)."""
    import types

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    cfg = types.SimpleNamespace(
        list_workspaces=lambda: {"A": {"path": str(a)}, "B": {"path": str(b)}},
        get_active_workspaces=lambda: ["A", "B"],
    )
    import atlasgeo_ai.tools.config_store as store

    monkeypatch.setattr(store, "AtlasConfig", lambda: cfg)
    roots = (a, b)
    assert server._active_workspace_root(roots) == str(a)
    assert server._active_workspace_root(roots, "B") == str(b)
    assert server._active_workspace_root(roots, "NoExiste") == str(a)


def test_3d_analyst_se_llama_ddd_y_3d_es_su_alias(monkeypatch, allowed_root):
    from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp import worker

    calls: list = []
    _install_fake_run_job(monkeypatch, calls, result="x")
    for name in ("3d", "ddd"):
        out = asyncio.run(server.run_arcpy_tool(toolbox=name, tool_name="Reclassify", params={}))
        assert out["status"] == "ok", out
    assert [c[1]["toolbox"] for c in calls] == ["ddd", "ddd"]        # el modulo real de arcpy
    assert worker.validate_identifier("ddd", "toolbox") == "ddd"
    assert worker._extensions_for("ddd", None) == ["3D"]             # reserva la licencia de 3D Analyst


def test_las_carpetas_de_salida_se_crean_salvo_dentro_de_una_gdb(tmp_path):
    from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp import worker

    nueva = tmp_path / "outputs" / "arcgis"
    worker._ensure_output_folders({"out_raster": str(nueva / "clases_0.tif"), "in_raster": str(tmp_path / "x" / "a.tif"),
                                   "out_polygon_features": str(tmp_path / "b.gdb" / "clases_0")})
    assert nueva.is_dir() and not (tmp_path / "x").exists() and not (tmp_path / "b.gdb").exists()
