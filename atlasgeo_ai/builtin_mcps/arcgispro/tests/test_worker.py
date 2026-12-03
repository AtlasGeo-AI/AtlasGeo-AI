"""Prueba la logica de despacho de worker.py (Layer B) con un modulo arcpy
FALSO, sin necesitar ArcGIS Pro instalado. worker.py nunca importa arcpy a
nivel de modulo, asi que sus funciones de despacho reciben el modulo arcpy
(real o falso) como parametro explicito y se pueden probar directamente.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from arcgis_mcp import worker

# Cargado con un nombre de modulo distinto de "arcpy" (y sin tocar sys.path)
# a proposito: si lo registrasemos como sys.modules["arcpy"], contaminaria
# otros tests de la misma sesion de pytest (p.ej. test_server_import.py, que
# verifica que 'arcpy' NO este importado) porque pytest importa todos los
# modulos de test durante la fase de coleccion, antes de ejecutar nada.
_FAKE_ARCPY_PATH = Path(__file__).resolve().parent / "fixtures" / "fake_arcpy_env" / "arcpy.py"
_spec = importlib.util.spec_from_file_location("tests_fake_arcpy_module", _FAKE_ARCPY_PATH)
fake_arcpy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fake_arcpy)  # type: ignore[union-attr]


def test_validate_identifier_accepts_simple_names():
    assert worker.validate_identifier("management", "toolbox") == "management"
    assert worker.validate_identifier("CreateFeatureclass", "tool_name") == "CreateFeatureclass"


@pytest.mark.parametrize(
    "bad_value",
    ["__class__", "__globals__", "os.system", "a b", "", "1abc", None, "a.b.c"],
)
def test_validate_identifier_rejects_dangerous_names(bad_value):
    with pytest.raises(worker.ArcpyDispatchError):
        worker.validate_identifier(bad_value, "toolbox")


def test_run_generic_tool_dispatches_to_fake_arcpy():
    # GetCount devuelve un objeto tipo arcpy.Result (con .getOutput()), no un
    # int pelado: coerce_result lo aplana a {"output_0": ..., "repr": ...}
    # para que sea serializable a JSON conservando la info util.
    result = worker.run_generic_tool(
        fake_arcpy,
        {
            "toolbox": "management",
            "tool_name": "GetCount",
            "params": {"in_rows": "roads"},
        },
    )
    assert result == {"output_0": 42, "repr": "Result<42>"}


def test_run_generic_tool_rejects_unknown_toolbox():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "__class__", "tool_name": "x", "params": {}}
        )


def test_run_generic_tool_rejects_missing_tool():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "management", "tool_name": "DoesNotExist", "params": {}}
        )


def test_run_generic_tool_wraps_arcpy_failures():
    with pytest.raises(worker.ArcpyExecutionError):
        worker.run_generic_tool(
            fake_arcpy, {"toolbox": "management", "tool_name": "Boom", "params": {}}
        )


def test_run_generic_tool_wraps_bad_kwargs_as_dispatch_error():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.run_generic_tool(
            fake_arcpy,
            {"toolbox": "management", "tool_name": "Copy", "params": {"unexpected_kw": 1}},
        )


def test_list_toolbox_members_top_level():
    result = worker.list_toolbox_members(fake_arcpy, {})
    assert "management" in result["toolboxes"]
    assert "analysis" in result["toolboxes"]
    assert "mp" in result["toolboxes"]


def test_list_toolbox_members_specific_toolbox():
    result = worker.list_toolbox_members(fake_arcpy, {"toolbox": "management"})
    assert result["toolbox"] == "management"
    assert "CreateFeatureclass" in result["members"]


def test_curated_create_feature_class():
    result = worker.curated_create_feature_class(
        fake_arcpy,
        {"out_path": "C:/gis/data.gdb/roads", "geometry_type": "POLYLINE"},
    )
    assert "roads" in result["output_0"]


def test_curated_buffer_and_clip_roundtrip():
    buffered = worker.curated_buffer_features(
        fake_arcpy,
        {"in_path": "roads.shp", "out_path": "roads_buf.shp", "distance": "50 Meters"},
    )
    assert buffered["output_0"] == "roads_buf.shp"

    clipped = worker.curated_clip_features(
        fake_arcpy,
        {"in_path": "roads.shp", "clip_path": "aoi.shp", "out_path": "clipped.shp"},
    )
    assert clipped["output_0"] == "clipped.shp"


def test_curated_list_map_layers():
    result = worker.curated_list_map_layers(fake_arcpy, {"project_path": "proj.aprx"})
    assert result["maps"][0]["map"] == "Map"
    layer_names = {layer["name"] for layer in result["maps"][0]["layers"]}
    assert layer_names == {"roads", "parcels"}


def test_curated_export_layout():
    result = worker.curated_export_layout(
        fake_arcpy,
        {
            "project_path": "proj.aprx",
            "layout_name": "Layout1",
            "out_path": "out.pdf",
            "out_format": "pdf",
        },
    )
    assert result == {"exported_to": "out.pdf", "format": "PDF"}


def test_curated_search_tools_encuentra_por_nombre_y_doc():
    result = worker.curated_search_tools(fake_arcpy, {"query": "buffer"})
    names = {(m["toolbox"], m["tool_name"]) for m in result["matches"]}
    assert ("analysis", "Buffer") in names


def test_curated_search_tools_exige_query():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_search_tools(fake_arcpy, {"query": "  "})


def test_curated_repair_data_sources_reporta_lo_que_sigue_roto():
    result = worker.curated_repair_data_sources(
        fake_arcpy, {"project_path": "p.aprx", "old_path": "C:/nada", "new_path": "C:/tampoco"}
    )
    assert result == {"still_broken": [{"map": "Map", "layer": "parcels"}], "repaired": False,
                      "changed": False, "saved": False}


def test_curated_repair_data_sources_repara_y_guarda():
    result = worker.curated_repair_data_sources(
        fake_arcpy, {"project_path": "p.aprx", "old_path": "C:/old", "new_path": "C:/new"}
    )
    assert result == {"still_broken": [], "repaired": True, "changed": True, "saved": True}


def test_search_tools_tolera_propiedad_que_lanza_y_cachea_indice(tmp_path):
    import types

    class _Boom(types.ModuleType):
        @property
        def Explota(self):  # noqa: N802
            raise RuntimeError("licencia")

    fake = types.ModuleType("fake_arcpy_boom")
    analysis = _Boom("analysis")
    analysis.Buffer = lambda: None
    analysis.Buffer.__doc__ = "Crea buffers."
    fake.analysis = analysis
    fake.GetInstallInfo = lambda: {"Version": "9.9"}
    first = worker.curated_search_tools(fake, {"query": "buffer"})
    assert [m["tool_name"] for m in first["matches"]] == ["Buffer"]
    cache = worker._index_cache_file(fake)
    assert cache is not None and cache.is_file()
    # segunda busqueda: sale del cache aunque el modulo ya no tenga la herramienta
    analysis.Buffer = None
    assert worker.curated_search_tools(fake, {"query": "buffer"})["total"] == 1


def test_list_toolbox_members_prefix_y_limit():
    result = worker.list_toolbox_members(fake_arcpy, {"toolbox": "management", "prefix": "c", "limit": 1})
    assert len(result["members"]) == 1 and result["total"] >= 1
    assert all(n.lower().startswith("c") for n in result["members"])


def test_curated_define_raster_projection():
    result = worker.curated_define_raster_projection(
        fake_arcpy, {"raster_path": "img.tif", "spatial_reference": "4326"}
    )
    assert result == {"raster_path": "img.tif", "spatial_reference": "4326"}


def test_curated_georeference_raster_exige_al_menos_3_puntos_pareados():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_georeference_raster(
            fake_arcpy,
            {
                "in_path": "a.tif", "out_path": "b.tif",
                "source_control_points": [[0, 0], [1, 1]],
                "target_control_points": [[0, 0], [1, 1]],
            },
        )


def test_curated_georeference_raster_llama_warp_y_define_projection_opcional():
    result = worker.curated_georeference_raster(
        fake_arcpy,
        {
            "in_path": "a.tif", "out_path": "b.tif",
            "source_control_points": [[0, 0], [10, 0], [0, 10]],
            "target_control_points": [[100, 200], [110, 200], [100, 210]],
            "spatial_reference": "32718",
        },
    )
    assert result == {"out_path": "b.tif"}


def test_curated_export_layout_rejects_unknown_format():
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_export_layout(
            fake_arcpy,
            {
                "project_path": "proj.aprx",
                "layout_name": "Layout1",
                "out_path": "out.xyz",
                "out_format": "XYZ",
            },
        )


def test_process_job_success_envelope():
    job = {
        "action": "run_generic_tool",
        "params": {"toolbox": "management", "tool_name": "GetCount", "params": {"in_rows": "x"}},
    }
    envelope = worker.process_job(fake_arcpy, job)
    assert envelope == {"ok": True, "result": {"output_0": 42, "repr": "Result<42>"}}


def test_process_job_unknown_action_envelope():
    envelope = worker.process_job(fake_arcpy, {"action": "does_not_exist"})
    assert envelope["ok"] is False
    assert envelope["error"]["type"] == "UnknownAction"


def test_process_job_never_raises_on_internal_error():
    # 'params' falta la clave requerida 'in_path' -> KeyError interno del handler,
    # debe volver como envelope de error, nunca como excepcion sin capturar.
    envelope = worker.process_job(
        fake_arcpy, {"action": "curated:copy_dataset", "params": {}}
    )
    assert envelope["ok"] is False
    assert envelope["error"]["type"] == "KeyError"


# ---------------------------------------------------------------- proyectos .aprx


class _Lyr:
    def __init__(self, name):
        self.name = name


class _MapObj:
    def __init__(self, name):
        self.name = name
        self.layers = []

    def addDataFromPath(self, path):
        lyr = _Lyr(Path(path).stem)
        self.layers.append(lyr)
        return lyr


class _Proj:
    saved = 0

    def __init__(self, path):
        self.path = path
        self._maps = [_MapObj("Map")]

    def listMaps(self, name=None):
        return [m for m in self._maps if name in (None, m.name)]

    def createMap(self, name):
        self._maps.append(_MapObj(name))
        return self._maps[-1]

    def save(self):
        _Proj.saved += 1


class _Mp:
    ArcGISProject = _Proj


class _Mgmt:
    lasd: list = []

    @staticmethod
    def CreateFileGDB(folder, name):
        (Path(folder) / name).mkdir()

    @staticmethod
    def CreateLasDataset(src, dst):
        _Mgmt.lasd.append((src, dst))
        Path(dst).write_text("lasd")


class _FakeProArcpy:
    mp = _Mp
    management = _Mgmt

    @staticmethod
    def GetInstallInfo():
        return {"InstallDir": str(_BLANK_ROOT)}


_BLANK_ROOT = None


def test_add_layers_crea_proyecto_anade_capas_y_convierte_las(tmp_path, monkeypatch):
    global _BLANK_ROOT
    root = tmp_path / "Pro"
    blank = root / "Resources" / "ArcToolBox" / "Services" / "routingservices" / "data" / "Blank.aprx"
    blank.parent.mkdir(parents=True)
    blank.write_text("aprx")
    _BLANK_ROOT = root
    (tmp_path / "zona.shp").write_text("s")
    (tmp_path / "nube.las").write_text("l")
    proj = tmp_path / "out" / "AtlasGeoAI.aprx"
    res = worker.curated_add_layers_to_project(_FakeProArcpy, {
        "project_path": str(proj), "layer_names": ["Zona"],
        "data_paths": [str(tmp_path / "zona.shp"), str(tmp_path / "nube.las"), str(tmp_path / "falta.shp")],
    })
    assert res["created_project"] is True and proj.is_file() and (tmp_path / "out" / "AtlasGeoAI.gdb").is_dir()
    assert [a["layer"] for a in res["added"]] == ["Zona", "nube"]
    assert res["errors"][0]["data"].endswith("falta.shp")
    assert _Mgmt.lasd and _Mgmt.lasd[0][1].endswith("nube.lasd")


def test_add_layers_errores_de_entrada(tmp_path):
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_add_layers_to_project(_FakeProArcpy, {"project_path": str(tmp_path / "p.aprx"), "data_paths": []})
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_add_layers_to_project(_FakeProArcpy, {"project_path": str(tmp_path / "p.txt"), "data_paths": ["x"]})
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_add_layers_to_project(
            _FakeProArcpy, {"project_path": str(tmp_path / "no.aprx"), "data_paths": ["x"], "create_project": False})


# ---------------------------------------------------------------- contenedores (.gpkg/.gdb)

_BS = chr(92)


class _DaWalk:
    def __init__(self, layers):
        self._layers = layers

    def Walk(self, container, datatype=None):
        yield container, [], list(self._layers)


class _FakeGpkgArcpy:
    def __init__(self, tmp_path, layers=("main.zona_a", "main.puntos_b")):
        self.container = str(tmp_path / "datos.gpkg")
        Path(self.container).write_text("gpkg")
        self.da = _DaWalk(layers)

    @staticmethod
    def Exists(path):
        return False


def test_split_container():
    assert worker._split_container(_BS.join(["C:", "d", "a.gpkg", "capa"])) == (_BS.join(["C:", "d", "a.gpkg"]), "capa")
    assert worker._split_container("C:/d/a.gdb/ds/fc") == (_BS.join(["C:", "d", "a.gdb"]), _BS.join(["ds", "fc"]))
    assert worker._split_container(_BS.join(["C:", "d", "a.gpkg"])) == (_BS.join(["C:", "d", "a.gpkg"]), "")
    assert worker._split_container(_BS.join(["C:", "d", "zona.shp"])) is None


def test_resolve_capa_de_gpkg_usa_la_ruta_de_catalogo_con_main(tmp_path):
    arc = _FakeGpkgArcpy(tmp_path)
    out = worker.resolve_dataset_paths(arc, [arc.container + _BS + "zona_a", arc.container + _BS + "MAIN.PUNTOS_B", arc.container + _BS + "nada"])
    assert [r["path"] for r in out["resolved"]] == [arc.container + _BS + "main.zona_a", arc.container + _BS + "main.puntos_b"]
    assert "Disponibles" in out["errors"][0]["error"] and "main.zona_a" in out["errors"][0]["error"]


def test_resolve_contenedor_entero_expande_todas_sus_capas_y_valida_planos(tmp_path):
    arc = _FakeGpkgArcpy(tmp_path)
    shp = tmp_path / "a.shp"
    shp.write_text("s")
    out = worker.resolve_dataset_paths(arc, [arc.container, str(shp), str(tmp_path / "falta.shp"), str(tmp_path / "otro.gpkg")])
    assert len(out["resolved"]) == 3 and {r["input"] for r in out["resolved"]} == {arc.container, str(shp)}
    assert [e["data"] for e in out["errors"]] == [str(tmp_path / "falta.shp"), str(tmp_path / "otro.gpkg")]
    assert "contenedor" in out["errors"][1]["error"]


# ---------------------------------------------------------------- Tanda B: toolboxes, extensiones y mensajes
import os as _os
import types as _types


def _fresh_arcpy(**attrs):
    """Modulo arcpy falso con CheckOut/CheckIn y GetMessages registrados."""
    log: list = []
    arcpy = _types.ModuleType("fake_arcpy_b")
    arcpy.CheckOutExtension = lambda n: log.append(("out", n)) or "CheckedOut"
    arcpy.CheckInExtension = lambda n: log.append(("in", n)) or "CheckedIn"
    arcpy.GetMessages = lambda severity=None: "solo errores" if severity == 2 else "todo ok"
    mgmt = _types.ModuleType("arcpy.management")

    def Buffer(in_features):
        return "listo"

    def Boom():
        raise RuntimeError("fallo simulado")

    mgmt.Buffer, mgmt.Boom = Buffer, Boom
    mgmt.os = _os                       # reexportado
    mgmt.getcwd = _os.getcwd            # funcion de la stdlib reexportada
    arcpy.management = mgmt
    arcpy.sa = _types.ModuleType("arcpy.sa")
    arcpy.sa.Slope = lambda in_raster: "pendiente"
    arcpy.os = _os
    for k, v in attrs.items():
        setattr(arcpy, k, v)
    return arcpy, log


def test_toolbox_reexportado_de_la_stdlib_se_rechaza():
    arcpy, _ = _fresh_arcpy()
    with pytest.raises(worker.ArcpyDispatchError, match="no es un toolbox"):
        worker.run_generic_tool(arcpy, {"toolbox": "os", "tool_name": "getcwd", "params": {}})


def test_tool_reexportada_de_la_stdlib_se_rechaza():
    arcpy, _ = _fresh_arcpy()
    for bad in ("os", "getcwd"):
        with pytest.raises(worker.ArcpyDispatchError):
            worker.run_generic_tool(arcpy, {"toolbox": "management", "tool_name": bad, "params": {}})


def test_resultado_incluye_mensajes_de_arcpy():
    arcpy, _ = _fresh_arcpy()
    out = worker.run_generic_tool(arcpy, {"toolbox": "management", "tool_name": "Buffer",
                                          "params": {"in_features": "a"}})
    assert out == {"result": "listo", "messages": "todo ok"}


def test_extension_se_deduce_del_toolbox_y_se_devuelve():
    arcpy, log = _fresh_arcpy()
    worker.run_generic_tool(arcpy, {"toolbox": "sa", "tool_name": "Slope", "params": {"in_raster": "dem"}})
    assert log == [("out", "Spatial"), ("in", "Spatial")]


def test_extension_explicita_se_devuelve_aunque_la_tool_falle():
    arcpy, log = _fresh_arcpy()
    with pytest.raises(worker.ArcpyExecutionError) as exc:
        worker.run_generic_tool(arcpy, {"toolbox": "management", "tool_name": "Boom", "params": {},
                                        "extensions": ["Spatial", "3D"]})
    assert "GetMessages(2): solo errores" in str(exc.value)
    assert log == [("out", "Spatial"), ("out", "3D"), ("in", "Spatial"), ("in", "3D")]


def test_extension_no_disponible_falla_y_no_ejecuta():
    arcpy, log = _fresh_arcpy(CheckOutExtension=lambda n: "NotLicensed")
    with pytest.raises(worker.ArcpyExecutionError, match="NotLicensed"):
        worker.run_generic_tool(arcpy, {"toolbox": "sa", "tool_name": "Slope", "params": {"in_raster": "x"}})


# ---------------------------------------------------------------- export_layers_to_gpkg

def _arcpy_gpkg(calls):
    from types import SimpleNamespace

    def export(src, dst):
        if "malo" in src:
            raise RuntimeError("fallo de arcpy")
        calls.append(("export", src, dst))

    return SimpleNamespace(
        management=SimpleNamespace(
            CreateSQLiteDatabase=lambda path, kind: calls.append(("create", path, kind)),
            Delete=lambda path: calls.append(("delete", path)),
        ),
        conversion=SimpleNamespace(ExportFeatures=export),
    )


def test_export_layers_to_gpkg_crea_un_gpkg_y_escribe_cada_capa(tmp_path):
    calls = []
    gpkg = str(tmp_path / "salida" / "final.gpkg")
    res = worker.curated_export_layers_to_gpkg(
        _arcpy_gpkg(calls),
        {"gpkg_path": gpkg, "items": [{"path": r"memory\ndwi", "name": "NDWI 2026"}, {"path": "C:/x/nbr.shp", "name": ""}]},
    )
    assert res["status"] == "ok" and res["layers"] == ["NDWI_2026", "nbr"]
    assert calls[0] == ("create", gpkg, "GEOPACKAGE")
    # sin prefijo ``main.``: con el, la 2.a capa anadida a un GPKG existente falla (ERROR 000210)
    assert calls[1] == ("export", r"memory\ndwi", gpkg + r"\NDWI_2026")


def test_export_layers_to_gpkg_una_capa_mala_no_tumba_las_demas(tmp_path):
    res = worker.curated_export_layers_to_gpkg(
        _arcpy_gpkg([]), {"gpkg_path": str(tmp_path / "a.gpkg"), "items": [{"path": "malo", "name": "x"}, {"path": "bien", "name": "y"}]}
    )
    assert res["status"] == "parcial" and res["layers"] == ["y"] and res["errors"][0]["item"] == "x"
    assert worker._gpkg_layer_name("1 capa-ñ") == "c_1_capa"


# ---------------------------------------------------------------- Raster temporal de arcpy.sa y copy entre workspaces

class _LazyRaster:
    """Imita ``arcpy.Raster`` de algebra de mapas: tiene ``save`` y no es un ``Result`` (sin ``getOutput``)."""

    def __init__(self):
        self.saved = None

    def save(self, path):
        self.saved = path


def test_sa_raster_temporal_se_guarda_en_out_raster_antes_de_devolver_la_licencia():
    lazy = _LazyRaster()
    arcpy, log = _fresh_arcpy()
    arcpy.sa.Slope = lambda in_raster: lazy
    out = worker.run_generic_tool(arcpy, {"toolbox": "sa", "tool_name": "Slope",
                                          "params": {"in_raster": "dem", "out_raster": "C:/w/pend.tif"}})
    assert lazy.saved == "C:/w/pend.tif"
    assert out["out_raster"] == "C:/w/pend.tif"
    assert log == [("out", "Spatial"), ("in", "Spatial")]


def test_sa_raster_temporal_sin_out_raster_da_error_claro_y_devuelve_la_licencia():
    arcpy, log = _fresh_arcpy()
    arcpy.sa.Slope = lambda in_raster: _LazyRaster()
    with pytest.raises(worker.ArcpyExecutionError, match="out_raster"):
        worker.run_generic_tool(arcpy, {"toolbox": "sa", "tool_name": "Slope", "params": {"in_raster": "dem"}})
    assert log == [("out", "Spatial"), ("in", "Spatial")]


def test_copy_dataset_cae_a_conversion_si_copy_no_cruza_workspaces():
    from types import SimpleNamespace

    calls = []

    def copy(in_data, out_data):
        raise RuntimeError("ERROR 000979: Cannot copy between different workspaces")

    arc = SimpleNamespace(
        management=SimpleNamespace(Copy=copy),
        conversion=SimpleNamespace(ExportFeatures=lambda s, d: calls.append(("fc", s, d)) or "listo"),
        Describe=lambda p: SimpleNamespace(dataType="FeatureClass"),
    )
    # por defecto NO convierte: el error orienta a db_migrate / QGIS y a convert=true
    with pytest.raises(worker.ArcpyExecutionError, match="db_migrate"):
        worker.curated_copy_dataset(arc, {"in_path": "a.gpkg/main.t", "out_path": "b.gdb/t"})
    assert calls == []
    assert worker.curated_copy_dataset(
        arc, {"in_path": "a.gpkg/main.t", "out_path": "b.gdb/t", "convert": True}) == "listo"
    assert calls == [("fc", "a.gpkg/main.t", "b.gdb/t")]


def test_copy_dataset_no_enmascara_otros_errores_de_copy():
    from types import SimpleNamespace

    def copy(in_data, out_data):
        raise RuntimeError("ERROR 000732: no existe")

    arc = SimpleNamespace(management=SimpleNamespace(Copy=copy))
    with pytest.raises(RuntimeError, match="000732"):
        worker.curated_copy_dataset(arc, {"in_path": "a", "out_path": "b"})


def test_buffer_crea_el_gpkg_de_destino_si_no_existe(tmp_path):
    from types import SimpleNamespace

    calls = []
    gpkg = str(tmp_path / "nuevo" / "salida.gpkg")
    arc = SimpleNamespace(
        management=SimpleNamespace(CreateSQLiteDatabase=lambda p, t: calls.append(("create", p, t))),
        analysis=SimpleNamespace(Buffer=lambda **k: calls.append(("buffer", k["out_feature_class"])) or "ok"),
    )
    worker.curated_buffer_features(arc, {"in_path": "a", "out_path": gpkg + "/buf", "distance": "1 Meters"})
    assert calls[0] == ("create", gpkg, "GEOPACKAGE") and calls[1][0] == "buffer"
    # si el .gpkg ya existe no se vuelve a crear
    calls.clear()
    open(gpkg, "wb").close()
    worker.curated_buffer_features(arc, {"in_path": "a", "out_path": gpkg + "/buf", "distance": "1 Meters"})
    assert [c[0] for c in calls] == ["buffer"]


def test_errores_de_escritura_a_shapefile_traen_pista_de_formato(tmp_path):
    from types import SimpleNamespace

    def buffer(**k):
        raise RuntimeError("ERROR 010672: The output workspace does not support database fields containing 64 bit integer values.")

    arc = SimpleNamespace(analysis=SimpleNamespace(Buffer=buffer))
    with pytest.raises(worker.ArcpyExecutionError, match=r"\.gdb.*\.gpkg"):
        worker.curated_buffer_features(arc, {"in_path": "a", "out_path": str(tmp_path / "x.shp"), "distance": "1 Meters"})


def test_worker_de_un_solo_job_no_llama_a_check_in(monkeypatch):
    """CheckInExtension mata el proceso (0xC0000005) en Pro 3.3: en el subprocess la licencia se libera al salir."""
    arcpy, log = _fresh_arcpy()
    monkeypatch.setattr(worker, "_ONE_SHOT_PROCESS", True)
    worker.run_generic_tool(arcpy, {"toolbox": "sa", "tool_name": "Slope", "params": {"in_raster": "dem"}})
    assert log == [("out", "Spatial")]


DOC_BUFFER = """Buffer_analysis(in_features, out_feature_class, buffer_distance_or_field, {line_side})

        Creates buffer polygons around input features to a specified
        distance.

     INPUTS:
      in_features (Feature Layer):
          The input point, line, or polygon features to be buffered.
      buffer_distance_or_field (Linear Unit / Field):
          The distance around the input features. Units (Meters):
          as a linear unit.
      line_side {String}:
          Specifies the sides of the input features.

     OUTPUTS:
      out_feature_class (Feature Class):
          The feature class containing the output buffers."""


def test_detalle_de_una_herramienta_desde_su_documentacion():
    """Formato real de arcpy: obligatorios entre parentesis, opcionales entre llaves, texto mas indentado."""
    from types import SimpleNamespace

    def Buffer(**kwargs):
        return None

    Buffer.__doc__ = DOC_BUFFER
    Buffer.__module__ = "arcpy.analysis"
    arcpy = SimpleNamespace(analysis=SimpleNamespace(Buffer=Buffer, __name__="arcpy.analysis"))
    out = worker.curated_tool_details(arcpy, {"toolbox": "analysis", "tool_name": "Buffer"})
    assert out["usage"].startswith("Buffer_analysis(") and out["name"] == "analysis.Buffer"
    assert out["description"] == "Creates buffer polygons around input features to a specified distance."
    params = {p["name"]: p for p in out["parameters"]}
    assert list(params) == ["in_features", "buffer_distance_or_field", "line_side", "out_feature_class"]
    assert params["line_side"]["required"] is False and params["out_feature_class"]["direction"] == "OUTPUT"
    assert params["in_features"]["description"].startswith("The input point")
    with pytest.raises(worker.ArcpyDispatchError):
        worker.curated_tool_details(arcpy, {"toolbox": "analysis", "tool_name": "__class__"})
