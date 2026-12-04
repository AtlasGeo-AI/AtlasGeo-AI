# ==============================================================================
# SCRIPT_ID: colab_geo_tests
# DESCRIPTION: Tests offline de lo espacial del cuaderno de Colab: el codigo de la maquina (capas del kernel, vista en
#   el mapa de vectores y rasters, guardar una capa) corre aqui con geopandas/rasterio reales y un IPython falso; los
#   avisos geoespaciales al terminar una celda; enviar una capa (extraccion de una base, archivos de un workspace,
#   linaje); scripts reutilizables con PARAMS; informe HTML con linaje; abrir en el SIG por el gateway.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento con dobles de la maquina, de Google y del gateway"}
# DEPENDENCIES: [pytest, geopandas, rasterio, shapely, pillow]
# EPSG_TARGET: 4326 y 32718 (capas de prueba)
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import geo, machine, report, scripts, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

use_bundled_geo_data()                      # este equipo de pruebas imita la maquina: PROJ propio de rasterio

gpd = pytest.importorskip("geopandas")
shapely_geometry = pytest.importorskip("shapely.geometry")


class Events:
    def __init__(self) -> None:
        self.callbacks: dict[str, list[Any]] = {"post_run_cell": []}

    def register(self, name: str, fn: Any) -> None:
        self.callbacks[name].append(fn)

    def unregister(self, name: str, fn: Any) -> None:
        self.callbacks[name].remove(fn)


class GeoMachine:
    """El kernel de la maquina aqui: un espacio de nombres con get_ipython() y la carpeta de trabajo temporal."""

    def __init__(self, workdir: Path) -> None:
        self.workdir, self.ns, self.events = workdir, {}, Events()
        ipython = types.SimpleNamespace(user_ns=self.ns, events=self.events)
        self.ns["get_ipython"] = lambda: ipython

    def _exec(self, code: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            exec(code, self.ns)
        return out.getvalue()

    def run_internal(self, code: str, idle_timeout: float) -> list[dict[str, Any]]:
        return [{"output_type": "stream", "name": "stdout", "text": self._exec(code)}]

    def cell(self, code: str) -> str:
        """Ejecuta una celda del usuario y devuelve lo que imprimieron los avisos al terminar."""
        self._exec(code)
        result = types.SimpleNamespace(info=types.SimpleNamespace(raw_cell=code), error_in_exec=None)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            for fn in self.events.callbacks["post_run_cell"]:
                fn(result)
        return out.getvalue()


@pytest.fixture
def vm(tmp_path, monkeypatch):
    workdir = tmp_path / "maquina"
    workdir.mkdir()
    monkeypatch.setattr(settings, "WORKDIR", str(workdir))
    machine_ = GeoMachine(workdir)
    machine_.ns["gpd"] = gpd
    return machine_


def _points(crs: str = "EPSG:4326") -> Any:
    return gpd.GeoDataFrame({"nombre": ["a", "b"]}, geometry=[shapely_geometry.Point(-76, -10),
                                                             shapely_geometry.Point(-75.9, -10.1)], crs=crs)


def test_lista_capas_del_kernel_y_archivos(vm):
    vm.ns["pozos"] = _points()
    _points().to_file(vm.workdir / "pozos.gpkg", driver="GPKG")
    (vm.workdir / "notas.txt").write_text("x")
    items = geo.spatial_items(vm)
    assert items["variables"] == [{"name": "pozos", "kind": "vector", "features": 2, "crs": "EPSG:4326"}]
    assert items["files"] == [{"path": "pozos.gpkg", "kind": "vector"}]


def test_vista_de_un_vector_en_wgs84(vm):
    vm.ns["pozos"] = _points().to_crs(32718)
    view = geo.preview(vm, variable="pozos")
    assert view["kind"] == "vector" and view["features"] == 2 and view["crs"] == "EPSG:32718"
    lon, lat = view["geojson"]["features"][0]["geometry"]["coordinates"]
    assert lon == pytest.approx(-76, abs=1e-6) and lat == pytest.approx(-10, abs=1e-6)


def test_vista_sin_crs_es_un_mensaje_claro(vm):
    vm.ns["sin"] = _points().set_crs(None, allow_override=True)
    with pytest.raises(ColabError, match="set_crs"):
        geo.preview(vm, variable="sin")
    with pytest.raises(ColabError, match="no es una capa"):
        geo.preview(vm, variable="otra")


def test_vista_de_un_raster_como_imagen(vm):
    rasterio = pytest.importorskip("rasterio")
    pytest.importorskip("PIL")
    import numpy as np
    from rasterio.transform import from_origin

    path = vm.workdir / "dem.tif"
    with rasterio.open(path, "w", driver="GTiff", width=40, height=20, count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(-76, -10, 0.01, 0.01)) as dst:
        dst.write(np.arange(800, dtype="float32").reshape(1, 20, 40))
    view = geo.preview(vm, path="dem.tif")
    assert view["kind"] == "raster" and view["size"] == [40, 20]
    (south, west), (north, east) = view["bounds"]
    assert (west, north) == pytest.approx((-76, -10)) and (east, south) == pytest.approx((-75.6, -10.2))
    assert view["png"]


def test_guardar_una_capa_del_kernel_sin_sobrescribir(vm):
    vm.ns["pozos"] = _points()
    first, second = geo.export_variable(vm, "pozos"), geo.export_variable(vm, "pozos")
    assert first["path"] == f"{geo.EXPORT_DIR}/pozos.gpkg" and second["path"] == f"{geo.EXPORT_DIR}/pozos_2.gpkg"
    assert len(gpd.read_file(vm.workdir / first["path"])) == 2


def test_no_deja_funciones_en_el_kernel(vm):
    geo.spatial_items(vm)
    assert "_atlas_geo" not in vm.ns and "__atlas_out" not in vm.ns


# ------------------------------------------------------------------ avisos geoespaciales

@pytest.fixture
def checks(vm):
    vm._exec(geo.checks_setup_code())
    vm._exec(geo.checks_switch_code(True))
    return vm


def test_aviso_de_crs_distintos_al_combinar(checks):
    checks.ns["a"], checks.ns["b"] = _points(), _points().to_crs(32718)
    out = checks.cell("c = gpd.sjoin(a, b)")
    assert "distinto sistema de coordenadas" in out and "EPSG:32718" in out


def test_aviso_de_area_en_grados_pero_no_si_reproyecta(checks):
    checks.ns["a"] = _points()
    assert "esta en grados" in checks.cell("x = a.area")
    assert "esta en grados" not in checks.cell("x = a.to_crs(32718).area")


def test_aviso_de_geometrias_invalidas_al_combinar(checks):
    bowtie = shapely_geometry.Polygon([(0, 0), (1, 1), (1, 0), (0, 1)])
    checks.ns["p"] = gpd.GeoDataFrame(geometry=[bowtie], crs="EPSG:32718")
    assert "1 geometria(s) invalida(s)" in checks.cell("u = p.dissolve()")
    assert checks.cell("n = len(p)") == ""                      # sin operacion que combine: no se revisa


def test_avisos_apagados_y_sin_duplicar_el_gancho(checks):
    checks._exec(geo.checks_setup_code())                         # reinstalar no duplica el aviso
    assert len(checks.events.callbacks["post_run_cell"]) == 1
    checks._exec(geo.checks_switch_code(False))
    checks.ns["a"] = _points()
    assert checks.cell("x = a.area") == ""


def test_la_sesion_aplica_el_ajuste_una_vez_por_kernel(colab, fake_runtimes):
    from atlasgeo_ai.builtin_mcps.colab.tests.conftest import FakeKernel

    colab.run("x = 1")
    colab.run("y = 2")
    kernel = FakeKernel.instances[-1]
    installs = [c for c in kernel.executed if c.startswith(geo.checks_setup_code())]
    assert installs == [geo.checks_setup_code() + "\n" + geo.checks_switch_code(True)]     # una vez por kernel
    settings.update_settings(geo_checks=False)
    colab.run("z = 3")
    assert kernel.executed[-2].endswith(geo.checks_switch_code(False))


# ------------------------------------------------------------------ enviar capas

class FakeContents:
    def __init__(self) -> None:
        self.uploaded: list[tuple[str, str]] = []

    def upload(self, local: Path, remote: str) -> dict[str, Any]:
        self.uploaded.append((Path(local).name, remote))
        return {"remote": remote}


class FakeColab:
    def __init__(self) -> None:
        self.files, self.runs = FakeContents(), []

    def contents(self) -> FakeContents:
        return self.files

    def run(self, code: str, **kwargs: Any) -> dict[str, Any]:
        self.runs.append((code, kwargs))
        return {"id": "e1", "status": "ok", "outputs": []}


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setattr("atlasgeo_ai.gateway.workspace.workspace_info",
                        lambda name: {"name": name, "path": str(root), "epsg": 32718} if name == "ws" else None)
    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard.workspace_roots", lambda: {"ws": root})
    monkeypatch.setattr("atlasgeo_ai.tools.biblioteca.carpetas", lambda: {})
    return root


def test_enviar_un_shapefile_del_workspace_con_sus_compañeros(workspace):
    _points().to_file(workspace / "pozos.shp")
    colab = FakeColab()
    geo.send_layer(colab, "file", path=str(workspace / "pozos.shp"), workspace="ws")
    sent = {name for name, _ in colab.files.uploaded}
    assert {"pozos.shp", "pozos.dbf", "pozos.shx", "pozos.prj"} <= sent
    code, kwargs = colab.runs[0]
    assert "pozos = gpd.read_file('capas/pozos.shp').to_crs(epsg=32718)" in code
    assert kwargs["lineage"]["layer"]["workspace"] == "ws" and kwargs["source"] == "user"


def test_el_llm_no_envia_archivos_fuera_de_workspace_o_biblioteca(workspace, tmp_path):
    otro = tmp_path / "fuera.geojson"
    _points().to_file(otro, driver="GeoJSON")
    with pytest.raises(ColabError, match="workspace o en la biblioteca"):
        geo.send_layer(FakeColab(), "file", path=str(otro), caller="llm")


def test_enviar_desde_una_base_solo_el_subconjunto_reproyectado(workspace, monkeypatch):
    calls = {}

    async def extract(source, name, table, ws, *, schema, where, output, **kw):
        calls.update(source=source, name=name, table=table, epsg=ws["epsg"], where=where)
        _points().to_crs(ws["epsg"]).to_file(output, driver="GPKG")
        return {"path": str(output)}

    monkeypatch.setattr("atlasgeo_ai.tools.layer_extract.extract", extract)
    monkeypatch.setattr(geo, "db_tables", lambda *a: [{"table": "Distritos 2024", "geometry": "MULTIPOLYGON"}])
    colab = FakeColab()
    geo.send_layer(colab, "postgis", name="supa", table="Distritos 2024", where="dep = 'PASCO'", workspace="ws")
    assert calls == {"source": "postgis", "name": "supa", "table": "Distritos 2024", "epsg": 32718,
                     "where": "dep = 'PASCO'"}
    code, kwargs = colab.runs[0]
    assert code.startswith("import geopandas as gpd\ndistritos_2024 = gpd.read_file('capas/Distritos_2024.gpkg')\n")
    assert kwargs["lineage"]["layer"]["origin"] == "supa.Distritos 2024"


def test_tabla_sin_geometria_de_una_base_llega_como_dataframe(workspace, monkeypatch, tmp_path):
    import sqlite3

    db = tmp_path / "medidas.sqlite"
    with sqlite3.connect(db) as con:
        con.execute("CREATE TABLE lecturas (estacion TEXT, valor REAL)")
        con.executemany("INSERT INTO lecturas VALUES (?, ?)", [("A", 1.5), ("B", 2.0), ("A", 3.0)])
    monkeypatch.setattr("atlasgeo_ai.gateway.spatial.resolve_db_path", lambda name: str(db))
    assert {"schema": "", "table": "lecturas", "geometry": None} in geo.db_tables("spatial_db", "medidas")
    colab = FakeColab()
    geo.send_layer(colab, "spatial_db", name="medidas", table="lecturas", where="estacion = 'A'", workspace="ws")
    assert colab.files.uploaded == [("lecturas.csv", "capas/lecturas.csv")]
    code, kwargs = colab.runs[0]
    assert "lecturas = pd.read_csv('capas/lecturas.csv', sep=',', encoding='utf-8')" in code
    assert kwargs["lineage"]["layer"]["kind"] == "table" and kwargs["lineage"]["layer"]["epsg"] is None
    with pytest.raises(ColabError, match="no tiene la tabla"):
        geo.send_layer(FakeColab(), "spatial_db", name="medidas", table="otra")


def test_csv_de_excel_en_español_con_coordenadas(workspace):
    (workspace / "campo.csv").write_bytes("punto;este;norte;descripción\nP1;380000;8800000;río\n".encode("latin-1"))
    colab = FakeColab()
    geo.send_layer(colab, "file", path=str(workspace / "campo.csv"), workspace="ws", x="este", y="norte",
                   crs="EPSG:32718")
    code, kwargs = colab.runs[0]
    assert "pd.read_csv('capas/campo.csv', sep=';', encoding='latin-1')" in code
    assert "gpd.points_from_xy(_atlas_tabla['este'], _atlas_tabla['norte']), crs='EPSG:32718').to_crs(epsg=32718)" in code
    assert kwargs["lineage"]["layer"]["kind"] == "vector"
    with pytest.raises(ColabError, match="sistema de coordenadas"):
        geo.send_layer(FakeColab(), "file", path=str(workspace / "campo.csv"), x="este", y="norte")


def test_excel_parquet_y_geoparquet(workspace):
    import pandas as pd

    pd.DataFrame({"a": [1, 2]}).to_excel(workspace / "datos.xlsx", sheet_name="Hoja2", index=False)
    pd.DataFrame({"a": [1, 2]}).to_parquet(workspace / "tabla.parquet")
    _points().to_parquet(workspace / "pozos.parquet")
    colab = FakeColab()
    geo.send_layer(colab, "file", path=str(workspace / "datos.xlsx"), sheet="Hoja2")
    geo.send_layer(colab, "file", path=str(workspace / "tabla.parquet"))
    geo.send_layer(colab, "file", path=str(workspace / "pozos.parquet"), workspace="ws")
    codes = [c for c, _ in colab.runs]
    assert "datos = pd.read_excel('capas/datos.xlsx', sheet_name='Hoja2')" in codes[0]
    assert "tabla = pd.read_parquet('capas/tabla.parquet')" in codes[1]
    assert "pozos = gpd.read_parquet('capas/pozos.parquet').to_crs(epsg=32718)" in codes[2]


def test_origen_desconocido(workspace):
    with pytest.raises(ColabError, match="Origen desconocido"):
        geo.send_layer(FakeColab(), "wms")


# ------------------------------------------------------------------ scripts reutilizables

@pytest.fixture
def saved_runs(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setattr("atlasgeo_ai.paths.user_home", lambda: home)
    monkeypatch.setattr("atlasgeo_ai.tools.tool_registry.user_home", lambda: home)
    registered, forgotten = [], []
    monkeypatch.setattr("atlasgeo_ai.brain.references.register", lambda ref: registered.append(ref) or "tool:x")
    monkeypatch.setattr("atlasgeo_ai.brain.references.forget", lambda server, ref, kind="": forgotten.append((server, ref)))
    ok = [{"output_type": "stream", "name": "stdout", "text": "listo\n"}]
    ids = [session.record_imported("PARAMS = {'umbral': 0.3, 'capa': 'a.gpkg'}", ok),
           session.record_imported("print(PARAMS['umbral'])", ok),
           session.record_imported("1/0", [{"output_type": "error", "ename": "ZeroDivisionError", "evalue": "x"}])]
    return ids, registered, forgotten, home


def test_guardar_tool_desde_celdas_que_funcionaron(saved_runs):
    ids, registered, _, home = saved_runs
    res = scripts.save([{"exec": i} for i in ids], "umbral_ndvi", "Clasifica por umbral")
    assert res["saved"] and res["params"] == {"umbral": 0.3, "capa": "a.gpkg"}
    assert Path(res["path"]) == home / "tools" / "colab" / "umbral_ndvi.py"
    text = Path(res["path"]).read_text(encoding="utf-8")
    assert "# SCRIPT_ID: umbral_ndvi" in text and "1/0" not in text           # la celda con error no va
    assert registered[0].kind == "tool" and registered[0].run_with.startswith("colab_run_script(script_id='umbral_ndvi'")
    assert scripts.list_saved() == [{"script_id": "umbral_ndvi", "description": "Clasifica por umbral",
                                     "params": {"umbral": 0.3, "capa": "a.gpkg"}}]


def test_quitar_tool_archiva_el_codigo_y_borra_su_referencia(saved_runs):
    from atlasgeo_ai.tools import tool_registry

    ids, _, forgotten, home = saved_runs
    scripts.save([{"exec": i} for i in ids], "umbral_ndvi", "Clasifica por umbral")
    assert tool_registry.find("umbral_ndvi", "colab")["tool_id"] == "atlasgeoai:umbral_ndvi"
    res = scripts.remove("umbral_ndvi")
    assert forgotten == [("colab", "umbral_ndvi")] and Path(res["archived"]).is_file()
    assert scripts.list_saved() == [] and not (home / "tools" / "colab" / "umbral_ndvi.json").exists()
    with pytest.raises(ColabError, match="No existe"):
        scripts.remove("umbral_ndvi")


def test_la_ejecucion_de_una_tool_de_colab_cuenta_como_uso(saved_runs, monkeypatch):
    from atlasgeo_ai.tools import tool_registry

    ids, *_ = saved_runs
    scripts.save([{"exec": i} for i in ids], "umbral_ndvi", "Clasifica por umbral")
    card = tool_registry.card_for_call("colab_run_script", {"script_id": "umbral_ndvi", "params": {"umbral": 1}})
    assert card and card["name"] == "umbral_ndvi"


def test_sin_params_no_se_guarda(saved_runs):
    ids, *_ = saved_runs
    with pytest.raises(ColabError, match="PARAMS"):
        scripts.save([{"exec": ids[1]}], "sin_params", "algo")


def test_ejecutar_script_reemplaza_solo_los_params_indicados(saved_runs):
    ids, *_ = saved_runs
    scripts.save([{"exec": i} for i in ids], "umbral_ndvi", "Clasifica por umbral")
    code = scripts.code_with("umbral_ndvi", {"umbral": 0.5})
    ns: dict[str, Any] = {}
    exec(code, ns)
    assert ns["PARAMS"] == {"umbral": 0.5, "capa": "a.gpkg"}
    with pytest.raises(ColabError, match="no tiene: otro"):
        scripts.code_with("umbral_ndvi", {"otro": 1})
    colab = FakeColab()
    scripts.run(colab, "umbral_ndvi", {"umbral": 0.5}, caller="llm")
    assert colab.runs[0][1]["lineage"] == {"script": {"id": "umbral_ndvi", "params": {"umbral": 0.5}}}


# ------------------------------------------------------------------ informe

def test_informe_con_texto_resultados_y_linaje(tmp_path):
    rid = session.record_imported("print('hola')", [{"output_type": "stream", "name": "stdout", "text": "hola\n"}])
    record = session.read_execution(rid)
    record["lineage"] = {"layer": {"variable": "pozos", "origin": "supa.pozos", "where": "x > 1", "workspace": "ws",
                                   "epsg": 32718}}
    settings.write_json(session.execution_folder(rid) / session.RECORD_FILE, record)
    res = report.save([{"markdown": "# Metodo\n\n<script>x</script> **NDVI**"}, {"exec": rid}], tmp_path, "Informe Pasco")
    doc = Path(res["path"]).read_text(encoding="utf-8")
    assert Path(res["path"]).name == "Informe_Pasco.html" and "outputs" in Path(res["path"]).parts
    assert "<strong>NDVI</strong>" in doc and "<script>x</script>" not in doc        # el HTML del texto no pasa
    assert "hola" in doc and "supa.pozos" in doc and "EPSG:32718" in doc
    again = report.save([{"exec": rid}], tmp_path, "Informe Pasco")
    assert Path(again["path"]).name == "Informe_Pasco_2.html"


def test_informe_sin_celdas_ejecutadas(tmp_path):
    with pytest.raises(ColabError, match="al menos una celda"):
        report.build([{"markdown": "solo texto"}])


# ------------------------------------------------------------------ abrir en el SIG por el gateway

class FakeClient:
    def __init__(self, reply: dict[str, Any]) -> None:
        self.reply, self.calls = reply, []

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, args))
        return self.reply


class FakeRouter:
    def __init__(self, client: FakeClient | None) -> None:
        self.client = client

    def resolve(self, tool: str) -> FakeClient | None:
        return self.client


def test_abrir_en_qgis_solo_archivos_de_un_workspace(tmp_path, monkeypatch):
    from atlasgeo_ai.gateway import gis_open

    root = tmp_path / "ws"
    (root / "outputs").mkdir(parents=True)
    capa = root / "outputs" / "pozos.gpkg"
    capa.write_text("x")
    fuera = tmp_path / "fuera.gpkg"
    fuera.write_text("x")
    monkeypatch.setattr("atlasgeo_ai.gateway.pathguard._roots", lambda: {"ws": root.resolve()})
    ok = FakeClient({"content": [{"type": "text", "text": json.dumps({"status": "ok"})}]})
    res = asyncio.run(gis_open.open_layer(FakeRouter(ok), "qgis", str(capa)))
    assert res["program"] == "QGIS" and ok.calls == [("load_layer_from_path", {"path": str(capa.resolve()), "name": "pozos"})]
    assert "workspace" in asyncio.run(gis_open.open_layer(FakeRouter(ok), "qgis", str(fuera)))["error"]
    assert "no esta conectado" in asyncio.run(gis_open.open_layer(FakeRouter(None), "arcgispro", str(capa)))["error"]
    assert "desconocido" in asyncio.run(gis_open.open_layer(FakeRouter(ok), "grass", str(capa)))["error"]


def test_resultado_de_la_maquina_marca_errores_esperados():
    raw = [{"output_type": "stream", "text": machine.RESULT_MARKER + json.dumps({machine.ERROR_KEY: "dato malo"}) + "\n"}]
    with pytest.raises(ColabError, match="dato malo"):
        machine.result_of(raw, "x")
    assert sys.modules["atlasgeo_ai.builtin_mcps.colab.engine.machine"] is machine
