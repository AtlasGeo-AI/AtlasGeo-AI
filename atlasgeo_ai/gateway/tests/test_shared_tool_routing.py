# ==============================================================================
# SCRIPT_ID: shared_tool_routing_tests
# DESCRIPTION: export_layers_to_gpkg existe en QGIS y en ArcGIS Pro; el router la envia al servidor correcto
#   segun los argumentos (layer_id -> qgis; memory\x / .gdb -> arcgispro) en vez de "gana la ultima registrada".
# INPUTS: {}
# OUTPUTS: {"asserts": "servidor elegido"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
from types import SimpleNamespace

from atlasgeo_ai.gateway.router import _pick_export_layers_to_gpkg


def test_layer_id_va_a_qgis():
    assert _pick_export_layers_to_gpkg({"items": [{"layer_id": "Buffered_1", "name": "b"}]}) == "qgis"


def test_feature_class_de_arcgis_va_a_arcgispro():
    assert _pick_export_layers_to_gpkg({"items": [{"path": "memory\\buf", "name": "b"}]}) == "arcgispro"
    assert _pick_export_layers_to_gpkg({"items": [{"path": "C:/x/datos.gdb/fc", "name": "b"}]}) == "arcgispro"


def test_ambiguo_deja_la_ruta_por_defecto():
    assert _pick_export_layers_to_gpkg({"items": [{"path": "x.shp", "name": "b"}]}) is None
    assert _pick_export_layers_to_gpkg({}) is None


def test_resolve_usa_el_servidor_elegido():
    from atlasgeo_ai.gateway.router import Router

    tool = SimpleNamespace(name="export_layers_to_gpkg")
    qgis = SimpleNamespace(name="qgis", tools=[tool])
    arc = SimpleNamespace(name="arcgispro", tools=[tool])
    router = Router.__new__(Router)
    router.routes = {"export_layers_to_gpkg": "arcgispro"}        # la ultima registrada
    router._clients = {"qgis": qgis, "arcgispro": arc}
    assert router.resolve("export_layers_to_gpkg", {"items": [{"layer_id": "a"}]}) is qgis
    assert router.resolve("export_layers_to_gpkg", {"items": [{"path": "memory\\a"}]}) is arc
    assert router.resolve("export_layers_to_gpkg") is arc
