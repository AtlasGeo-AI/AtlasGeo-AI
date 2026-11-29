# ==============================================================================
# SCRIPT_ID: workflow_fields_tests
# DESCRIPTION: Presentacion de los campos en el editor de workflows: ocultos, avanzados, codigo, opciones cerradas y
#   a que se puede enlazar cada campo; y que las listas de opciones sigan coincidiendo con su servidor.
# INPUTS: {}
# OUTPUTS: {"asserts": "pistas ui/link/enum por campo"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path

from atlasgeo_ai.gateway import workflow_catalog, workflow_fields as wf

MCPS = Path(__file__).resolve().parents[2] / "builtin_mcps"


def _schema(**props):
    return {"type": "object", "properties": props, "required": list(props)}


def test_campos_de_gee_run_code_para_un_usuario():
    sch = wf.with_field_ui("gee_run_code", {**_schema(code={"type": "string"}, lang={"type": "string"},
                                                      region={"type": "string"}, edit={"type": "boolean"},
                                                      save={"type": "boolean"}, workspace={"type": "string"},
                                                      timeout={"type": "number"}), "required": ["code", "edit"]})
    p = sch["properties"]
    assert (p["code"]["ui"], p["code"]["link"]) == ("code", "none")
    assert p["lang"]["enum"] == ["py", "js"] and p["lang"]["labels"]["js"] == "JavaScript" and p["lang"]["link"] == "inputs"
    assert {k for k, v in p.items() if v.get("ui") == "hidden"} == {"edit", "save", "workspace"}
    assert p["timeout"]["ui"] == "advanced" and p["region"]["link"] == "all"
    assert "edit" not in sch["required"] and "code" in sch["required"]


def test_confirmaciones_ocultas_y_booleanos_solo_como_entrada():
    p = wf.with_field_ui("db_save_layers", _schema(confirm_destructive={"type": "boolean"}, db={"type": "string"}))["properties"]
    assert p["confirm_destructive"]["ui"] == "hidden" and p["db"]["link"] == "all"
    assert wf.field_ui("classify_ground", "allow_geographic", {"type": "boolean"})["link"] == "inputs"
    assert wf.field_ui("db_migrate", "target", {"type": "string"}).get("ui") is None      # destino de la migracion: visible


def test_las_opciones_coinciden_con_su_servidor():
    """Cada valor de FIELD_CHOICES aparece en el codigo del servidor que define la tool (aviso si alguien lo cambia)."""
    sources = {p: p.read_text(encoding="utf-8", errors="ignore") for p in MCPS.rglob("*.py") if "tests" not in p.parts}
    for tool, fields in wf.FIELD_CHOICES.items():
        owner = next((p for p, text in sources.items() if re.search(rf"def {tool}\(", text)), None)
        assert owner is not None, tool
        server_dir = next(parent for parent in owner.parents if parent.parent == MCPS)
        text = "\n".join(t for p, t in sources.items() if server_dir in p.parents)
        for field, hint in fields.items():
            for value in hint["enum"]:
                assert re.search(rf"['\"]{re.escape(value)}['\"]", text), f"{tool}.{field}: '{value}'"


def test_formulario_dinamico_pregunta_opciones_al_ejecutar():
    params = workflow_catalog.normalize_details("run_envi_task", {"parameters": [
        {"name": "METHOD", "type": "string", "choice_list": ["a", "b"]}, {"name": "INPUT_RASTER", "type": "ENVIRaster"}]})
    assert {p["name"]: p["link"] for p in params} == {"METHOD": "inputs", "INPUT_RASTER": "all"}
    assert "gee_run_code" not in workflow_catalog.ALGORITHM_ARGS          # su codigo va primero; el script guardado es opcional
    saved = workflow_catalog.lookup(workflow_catalog.LOOKUP_RECIPE, "agua")["items"]
    assert any(i["id"] == "gee_water_mask" and i["group"] == "Receta de fabrica" for i in saved)


def test_la_paleta_solo_ofrece_herramientas_de_procesamiento():
    assert workflow_catalog.in_palette("run_processing") and workflow_catalog.in_palette("gee_export")
    assert workflow_catalog.in_palette("gee_run_code")                                   # caja de codigo
    for assistant_only in ("find_tool_for_task", "buscar_en_cerebro", "log_execution", "job_confirmation",
                           "gee_status", "search_geoprocessing_tools", "workspace_list"):
        assert not workflow_catalog.in_palette(assistant_only), assistant_only


def test_claves_del_export_de_un_script():
    from atlasgeo_ai.gateway import workflow_catalog as wc

    js = "var x = 1;\nvar EXPORT = {\n  ndvi: ndvi,  // raster\n  'agua': f({a: 1}),\n  rgb: img.select(['B4', 'B3'])\n};"
    assert wc.export_dict_keys(js) == ["ndvi", "agua", "rgb"]                  # solo el primer nivel
    assert wc.export_dict_keys('EXPORT = {"ndvi": a, "ndwi": b}') == ["ndvi", "ndwi"]
    assert wc.export_dict_keys("var EXPORT = ndvi;") == [] and wc.export_dict_keys("") == []
    assert "No se pudo leer" in wc.export_keys(code_file="C:/no/existe.js")["message"]


def test_paso_sin_ningun_elemento_hecho_falla():
    from atlasgeo_ai.tools import recipe_runner as rr

    assert "ningun elemento" in rr.item_errors({"loaded": [], "errors": [{"path": "x", "error": "no existe"}]})
    assert rr.item_errors({"loaded": ["a"], "errors": [{"error": "b"}]}) is None      # parcial: queda hecho con aviso
    assert rr.item_errors({"errors": ["x"]}) is None                                  # tool sin lista de hechos
    assert rr.item_errors({"loaded": []}) is None


def test_bbox_acepta_el_poligono_del_usuario(tmp_path):
    import zipfile

    import geopandas as gpd
    import pytest
    from shapely.geometry import box

    from atlasgeo_ai.tools import recipe_data

    gdf = gpd.GeoDataFrame({"n": ["a"]}, geometry=[box(370000, 8820000, 380000, 8830000)], crs="EPSG:32718")
    gpkg = tmp_path / "aoi.gpkg"
    gdf.to_file(gpkg, layer="distrito")
    bb = recipe_data.polygon_bbox(str(gpkg))
    assert -77 < bb[0] < bb[2] < -76 and -11 < bb[1] < bb[3] < -10                   # reproyectado a lon/lat
    assert recipe_data.polygon_bbox(f"{gpkg}/distrito") == bb                          # capa dentro de la base
    kml = tmp_path / "doc.kml"
    gdf.to_crs(4326).to_file(kml, driver="KML")
    kmz = tmp_path / "aoi.kmz"
    with zipfile.ZipFile(kmz, "w") as zf:
        zf.write(kml, "doc.kml")
    assert recipe_data.polygon_bbox(str(kmz)) == pytest.approx(bb, abs=1e-5)
    out = recipe_data.polygon_bboxes({"bbox": str(gpkg), "bbox_crs": "EPSG:32718", "date_start": "x"})
    assert out["bbox"] == bb and out["bbox_crs"] == "EPSG:4326" and out["date_start"] == "x"
    assert recipe_data.polygon_bboxes({"bbox": [1, 2, 3, 4]}) == {"bbox": [1, 2, 3, 4]}     # escrito a mano: igual
    with pytest.raises(recipe_data.DataError):
        recipe_data.polygon_bbox(str(tmp_path / "no_existe.shp"))


def test_campos_de_stac_en_el_editor(monkeypatch):
    from atlasgeo_ai.gateway import workflow_fields as wf
    from atlasgeo_ai.tools import stac_collections

    assert wf.field_ui("search_stac", "bbox", {"type": "array"})["polygon"]
    assert wf.field_ui("search_stac", "assets", {"type": "array"})["title"] == "Bandas que vas a usar"
    assert wf.field_ui("search_stac", "stac_url", {"type": "string"})["ui"] == "hidden"     # lo fija la coleccion
    cols = [{"id": "sentinel-2-l2a", "title": "Sentinel-2 Level-2A", "catalog": "earth-search",
             "catalog_label": "earth-search (AWS)", "description": ""},
            {"id": "hls2-s30", "title": "HLS Sentinel-2", "catalog": "planetary-computer",
             "catalog_label": "Planetary Computer", "description": ""},
            {"id": "sentinel-5p-l2", "title": "Sentinel-5P NO2", "catalog": "planetary-computer",
             "catalog_label": "Planetary Computer", "description": ""}]
    monkeypatch.setattr(stac_collections, "collections", lambda: (cols, ""))
    items = workflow_catalog.lookup(workflow_catalog.LOOKUP_STAC, "sentinel 2")["items"]
    assert items[0]["id"] == "sentinel-2-l2a" and items[0]["set"] == {"stac_url": "earth-search"}
    assert next(i for i in items if i["id"] == "hls2-s30")["set"] == {"stac_url": "planetary-computer"}
    assert "Escribe" in workflow_catalog.lookup(workflow_catalog.LOOKUP_STAC, "")["message"]
    cols += [{"id": "landsat-c2-l2", "title": "Landsat Collection 2 Level-2", "catalog": c, "catalog_label": c,
              "description": ""} for c in ("earth-search", "planetary-computer")]
    landsat = workflow_catalog.lookup(workflow_catalog.LOOKUP_STAC, "landsat")["items"]
    assert [i["set"]["stac_url"] for i in landsat] == ["planetary-computer", "earth-search"]   # la gratuita primero
    assert "pago" in landsat[1]["description"]


def test_cajas_de_remote_sensing_faciles_de_llenar(monkeypatch):
    from types import SimpleNamespace

    from atlasgeo_ai.tools import stac_collections

    assert wf.field_ui("download_assets", "bbox_crs", {"type": "string"})["ui"] == "hidden"
    assert wf.field_ui("clip_raster", "output_path", {"type": "string"})["suggest"].endswith("/outputs/{id}.tif")
    scl = wf.field_ui("apply_cloud_mask", "scl_path", {"type": "string"})
    assert scl["input"] and scl["title"] == "Capa de calidad"
    assert wf.field_ui("download_scene", "max_gb", {"type": "number"})["ui"] == "advanced"
    props = {"assets": {"type": "object"}, "output_dir": {"type": "string"}}
    router = SimpleNamespace(routes={"download_assets": "remote_sensing"},
                             _schemas={"download_assets": SimpleNamespace(name="download_assets", description="",
                                                                          inputSchema={"type": "object", "properties": props})})
    entry = workflow_catalog.catalog(router)["servers"][0]["tools"][0]
    assert entry["link_from"] == {"search_stac": {"assets": "items.0.assets"}}        # al unir, toma las bandas
    assert entry["band_outputs"] == "assets.{band}.output_path"                     # una ruta por banda en los menus
    assert stac_collections._is_band("red", {"roles": ["data"]})
    assert not stac_collections._is_band("thumbnail", {"roles": ["thumbnail"]})
    assert not stac_collections._is_band("red-jp2", {"roles": ["data"]})                  # copia en otro formato
    monkeypatch.setattr(stac_collections, "assets", lambda c: [{"name": "red", "title": "Red"}, {"name": "scl", "title": "SCL"}])
    got = workflow_catalog.lookup(workflow_catalog.LOOKUP_STAC_ASSET, "sc", "sentinel-2-l2a")["items"]
    assert [i["id"] for i in got] == ["scl"]
    assert "colección" in workflow_catalog.lookup(workflow_catalog.LOOKUP_STAC_ASSET, "", "")["message"]


def test_cajas_de_qgis_faciles_de_llenar(monkeypatch):
    from atlasgeo_ai.gateway import postgis

    capa = wf.field_ui("set_raster_style", "layer_id", {"type": "string"})
    assert capa["title"] == "Capa"
    assert wf.LINK_FROM["set_raster_style"]["run_processing"] == {"layer_id": "loaded_layers.0.layer_id"}
    assert wf.LINK_FROM["zoom_to_layer"]["load_layers"] == {"layer_id": "loaded.0.layer_id"}
    assert "Viridis" in wf.field_ui("set_raster_style", "color_ramp", {"type": "string"})["enum"]
    assert "A3" in wf.field_ui("export_qgis_layout", "paper", {"type": "string"})["enum"]
    assert wf.field_ui("export_map_image", "path", {"type": "string"})["suggest"].endswith(".png")
    assert wf.field_ui("load_layer_from_path", "path", {"type": "string"})["input"]
    tabla = wf.field_ui("load_postgis_layer", "table", {"type": "string"})
    assert tabla["lookup"] == "postgis_table" and tabla["lookup_from"] == "connection"
    assert wf.ALGORITHM_OUTPUTS["run_processing"] == "output.{name}"
    monkeypatch.setattr(postgis, "registered_conns", lambda: {"prueba12": {}, "atlasgeo_test": {}})
    got = workflow_catalog.lookup(workflow_catalog.LOOKUP_POSTGIS_CONN, "prueba")["items"]
    assert [i["id"] for i in got] == ["prueba12"]


def test_cajas_de_arcgis_faciles_de_llenar():
    assert wf.field_ui("clip_features", "clip_path", {"type": "string"})["input"]
    assert wf.field_ui("buffer_features", "out_path", {"type": "string"})["suggest"] == "${workspace.path}/outputs/arcgis.gpkg/{id}"
    assert wf.field_ui("project_features", "out_coor_system", {"type": "string"})["suggest"] == "${workspace.epsg}"
    assert wf.field_ui("set_layer_symbology", "fill_color", {"type": "array"})["color"]
    assert "POINT" in wf.field_ui("create_feature_class", "geometry_type", {"type": "string"})["enum"]
    assert wf.LINK_FROM["load_layers_in_arcgis"]["buffer_features"] == {"data_paths": "result.output_0"}
    assert wf.LINK_FROM["add_map_surround"]["create_arcgis_layout"] == {"layout_name": "=layout_name"}   # se copia
    assert wf.LINK_FROM["export_layout"]["save_arcgis_project"] == {"project_path": "=project_path"}
    assert wf.field_ui("run_arcpy_tool", "path_params", {"type": "array"})["ui"] == "advanced"


def test_cajas_de_lidar_faciles_de_llenar(tmp_path, monkeypatch):
    import laspy
    import numpy as np
    import geopandas as gpd
    from pyproj import CRS
    from shapely.geometry import box

    from atlasgeo_ai.tools import recipe_data

    assert wf.field_ui("classify_ground", "output_path", {"type": "string"})["suggest"].endswith(".laz")
    assert wf.field_ui("generate_dem", "output_path", {"type": "string"})["suggest"].endswith(".tif")
    assert wf.field_ui("classify_ground", "pdal_slope", {"type": "number"})["ui"] == "advanced"
    assert wf.field_ui("filter_points", "keep_classifications", {"type": "array"})["lookup"] == "asprs_class"
    suelo = workflow_catalog.lookup(workflow_catalog.LOOKUP_ASPRS, "suelo")["items"]
    assert [i["id"] for i in suelo] == ["2"]
    # clip_points: el rectangulo va en el CRS de la nube (UTM), no en lon/lat
    header = laspy.LasHeader(point_format=3, version="1.4")
    header.add_crs(CRS.from_epsg(32718))
    las = laspy.LasData(header)
    las.x, las.y, las.z = np.array([375000.0]), np.array([8825000.0]), np.array([10.0])
    cloud = tmp_path / "nube.las"
    las.write(cloud)
    aoi = tmp_path / "aoi.gpkg"
    gpd.GeoDataFrame(geometry=[box(-76.2, -10.7, -76.1, -10.6)], crs="EPSG:4326").to_file(aoi)
    out = recipe_data.polygon_bboxes({"input_path": str(cloud), "bbox": str(aoi)}, "clip_points")
    assert 300000 < out["bbox"][0] < 500000 and 8_700_000 < out["bbox"][1] < 9_000_000     # metros UTM
    assert -77 < recipe_data.polygon_bboxes({"bbox": str(aoi)}, "search_stac")["bbox"][0] < -76    # el resto: lon/lat


def test_resto_de_servidores_faciles_de_llenar():
    assert wf.field_ui("gee_search", "bbox", {"type": "array"})["ui"] == "hidden"          # region ya es el poligono
    assert wf.LINK_FROM["gee_download_export"]["gee_run_code"] == {"task_id": "export.task_id"}
    assert wf.field_ui("spatial_db_query", "db", {"type": "string"})["lookup"] == "spatial_db"
    assert wf.field_ui("spatial_db_extent", "table", {"type": "string"})["lookup_from"] == "db"
    assert wf.LINK_FROM["db_migrate"]["db_create"] == {"source": "db"}
    assert wf.field_ui("db_migrate", "install_postgis", {"type": "boolean"})["ui"] == "advanced"
    assert wf.field_ui("run_generated_script", "script_id", {"type": "string"})["lookup"] == "generated_script"
    assert wf.LINK_FROM["metashape_run_stage"]["metashape_create_project"] == {"project": "=path"}
    assert wf.LINK_FROM["download_outputs"]["start_reconstruction"] == {"task_id": "task_id"}
    assert wf.ALGORITHM_OUTPUTS["run_envi_task"] == "outputs.{name}"
    assert wf.LINK_FROM["rustgis_read_features"]["rustgis_run_tool"] == {"layer": "layersAdded.0"}


def test_salidas_y_archivos_puntuales_no_son_datos_de_capa():
    assert wf.field_ui("save_project", "path", {"type": "string"})["output"]                 # se escribe, no se elige
    assert wf.field_ui("export_map_image", "path", {"type": "string"})["output"]             # toda salida propuesta
    modelo = wf.field_ui("qgis_run_model", "model_path", {"type": "string"})
    assert modelo["file"].startswith("Modelo de QGIS|*.model3") and "input" not in modelo
    assert "*.aprx" in wf.field_ui("export_layout", "project_path", {"type": "string"})["file"]
    nube = wf.field_ui("classify_ground", "input_path", {"type": "string"})
    assert "db" not in nube["sources"] and "*.laz" in nube["filter"]                        # sin "Base de datos"


def test_workflow_run_muestra_solo_los_campos_del_programa():
    from atlasgeo_ai.gateway.local_tool_schemas import WORKFLOW_RUN_SCHEMA

    props = wf.with_field_ui("workflow_run", WORKFLOW_RUN_SCHEMA)["properties"]
    assert props["name"]["lookup"] == "workflow_name" and "software" not in props["name"]
    assert props["from_step"]["ui"] == wf.UI_HIDDEN
    assert props["project"]["software"] == ["metashape"]
    assert props["tool"]["software"] == ["arcgis"] and props["output_dir"]["software"] == ["envi"]
    assert "metashape" not in props["parameters"]["software"]
    assert all(props[k]["ui"] == wf.UI_HIDDEN for k in ("validate_only", "force", "confirm_overwrite"))


def test_run_generated_script_toma_el_script_validado_de_un_archivo(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import script_registry

    scripts = tmp_path / "generated_scripts" / "executor"
    scripts.mkdir(parents=True)
    validado = scripts / "ndvi_lotes.py"
    validado.write_text("print('ok')", encoding="utf-8")
    suelto = tmp_path / "prueba.py"
    suelto.write_text("print('ok')", encoding="utf-8")
    monkeypatch.setattr("atlasgeo_ai.paths.generated_scripts_dir", lambda: tmp_path / "generated_scripts")
    monkeypatch.setattr(script_registry, "brain_script_dirs", lambda: [])
    hit = workflow_catalog.lookup(workflow_catalog.LOOKUP_SCRIPT, str(validado))
    assert [i["id"] for i in hit["items"]] == ["ndvi_lotes"]
    miss = workflow_catalog.lookup(workflow_catalog.LOOKUP_SCRIPT, str(suelto))
    assert miss["items"] == [] and "caja Script" in miss["message"]
    spec = wf.with_field_ui("run_generated_script", {"properties": {"script_id": {"type": "string"}}})
    assert spec["properties"]["script_id"]["lookup"] == "generated_script" and "*.py" in spec["properties"]["script_id"]["file"]


def test_lo_obligatorio_nunca_va_a_avanzado_y_los_campos_tienen_titulo_en_espanol():
    sch = wf.with_field_ui("cluster_points_dbscan", {**_schema(table_name={"type": "string"}, schema={"type": "string"},
                                                               timeout={"type": "number"}),
                                                     "required": ["table_name", "timeout"]})
    p = sch["properties"]
    assert p["schema"]["ui"] == "advanced" and "ui" not in p["timeout"]                  # obligatorio: visible
    assert p["table_name"]["title"] == "Tabla" and p["timeout"]["title"] == "Tiempo máximo (s)"
    assert wf.field_ui("export_qgis_layout", "scale", {"type": "number"})["title"] == "Escala del mapa (1:N)"
    assert wf.field_ui("gee_export", "scale", {"type": "number"})["title"] == "Resolución (m)"
    assert wf.field_ui("load_layer_from_path", "name", {"type": "string"})["title"] == "Nombre de la capa"   # gana FIELD_HINTS
    assert wf.field_ui("metashape_run_workflow", "forzar", {"type": "boolean"})["ui"] == "hidden"
    assert wf.field_ui("buffer_features", "in_path", {"type": "string", "title": "In Path"})["title"] == "Capa de entrada"
    assert wf.field_ui("x", "in_path", {"type": "string", "title": "Mi capa"})["title"] == "Mi capa"      # titulo propio


def test_biblioteca_find_es_facil_de_llenar(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import biblioteca

    p = {k: wf.field_ui("biblioteca_find", k, {"type": "string"}) for k in ("texto", "tipo", "carpeta")}
    assert p["texto"]["title"] == "Buscar por nombre" and "rasters" in p["tipo"]["enum"]
    assert p["tipo"]["labels"]["grupos_fotos"].startswith("Vuelos de dron") and p["tipo"]["link"] == "inputs"
    assert p["carpeta"]["lookup"] == workflow_catalog.LOOKUP_BIBLIOTECA_FOLDER
    monkeypatch.setattr(biblioteca, "carpetas", lambda: {"Oxapampa": {"path": "D:/datos/oxa"}, "Lima": {"path": "E:/lima"}})
    assert [i["id"] for i in workflow_catalog.lookup(workflow_catalog.LOOKUP_BIBLIOTECA_FOLDER, "oxa")["items"]] == ["Oxapampa"]


def test_workflow_run_toma_el_workflow_registrado_de_un_archivo(tmp_path, monkeypatch):
    from atlasgeo_ai.tools import workflows

    modelo = tmp_path / "cuencas.model3"
    modelo.write_text("<x/>", encoding="utf-8")
    monkeypatch.setattr(workflows, "_load", lambda: {"workflows": {"Cuencas": {"path": str(modelo), "software": "qgis"}}})
    hit = workflow_catalog.lookup(workflow_catalog.LOOKUP_WORKFLOW, str(modelo))["items"]
    assert [(i["id"], i["software"], i["group"]) for i in hit] == [("Cuencas", "qgis", "QGIS")]
    otro = tmp_path / "otro.model3"
    otro.write_text("<x/>", encoding="utf-8")
    miss = workflow_catalog.lookup(workflow_catalog.LOOKUP_WORKFLOW, str(otro))
    assert miss["items"] == [] and "Mis workflows" in miss["message"]
    assert "*.model3" in wf.field_ui("workflow_run", "name", {"type": "string"})["file"]
