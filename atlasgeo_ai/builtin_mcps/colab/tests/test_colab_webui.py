# ==============================================================================
# SCRIPT_ID: colab_webui_tests
# DESCRIPTION: Tests offline de la pestaña Colab: rutas de la WebUI (estado, ejecutar en segundo plano, historial,
#   figuras servidas aisladas, rutas fuera de la carpeta rechazadas, bajar solo a un workspace) y registro de la vista
#   y de la tarjeta de Configuracion.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de las rutas con dobles de Google y del kernel"}
# DEPENDENCIES: [pytest, fastapi]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import time

import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import session, settings
from atlasgeo_ai.views.webui.routes import colab as r


@pytest.fixture
def shared(colab, monkeypatch, tmp_path):
    monkeypatch.setattr(session, "_shared", colab)
    monkeypatch.setattr(r, "workspace_roots", lambda **k: {"ws": tmp_path / "ws"})
    return colab


def _body(resp):
    return resp.status_code, json.loads(resp.body)


def _wait(exec_id: str, timeout: float = 5.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        rec = session.read_execution(exec_id)
        if rec and rec.get("status") != "running":
            return rec
        time.sleep(0.05)
    raise AssertionError("la ejecucion no termino")


def test_estado_incluye_sesion_ajustes_y_workspaces(shared):
    code, body = _body(asyncio.run(r.api_colab_status()))
    assert code == 200 and body["session"]["connected"] is False
    assert body["settings"]["idle_minutes"] == settings.DEFAULT_IDLE_MINUTES and body["workspaces"] == ["ws"]


def test_ejecutar_responde_al_instante_y_deja_el_registro(shared):
    code, body = _body(asyncio.run(r.api_colab_run({"code": "print(1)"})))
    assert code == 200
    rec = _wait(body["id"])
    assert rec["source"] == "user" and rec["status"] == "ok"
    _, listing = _body(asyncio.run(r.api_colab_executions()))
    assert [e["id"] for e in listing["executions"]] == [body["id"]]


def test_ejecutar_sin_codigo_es_error(shared):
    assert asyncio.run(r.api_colab_run({"code": "  "})).status_code == 400


def test_fallo_antes_de_ejecutar_queda_registrado(shared, monkeypatch):
    def sin_sesion(*a, **k):
        raise session.ColabError("Inicia sesion en Colab")

    monkeypatch.setattr(shared, "run", sin_sesion)
    _, body = _body(asyncio.run(r.api_colab_run({"code": "x=1"})))
    rec = _wait(body["id"])
    assert rec["status"] == "failed" and "Inicia sesion" in rec["message"]


def test_html_de_una_salida_se_sirve_aislado(shared):
    folder = settings.executions_dir() / "e1"
    folder.mkdir(parents=True)
    (folder / "out_0.html").write_text("<script>alert(1)</script>", encoding="utf-8")
    (folder / session.RECORD_FILE).write_text("{}", encoding="utf-8")
    resp = asyncio.run(r.api_colab_execution_file("e1", "out_0.html"))
    assert "sandbox allow-scripts" in resp.headers["content-security-policy"]
    assert "allow-same-origin" not in resp.headers["content-security-policy"]
    assert asyncio.run(r.api_colab_execution_file("e1", "record.json")).status_code == 404
    assert asyncio.run(r.api_colab_execution_file("..", "out_0.html")).status_code == 404


def test_mapa_de_una_salida_no_usa_teselas_de_osm(shared):
    folder = settings.executions_dir() / "e2"
    folder.mkdir(parents=True)
    original = '<script>L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png")</script>'
    (folder / "out_0.html").write_text(original, encoding="utf-8")
    body = asyncio.run(r.api_colab_execution_file("e2", "out_0.html")).body.decode()
    assert "openstreetmap" not in body and r.STREET_TILES in body
    assert (folder / "out_0.html").read_text(encoding="utf-8") == original     # el archivo queda como vino


def test_bajar_exige_un_workspace_registrado(shared):
    code, body = _body(asyncio.run(r.api_colab_download({"remote": "a.tif", "workspace": "otro"})))
    assert code == 400 and "workspace" in body["error"]


def test_ajustes_validados(shared):
    assert asyncio.run(r.api_colab_config({"idle_minutes": 2})).status_code == 400
    code, body = _body(asyncio.run(r.api_colab_config({"idle_minutes": 60, "ignorado": 1})))
    assert code == 200 and body["idle_minutes"] == 60 and "ignorado" not in body


def test_vista_y_tarjeta_de_configuracion_registradas():
    from atlasgeo_ai.views.webui import registry, views  # noqa: F401  (registra las vistas)

    assert 'id="colab-root"' in registry.render("colab", {})
    assert 'id="colab-config-card"' in registry.render("config", {})


def test_guardar_cuaderno_va_a_drive(shared, monkeypatch):
    monkeypatch.setattr(r.notebook, "save_to_drive", lambda cells, name: {"cells": cells, "name": name})
    _, body = _body(asyncio.run(r.api_colab_run({"code": "print(1)"})))
    _wait(body["id"])
    cells = [{"markdown": "# Informe"}, {"exec": body["id"]}, {"exec": ""}, "basura"]
    code, out = _body(asyncio.run(r.api_colab_notebook_save({"cells": cells, "name": "informe"})))
    assert code == 200 and out == {"cells": [{"markdown": "# Informe"}, {"exec": body["id"]}], "name": "informe"}


def test_cerrar_la_webui_apaga_la_maquina(shared, fake_runtimes):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(r.router)
    shared.run("x = 1")
    assert shared.status()["connected"] and shared._kernel is not None
    with TestClient(app):
        pass                                              # al salir corre el apagado de la app
    assert not shared.status()["connected"] and fake_runtimes.deleted and shared._kernel is None


def test_cerrar_la_webui_sin_red_no_falla(shared, monkeypatch):
    def sin_red(**kwargs):
        raise session.ColabError("sin conexion")

    monkeypatch.setattr(shared, "stop", sin_red)
    r._shutdown()                                         # no levanta: la WebUI termina igual


def test_cerrar_la_webui_con_la_maquina_ya_apagada(shared, fake_runtimes):
    shared.run("x = 1")
    shared.stop()                                         # el usuario la apago antes de cerrar la WebUI
    borradas = list(fake_runtimes.deleted)
    r._shutdown()                                         # no vuelve a pedir el borrado ni falla
    assert fake_runtimes.deleted == borradas and not shared.status()["connected"]


def test_abrir_en_el_sig_baja_al_workspace_y_pide_al_gateway(shared, monkeypatch):
    pedidos = []

    async def daemon(program, path):
        pedidos.append((program, path))
        return {"program": "QGIS", "path": path}

    monkeypatch.setattr(r.geo, "fetch", lambda colab, root, remote, variable: {"path": str(root / "pozos.gpkg")})
    monkeypatch.setattr(r.gis_open, "ask_daemon", daemon)
    code, body = _body(asyncio.run(r.api_colab_layer_open_gis({"variable": "pozos", "workspace": "ws", "program": "qgis"})))
    assert code == 200 and body["program"] == "QGIS" and pedidos[0][0] == "qgis" and pedidos[0][1].endswith("pozos.gpkg")
    code, body = _body(asyncio.run(r.api_colab_layer_open_gis({"variable": "pozos", "workspace": "otro", "program": "qgis"})))
    assert code == 400 and "workspace" in body["error"].lower()


def test_tablas_de_postgis_de_todos_los_esquemas_por_defecto(monkeypatch):
    pedidos = []
    monkeypatch.setattr(r.geo, "db_tables", lambda source, name, schema: pedidos.append(schema) or [])
    asyncio.run(r.api_colab_layer_tables(source="postgis", name="supa"))
    assert pedidos == [""]                                   # "" = todos los esquemas del usuario, no solo public


def test_ejecutar_herramienta_invalida_responde_el_motivo(shared):
    code, body = _body(asyncio.run(r.api_colab_scripts_run({"script_id": "no_existe", "params": {}})))
    assert code == 400 and "no_existe" in body["error"]


def test_tarjeta_y_botones_de_lo_espacial():
    from atlasgeo_ai.views.webui import registry, views  # noqa: F401  (registra las vistas)

    page = registry.render("colab", {})
    assert all(f'id="{i}"' in page for i in ("colab-layer-send", "colab-layers", "colab-report", "colab-tool"))
    assert 'id="colab-geo-checks"' in registry.render("config", {})


def test_panel_con_pestanas_y_barra_plegable_del_cuaderno():
    from atlasgeo_ai.views.webui import registry, views  # noqa: F401  (registra las vistas)

    page = registry.render("colab", {})
    assert 'data-side="files"' in page and 'data-side="drive"' in page and 'data-side-pane="drive"' in page
    meta = page[page.index('id="colab-meta"'):page.index('class="cb-grid"')]
    assert 'id="colab-nb-name"' in meta and 'id="colab-ws"' in meta          # arriba, fuera del panel lateral
