# ==============================================================================
# SCRIPT_ID: metashape_runtime_tests
# DESCRIPTION: Runtime de AtlasGeo dentro de Metashape (en proceso, con el modulo simulado): enums por nombre,
#   rutas de objeto, llamada generica, codigo libre, multiespectral, importar rasters y reglas del modo en vivo.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de atlasgeo_metashape/"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest

from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape import dispatch, serialize
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.context import Context, OpError
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.ops_api import _parse_doc
from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.ops_stages import multispectral_groups


@pytest.fixture()
def doc(fake_metashape, tmp_path):
    d = fake_metashape.Document()
    ch = d.addChunk()
    ch.label = "Vuelo"
    d.save(str(tmp_path / "p.psx"))
    return d


def _run(M, doc, op, live=False, **params):
    return dispatch.run(M, doc, {"op": op, "params": params}, live=live)


def test_enums_por_nombre_y_crs(fake_metashape):
    M = fake_metashape
    assert serialize.resolve_value(M, "ElevationData") == M.ElevationData
    assert serialize.resolve_value(M, "Metashape.MildFiltering") == M.MildFiltering
    assert serialize.resolve_value(M, "NoEsUnEnum") == "NoEsUnEnum"
    assert serialize.resolve_value(M, "C:/datos/orto.tif") == "C:/datos/orto.tif"
    crs = serialize.resolve_value(M, {"epsg": 32718})
    assert isinstance(crs, M.CoordinateSystem) and crs.name == "EPSG::32718"
    assert serialize.resolve_value(M, {"a": ["ModelData", 3]}) == {"a": [M.ModelData, 3]}


def test_rutas_de_objeto(fake_metashape, doc):
    ctx = Context(fake_metashape, doc, live=False)
    assert serialize.resolve_target(ctx, "chunk").label == "Vuelo"
    assert serialize.resolve_target(ctx, "document") is doc
    for bad in ("os.system", "chunk.__class__", "chunk.cameras[5]", "chunk.noexiste"):
        with pytest.raises(OpError):
            serialize.resolve_target(ctx, bad)


def test_call_lee_escribe_y_llama(fake_metashape, doc):
    M = fake_metashape
    assert _run(M, doc, "call", target="chunk", method="label")["result"]["value"] == "Vuelo"
    assert _run(M, doc, "call", target="chunk", method="label", value="Nuevo")["result"]["value"] == "Nuevo"
    res = _run(M, doc, "call", target="chunk", method="buildDem", kwargs={"source_data": "TiePointsData"})
    assert res["ok"] and doc.chunk.elevation is not None
    assert "no tiene el miembro" in _run(M, doc, "call", method="_privado")["error"]


def test_run_code_captura_print_y_result(fake_metashape, doc):
    res = _run(fake_metashape, doc, "run_code", code="print(chunk.label)\nresult = {'n': len(doc.chunks)}")
    assert res["ok"] and res["result"]["stdout"].strip() == "Vuelo" and res["result"]["result"] == {"n": 1}
    err = _run(fake_metashape, doc, "run_code", code="print('paso 1')\n1/0")
    assert not err["ok"] and "ZeroDivisionError" in err["error"] and "linea 2" in err["error"]
    assert "paso 1" in err["error"]                              # lo impreso antes del fallo no se pierde


def test_import_raster_pide_proyecto_guardado(fake_metashape, tmp_path):
    M = fake_metashape
    tif = tmp_path / "o.tif"
    tif.write_bytes(b"II*")
    nuevo = M.Document()                   # sin .psx: Metashape falla con 'Empty frame path'
    res = _run(M, nuevo, "import_raster", path=str(tif))
    assert not res["ok"] and "no esta guardado" in res["error"]


def test_en_vivo_no_cambia_el_proyecto_de_tu_ventana(fake_metashape, doc, tmp_path):
    otro = tmp_path / "otro.psx"
    otro.write_text('{"chunks": []}', encoding="utf-8")
    res = dispatch.run(fake_metashape, doc, {"op": "project_info", "project": str(otro)}, live=True)
    assert not res["ok"] and "metashape_open_project" in res["error"]
    doc.modified = True
    res = _run(fake_metashape, doc, "open_project", live=True, path=str(otro))
    assert not res["ok"] and "sin guardar" in res["error"]


def test_agrupar_capturas_multiespectrales():
    files, groups = multispectral_groups([f"IMG_0002_{b}.tif" for b in (1, 2, 3)] +
                                         [f"IMG_0001_{b}.tif" for b in (3, 1, 2)])
    assert groups == [3, 3] and files[0] == "IMG_0001_1.tif" and files[3] == "IMG_0002_1.tif"
    with pytest.raises(OpError):
        multispectral_groups(["IMG_0001_1.tif", "IMG_0001_2.tif", "IMG_0002_1.tif"])


def test_indice_restaura_la_transformacion_del_chunk(fake_metashape, doc, tmp_path):
    M = fake_metashape
    ch = doc.chunk
    ch.orthomosaic = object()
    ch.raster_transform.formula, ch.raster_transform.enabled = ["B1"], False
    res = _run(M, doc, "export_index", formula="(B5-B3)/(B5+B3)", path=str(tmp_path / "ndvi.tif"))
    assert res["ok"] and (tmp_path / "ndvi.tif").is_file()
    assert ch.raster_transform.formula == ["B1"] and ch.raster_transform.enabled is False


def test_cambiar_crs_transforma_el_gps_de_las_camaras(fake_metashape, doc, tmp_path):
    """Sin transformar, lat/lon se leian como metros UTM y el bloque colapsaba (DEM plano a la altura de vuelo)."""
    fotos = tmp_path / "fotos"
    fotos.mkdir()
    for i in range(3):
        (fotos / f"IMG_{i}.jpg").write_bytes(b"jpg")
    res = _run(fake_metashape, doc, "run_stage", stage="add_photos", photos_dir=str(fotos), crs_epsg=32718)
    assert res["ok"], res
    ch = doc.chunk
    assert ch.crs.name == "EPSG::32718"
    assert ch.cameras[0].reference.location[0] > 400000          # ya en metros, no -75.37


def test_dem_y_ortomosaico_se_construyen_en_el_crs_del_chunk(fake_metashape):
    from atlasgeo_ai.builtin_mcps.metashape.atlasgeo_metashape.ops_stages import chunk_projection

    ch = fake_metashape.Chunk()
    assert chunk_projection(fake_metashape, ch) == {}
    ch.crs = fake_metashape.CoordinateSystem("EPSG::32718")
    assert chunk_projection(fake_metashape, ch)["projection"].crs is ch.crs      # API 2.x: OrthoProjection


def test_op_desconocida_y_parseo_de_docstrings():
    assert "desconocida" in dispatch.run(None, None, {"op": "volar"}, live=False)["error"]
    entry = _parse_doc("buildDem(source_data=PointCloudData, [progress])\n\nBuild elevation model.\n\n"
                       ":arg source_data: Selects source.\n:type source_data: Metashape.DataSource\n")
    assert entry["signature"].startswith("buildDem(") and entry["summary"] == "Build elevation model."
    assert entry["args"] == [{"name": "source_data", "description": "Selects source.",
                              "type": "Metashape.DataSource"}]
