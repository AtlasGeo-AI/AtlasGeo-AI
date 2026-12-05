# ==============================================================================
# SCRIPT_ID: qgis_tools_layers_tests
# DESCRIPTION: Herramientas de capas: codigo fijo valido, exportes a GeoPackage, PostGIS sin credenciales y remove_temporary_layers.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest  # noqa: F401
from qgis_testkit import QGIS_DIR, Q, run

def test_herramientas_curadas_estan_registradas_y_envian_codigo_fijo(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append((cmd, params))
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    for name in ("zoom_to_layer", "set_raster_style", "get_raster_info", "load_layers", "export_map_image"):
        assert hasattr(Q.server, name)
    assert run(Q.server.set_raster_style("abc", mode="rgb", bands=[4, 3, 2])) == {"status": "ok"}
    cmd, params = sent[-1]
    assert cmd == "run_qgis_code" and "QgsMultiBandColorRenderer" in params["code"] and "'abc'" in params["code"]
    assert "error" in run(Q.server.set_raster_style("abc", mode="otro"))


def test_herramientas_nuevas_generan_codigo_valido_y_validan_entradas(monkeypatch, ws):
    import ast

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(params["code"])
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    run(Q.server.set_vector_labels("id1", field="nombre", expression=False, enabled=True))
    run(Q.server.set_vector_labels("id1", enabled=False))
    run(Q.server.export_qgis_layout(str(ws / "out" / "a.pdf"), title="Mapa", layer_ids=["id1"], scale=25000))
    run(Q.server.export_qgis_layout(str(ws / "out" / "a.png")))
    run(Q.server.set_raster_style("id2", mode="pseudocolor", bands=[1]))      # sin min/max: no debe emitir `null`
    assert len(sent) == 5
    for code in sent:
        ast.parse(code)
        assert " null" not in code and " true" not in code and " false" not in code
    assert "error" in run(Q.server.export_qgis_layout(str(ws / "a.pdf"), orientation="diagonal"))


def test_simbologia_y_layouts_generan_codigo_valido_y_validan_entradas(monkeypatch, ws):
    import ast

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(params["code"])
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    S = Q.server
    run(S.set_vector_symbology("id1", mode="categorized", field="uso", value_colors={"Agua": "#1565c0"}))
    run(S.set_vector_symbology("id1", mode="graduated", field="area", method="jenks", classes=7))
    run(S.create_qgis_layout("Lamina 1", layer_ids=["id1"], title="Mapa", scale=25000))
    run(S.add_qgis_layout_item("Lamina 1", "north_arrow"))
    run(S.add_qgis_layout_item("Lamina 1", "text", text="Fuente: IGN", x=10, y=190))
    run(S.add_qgis_map_grid("Lamina 1", 1000, grid_type="measured"))
    run(S.export_qgis_layout(str(ws / "out" / "lamina.pdf"), layout_name="Lamina 1"))
    assert len(sent) == 7
    for code in sent:
        ast.parse(code)
        assert " null" not in code and " true" not in code and " false" not in code
    layout_codes = sent[2:]
    assert all("def find_layout" in code for code in layout_codes)          # el preludio comun va delante
    assert all("page_factor(" in code for code in layout_codes)             # medidas escaladas a la hoja
    assert "'font_size': None" in sent[3] and "'font_size': None" in sent[5]  # sin letra: la decide la hoja
    assert "QgsLayoutItemMapGrid(" in sent[5] and "'frame_style': 'exterior_ticks'" in sent[5] and "'layout_name': 'Lamina 1'" in sent[6]

    for bad in (S.set_vector_symbology("id1", mode="heatmap"), S.set_vector_symbology("id1", method="otro"),
                S.set_vector_symbology("id1", classes=50), S.set_vector_symbology("id1", opacity=2),
                S.create_qgis_layout("  "), S.create_qgis_layout("L", orientation="diagonal"),
                S.add_qgis_layout_item("L", "brujula"), S.add_qgis_layout_item("L", "table", max_rows=0),
                S.add_qgis_map_grid("L", 0), S.add_qgis_map_grid("L", 100, grid_type="polar"),
                S.add_qgis_map_grid("L", 100, style="puntos"), S.add_qgis_map_grid("L", 100, frame_style="cebra")):
        assert "error" in run(bad)
    assert len(sent) == 7                                                  # lo invalido no llega a QGIS


def test_export_layers_to_gpkg_genera_codigo_valido_y_valida_entradas(monkeypatch, ws):
    import ast

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(params["code"])
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    final = ws / "out" / "final.gpkg"
    run(Q.server.export_layers_to_gpkg(str(final), [{"layer_id": "a1", "name": "NDWI"}, {"path": "x.shp", "name": "NBR"}], overwrite=True))
    assert len(sent) == 1
    ast.parse(sent[0])
    assert repr(str(final.resolve())) in sent[0] and "CreateOrOverwriteLayer" in sent[0]
    assert "error" in run(Q.server.export_layers_to_gpkg(str(final), []))


def test_remove_temporary_layers_exige_confirmacion_y_el_plugin_la_registra(monkeypatch):

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {"status": "success", "removed": 2}

    class NoElicit:
        async def elicit(self, **kw):
            raise RuntimeError("sin elicitation")

    monkeypatch.setattr(Q.connection, "send", fake_send)
    assert run(Q.server.remove_temporary_layers(NoElicit()))["status"] == "cancelled" and sent == []
    assert run(Q.server.remove_temporary_layers(NoElicit(), confirm=True))["removed"] == 2
    commands = (QGIS_DIR / "plugin_mcp_qgis" / "commands" / "__init__.py").read_text(encoding="utf-8")
    project = (QGIS_DIR / "plugin_mcp_qgis" / "commands" / "project.py").read_text(encoding="utf-8")
    assert '"remove_temporary_layers"' in commands and '"is_temporary"' in project


def test_load_postgis_layer_envia_la_conexion_guardada_en_qgis_y_nunca_credenciales(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append((cmd, params))
        return {"status": "success", "layer_id": "lyr_pg", "name": params["name"]}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    res = run(Q.server.load_postgis_layer("prueba12", "atlas_t2", "parcelas", sql="uso = 'bosque'"))
    assert res["layer_id"] == "lyr_pg"
    cmd, params = sent[0]
    assert cmd == "load_postgis_layer" and params["connection"] == "prueba12" and params["name"] == "atlas_t2.parcelas"
    assert params["sql"] == "uso = 'bosque'" and not any("pass" in k for k in params)


def test_load_postgis_layer_rechaza_nombres_y_filtros_peligrosos_sin_llamar_a_qgis(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {}

    monkeypatch.setattr(Q.connection, "send", fake_send)
    for kwargs in ({"table": 'p"; DROP TABLE x; --'}, {"schema": "a;b"}, {"connection": "x' OR '1"}, {"sql": "1=1; DROP TABLE t"}, {"sql": "x" * 501}):
        args = {"connection": "c", "schema": "s", "table": "t", **kwargs}
        assert run(Q.server.load_postgis_layer(**args))["status"] == "error"
    assert sent == []


def test_el_plugin_de_qgis_registra_el_comando_load_postgis_layer():

    commands = (QGIS_DIR / "plugin_mcp_qgis" / "commands" / "__init__.py").read_text(encoding="utf-8")
    src = (QGIS_DIR / "plugin_mcp_qgis" / "commands" / "layers.py").read_text(encoding="utf-8")
    assert '"load_postgis_layer"' in commands and "def load_postgis_layer(" in src
    body = src.split("def load_postgis_layer(")[1].split("def get_layer_features")[0]
    # Invariante: la contrasena nunca sale de QGIS. Solo se PREGUNTA si hay una guardada (bool) para no abrir el dialogo
    # modal de credenciales; no se lee su valor para devolverlo, ni se pide la URI con secretos, ni se compone "password=".
    assert "createConnection(connection)" in body
    assert "uri(True)" not in body and "password=" not in body.lower() and "return" not in body.split("uri.password()")[1].split("\n")[0]
