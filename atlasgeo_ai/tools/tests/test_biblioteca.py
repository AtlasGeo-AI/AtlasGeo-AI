# ==============================================================================
# SCRIPT_ID: biblioteca_tests
# DESCRIPTION: Biblioteca global y registro de Workflows: alias + sistema de coordenadas obligatorio, escaneo con
#   CRS/bbox/resolucion, exclusion (BDs, vectores, proyectos y workflows NO van en la Biblioteca), archivos en
#   otro CRS, fotos con GPS y grupos de fotos, alcance (no se mezcla con workspaces), busqueda por tipo/texto/AOI,
#   resolucion workspace-primero, workflows independientes (pasos, version al editar), tools, CLI y WebUI.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de tools/biblioteca.py, tools/workflows.py y sus integraciones"}
# DEPENDENCIES: [pytest, rasterio, pillow]
# EPSG_TARGET: 32718 (datos de prueba) / 4326 (busqueda)
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from atlasgeo_ai.tools import biblioteca, config_store, resources, workflows

BATCH = ('<?xml version="1.0" encoding="UTF-8"?>\n<batchjobs version="2.2.1" save_project="true">\n'
         '  <job name="AlignPhotos" target="all"><mask_tiepoints>false</mask_tiepoints></job>\n'
         '  <job name="BuildDem" target="all"/>\n</batchjobs>\n')


@pytest.fixture()
def perfil(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    return tmp_path


def _dem(path: Path, crs: str = "EPSG:32718") -> None:
    """DEM 10x10 de 1 m (por defecto en UTM 18S, cerca de Oxapampa, Peru)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=10, height=10, count=1, dtype="float32", crs=crs,
                       transform=from_origin(459000, 8826500, 1.0, 1.0)) as dst:
        dst.write(np.full((1, 10, 10), 3400.0, dtype="float32"))


@pytest.fixture()
def oxapampa(perfil):
    root = perfil / "datos" / "Oxapampa"
    _dem(root / "dem" / "dem_oxapampa.tif")
    (root / "limites").mkdir(parents=True)
    (root / "limites" / "distritos.geojson").write_text('{"type": "FeatureCollection", "features": []}',
                                                       encoding="utf-8")
    (root / "base.gpkg").write_bytes(b"SQLite format 3\x00")
    (root / "mapa.qgz").write_bytes(b"PK")
    (root / "flujo_dron.xml").write_text(BATCH, encoding="utf-8")
    (root / "config.xml").write_text("<config/>", encoding="utf-8")
    (root / "informe.pdf").write_bytes(b"%PDF")
    (root / "ndvi.py").write_text("print(1)", encoding="utf-8")
    (root / "vuelo.files" / "0").mkdir(parents=True)
    _dem(root / "vuelo.files" / "0" / "tile-0-0.tif")
    return root


def test_crs_obligatorio_4326_o_utm():
    assert biblioteca.parse_crs("EPSG:4326")["epsg"] == 4326
    assert biblioteca.parse_crs("wgs84")["crs"] == "EPSG:4326"
    assert biblioteca.parse_crs("18S") == {"crs": "EPSG:32718", "epsg": 32718, "utm_zone": "18S",
                                           "etiqueta": "WGS 84 / UTM zone 18S"}
    assert biblioteca.parse_crs("EPSG:32617")["utm_zone"] == "17N"
    for bad in ("", "3857", "zona 99"):
        with pytest.raises(ValueError):
            biblioteca.parse_crs(bad)


def test_registrar_escanea_y_excluye_lo_que_va_en_otras_secciones(oxapampa):
    res = biblioteca.add("Oxapampa", str(oxapampa), "18S")
    assert res["estado"] == "ok" and res["crs"] == "EPSG:32718", res
    assert set(res["omitidos"]) == {"bases_datos", "vectores", "proyectos", "workflows"}
    cat = biblioteca.catalog("Oxapampa")["catalog"]
    assert not {"bases_datos_espaciales", "vectores", "proyectos_qgis", "workflows"} & set(cat)
    dem = cat["rasters"][0]
    assert dem["subtipo"] == "elevacion" and dem["crs"] == "EPSG:32718" and dem["res"] == [1.0, 1.0]
    assert "crs_distinto" not in dem and dem["pixeles"] == [10, 10] and dem["size"] > 0
    assert -75.38 < dem["bbox_wgs84"][0] < -75.36 and -10.62 < dem["bbox_wgs84"][1] < -10.60
    assert [e["path"] for e in cat["otros"]] == ["config.xml"]        # un .xml cualquiera SI queda
    assert [e["path"] for e in cat["scripts"]] == ["ndvi.py"] and [e["path"] for e in cat["documentos"]] == ["informe.pdf"]
    assert all("vuelo.files" not in e["path"] for items in cat.values() for e in items)


def test_archivos_en_otro_crs_se_marcan(oxapampa):
    _dem(oxapampa / "dem" / "dem_32717.tif", crs="EPSG:32717")
    res = biblioteca.add("Oxapampa", str(oxapampa), "18S")
    assert "1 archivo" in res["aviso"]
    rasters = {e["path"]: e for e in biblioteca.catalog("Oxapampa")["catalog"]["rasters"]}
    assert rasters[str(Path("dem") / "dem_32717.tif")]["crs_distinto"] is True
    assert biblioteca.listing()[0]["crs_distintos"] == 1


def _xmp_dji(pitch: float, rtk: int, banda: str | None = None) -> bytes:
    banda_xml = f' Camera:BandName="{banda}" Camera:CentralWavelength="840" Camera:Irradiance="1.21"' if banda else ""
    return (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            f'<rdf:Description xmlns:drone-dji="http://www.dji.com/drone-dji/1.0/" xmlns:Camera="x"'
            f' drone-dji:RelativeAltitude="+45.20" drone-dji:GimbalPitchDegree="{pitch}"'
            f' drone-dji:GimbalYawDegree="12.5" drone-dji:GimbalRollDegree="0.0" drone-dji:RtkFlag="{rtk}"'
            f' drone-dji:RtkStdLon="0.012" drone-dji:RtkStdLat="0.010" drone-dji:RtkStdHgt="0.025"'
            f' drone-dji:FlightXSpeed="3.0" drone-dji:FlightYSpeed="4.0" drone-dji:FlightZSpeed="0.0"{banda_xml}/>'
            f"</rdf:RDF></x:xmpmeta>").encode()


def _foto_gps(path: Path, lon: float, lat: float, make: str = "DJI", xmp: bytes | None = None) -> None:
    from PIL import Image
    from PIL.TiffImagePlugin import IFDRational

    def dms(v: float) -> tuple:
        v = abs(v)
        d, m = int(v), int((v - int(v)) * 60)
        return IFDRational(d, 1), IFDRational(m, 1), IFDRational(round((v - d - m / 60) * 36000000), 10000)

    exif = Image.Exif()
    exif[271], exif[272] = make, "FC6310"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2], gps[3], gps[4] = "S", dms(lat), "W", dms(lon)
    gps[5], gps[6] = 0, IFDRational(345000, 100)
    path.parent.mkdir(parents=True, exist_ok=True)
    extra = {"xmp": xmp} if xmp else {}
    Image.new("RGB", (40, 30), (80, 120, 60)).save(path, exif=exif, **extra)


def test_xmp_de_dron_rtk_gimbal_y_multiespectral(perfil):
    root = perfil / "datos" / "Vuelo RTK"
    for i, pitch in enumerate((-90.0, -89.9, -45.0)):
        _foto_gps(root / "fotos" / f"DJI_{i}.JPG", -75.372 - i * 0.0001, -10.616, xmp=_xmp_dji(pitch, 50))
    for i, band in enumerate(("NIR", "Red")):
        _foto_gps(root / "fotos" / f"MS_{i}.JPG", -75.372, -10.6161, xmp=_xmp_dji(-90.0, 34, banda=band))
    biblioteca.add("Vuelo RTK", str(root), "EPSG:4326")
    cat = biblioteca.catalog("Vuelo RTK")["catalog"]
    foto = next(e for e in cat["imagenes"] if e["path"].endswith("DJI_2.JPG"))
    assert foto["altitud_relativa_m"] == 45.2 and foto["nadir"] is False and foto["gimbal"]["pitch"] == -45.0
    assert foto["rtk"] == {"estado": "fijo", "std_m": [0.012, 0.01, 0.025]} and foto["velocidad_ms"] == 5.0
    ms = next(e for e in cat["imagenes"] if e["path"].endswith("MS_0.JPG"))
    assert ms["banda"] == "NIR" and ms["longitud_onda_nm"] == 840.0 and ms["sensor_sol"] is True
    vuelo = cat["grupos_fotos"][0]
    assert vuelo["oblicuas"] == 1 and vuelo["rtk"] == {"fijo": 3, "flotante": 2}
    assert vuelo["bandas"] == ["NIR", "Red"] and vuelo["multiespectral"] is True and vuelo["sensor_sol"] is True
    assert vuelo["altitud_relativa_m"] == [45.2, 45.2]


def test_fotos_con_gps_se_ubican_y_se_agrupan_por_vuelo(perfil):
    from PIL import Image

    root = perfil / "datos" / "Vuelos"
    for i in range(4):
        _foto_gps(root / "vuelo_1" / f"DJI_{i:04d}.JPG", -75.372 - i * 0.0001, -10.616)
    _foto_gps(root / "celular" / "IMG_1.jpg", -75.0, -10.0, make="Xiaomi")
    (root / "sin_gps").mkdir()
    Image.new("RGB", (10, 10)).save(root / "sin_gps" / "plano.jpg")
    biblioteca.add("Vuelos", str(root), "EPSG:4326")
    cat = biblioteca.catalog("Vuelos")["catalog"]
    foto = next(e for e in cat["imagenes"] if e["path"].endswith("DJI_0000.JPG"))
    assert foto["subtipo"] == "foto_gps" and foto["gps"] == [-75.372, -10.616, 3450.0], foto
    assert foto["camara"] == "DJI FC6310"
    assert "subtipo" not in next(e for e in cat["imagenes"] if e["path"].endswith("plano.jpg"))
    assert len(cat["grupos_fotos"]) == 1                      # 1 foto de celular no forma grupo (minimo 3)
    vuelo = cat["grupos_fotos"][0]
    assert vuelo["fotos"] == 4 and vuelo["dron"] is True and vuelo["altitud_m"] == [3450.0, 3450.0]
    aoi = [-75.375, -10.62, -75.37, -10.61]
    assert biblioteca.find(tipo="grupo_fotos", bbox=aoi)["total"] == 1
    assert biblioteca.find(tipo="foto_gps", bbox=aoi)["total"] == 4


def test_buscar_por_tipo_texto_y_aoi(oxapampa):
    biblioteca.add("Oxapampa", str(oxapampa), "18S")
    assert biblioteca.find(tipo="elevacion")["total"] == 1
    assert biblioteca.find(texto="informe")["total"] == 1
    assert biblioteca.find(bbox=[-75.38, -10.62, -75.36, -10.60])["total"] == 1
    assert biblioteca.find(bbox=[10, 10, 11, 11])["total"] == 0
    assert "error" in biblioteca.find(bbox=[1, 1, 0, 0])
    assert biblioteca.find(carpeta="Otra")["total"] == 0


def test_alcances_y_validaciones(perfil, oxapampa):
    ws = perfil / "proyecto"
    ws.mkdir()
    resources.add_workspace("Proyecto", str(ws))
    (ws / "sub").mkdir()
    assert "dentro del workspace" in biblioteca.add("Sub", str(ws / "sub"), "18S")["error"]
    assert "contiene el workspace" in biblioteca.add("Todo", str(perfil), "18S")["error"]
    assert "sistema de coordenadas" in biblioteca.add("SinCrs", str(oxapampa), "")["error"]
    biblioteca.add("Oxapampa", str(oxapampa), "18S")
    assert biblioteca.add("Oxapampa", str(oxapampa), "18S")["estado"] == "duplicado"
    assert "Se superpone" in biblioteca.add("Dem", str(oxapampa / "dem"), "18S")["error"]
    assert biblioteca.add("", str(oxapampa), "18S")["estado"] == "invalida"
    assert biblioteca.add("Nada", str(perfil / "no_existe"), "18S")["estado"] == "no_encontrado"


def test_quitar_no_borra_archivos_y_rescan(oxapampa, tmp_path):
    biblioteca.add("Oxapampa", str(oxapampa), "18S")
    _dem(oxapampa / "dem" / "dsm_2026.tif")
    assert biblioteca.rescan("Oxapampa")["counts"]["rasters"] == 2
    oxapampa.rename(tmp_path / "movida")
    assert biblioteca.listing()[0]["conectada"] is False and biblioteca.rescan("Oxapampa")["estado"] == "no_encontrado"
    (tmp_path / "movida").rename(oxapampa)
    assert biblioteca.remove("Oxapampa")["estado"] == "ok"
    assert (oxapampa / "dem" / "dem_oxapampa.tif").is_file() and biblioteca.listing() == []
    assert biblioteca.remove("Oxapampa")["estado"] == "no_registrado"


def test_resolver_gana_el_workspace(perfil, oxapampa):
    biblioteca.add("Oxapampa", str(oxapampa), "18S")
    ws = perfil / "proyecto"
    _dem(ws / "dem_oxapampa.tif")
    resources.add_workspace("Proyecto", str(ws))
    assert biblioteca.resolve("dem_oxapampa", "Proyecto")["encontrado_en"] == "workspace"
    assert biblioteca.resolve("informe", "Proyecto")["encontrado_en"] == "biblioteca"
    assert biblioteca.resolve("nada_parecido", "Proyecto")["encontrado_en"] is None


# ---- Workflows (independientes de la Biblioteca) --------------------------------------------------------------
def test_workflow_se_registra_con_sus_pasos_y_se_relee_al_editarlo(perfil):
    xml = perfil / "recetas" / "dron_rgb.xml"
    xml.parent.mkdir()
    xml.write_text(BATCH, encoding="utf-8")
    res = workflows.add(str(xml))
    assert res == {"estado": "ok", "nombre": "dron_rgb", "software": "metashape",
                   "pasos": ["AlignPhotos", "BuildDem"], "path": str(xml.resolve())}
    info = workflows.info("dron_rgb")
    assert info["pasos"][0]["params"] == {"mask_tiepoints": "false"} and info["version_software"] == "2.2.1"
    assert workflows.add(str(xml), "otro")["estado"] == "duplicado"          # mismo archivo
    xml.write_text(BATCH.replace('<job name="BuildDem" target="all"/>',
                                 '<job name="BuildDem" target="all"/>\n  <job name="BuildOrthomosaic" target="all"/>'),
                   encoding="utf-8")
    item = workflows.listing()[0]
    assert item["estado"] == "actualizado" and item["version"] == 2 and item["pasos"][-1] == "BuildOrthomosaic"
    assert workflows.listing()[0]["estado"] == "ok"
    xml.unlink()
    assert workflows.listing()[0]["estado"] == "no_encontrado"
    assert workflows.remove("dron_rgb")["estado"] == "ok" and workflows.listing() == []


def test_workflow_rechaza_archivos_que_no_son_recetas(perfil):
    cualquiera = perfil / "config.xml"
    cualquiera.write_text("<config/>", encoding="utf-8")
    assert workflows.add(str(cualquiera))["estado"] == "invalida"
    assert workflows.add(str(perfil / "no.xml"))["estado"] == "no_encontrado"
    model = perfil / "modelo.model3"
    model.write_text("<model/>", encoding="utf-8")
    assert workflows.add(str(model))["estado"] == "invalida"                 # .model3 sin un modelo de QGIS dentro
    model.write_text('<!DOCTYPE model>\n<Option type="Map"/>', encoding="utf-8")
    assert workflows.add(str(model))["software"] == "qgis"


# ---- Integraciones ---------------------------------------------------------------------------------------------
def test_tools_del_gateway(perfil, oxapampa):
    from atlasgeo_ai.gateway import local_tools, workspace_gate

    biblioteca.add("Oxapampa", str(oxapampa), "18S")
    workflows.add(str(oxapampa / "flujo_dron.xml"), "Dron")

    def run(handler, args):
        res = asyncio.run(handler(args))
        return res, (json.loads(res["content"][0]["text"]) if not res["isError"] else None)

    _, lst = run(local_tools._handle_biblioteca_list, {})
    assert lst["carpetas"][0]["crs"] == "EPSG:32718"
    _, found = run(local_tools._handle_biblioteca_find, {"tipo": "elevacion"})
    assert found["total"] == 1 and Path(found["resultados"][0]["path"]).is_file()
    assert run(local_tools._handle_biblioteca_find, {"bbox": [2, 2, 1, 1]})[0]["isError"]
    _, wfs = run(local_tools._handle_workflow_list, {"software": "metashape"})
    assert wfs["workflows"][0]["pasos"] == ["AlignPhotos", "BuildDem"]
    _, wf = run(local_tools._handle_workflow_info, {"nombre": "Dron"})
    assert wf["software"] == "metashape"
    assert run(local_tools._handle_workflow_info, {"nombre": "Nada"})[0]["isError"]
    assert {"biblioteca_list", "biblioteca_find", "resolve_resource", "workflow_list",
            "workflow_info"} <= workspace_gate.ALLOWED_TOOLS


def test_cli_y_webui(perfil, oxapampa, capsys):
    from atlasgeo_ai.tools import console
    from atlasgeo_ai.views.cli.main import _run_command
    from atlasgeo_ai.views.cli.parser import build_parser
    from atlasgeo_ai.views.webui import registry

    def cli(*argv):
        args = build_parser().parse_args(list(argv))
        _run_command(argv[0], args)

    cli("biblioteca", "add", str(oxapampa), "--crs", "18S")
    cli("biblioteca", "list")
    cli("workflow", "add", str(oxapampa / "flujo_dron.xml"))
    cli("workflow", "show", "flujo_dron")
    out = capsys.readouterr().out
    assert "Oxapampa" in out and "EPSG:32718" in out and "AlignPhotos" in out
    state = console.state()
    html = registry.render("biblioteca", state)
    assert "Oxapampa" in html and 'name="crs"' in html and "EPSG:4326" in html and "descripcion" not in html
    assert 'data-catalog-src="biblioteca"' in html
    wf_html = registry.render("workflows", state)
    assert "flujo_dron" in wf_html and 'data-kind="add-workflow"' in wf_html and "Metashape" in wf_html and "paso" in wf_html
    for kind in ("add-biblioteca", "rescan-biblioteca", "remove-biblioteca", "add-workflow", "remove-workflow"):
        assert kind in console.HANDLERS and kind in console.TITLES


# ---- carpeta de scripts ----------------------------------------------------------------------------------------
def test_carpeta_de_scripts_se_elige_entre_las_registradas_y_se_suelta_al_quitarla(oxapampa, tmp_path):
    assert biblioteca.scripts_dir() is None
    assert biblioteca.set_scripts_folder("no_existe")["estado"] == "no_registrado"
    nombre = "Oxapampa"
    assert biblioteca.add(nombre, str(oxapampa), "18S")["estado"] == "ok"
    assert biblioteca.set_scripts_folder(nombre)["estado"] == "ok"
    assert biblioteca.scripts_dir() == Path(biblioteca.carpetas()[nombre]["path"])
    assert biblioteca.listing()[0]["carpeta_scripts"] is True
    biblioteca.remove(nombre)
    assert biblioteca.scripts_dir() is None and biblioteca.scripts_folder_name() is None


def test_sin_carpeta_de_scripts_no_se_guarda_y_se_explica(perfil):
    from atlasgeo_ai.tools import script_registry

    out = script_registry.persist_reusable("print(1)\n", "demo", "envi", "Imprime un numero", register=False)
    assert out["saved"] is False and "carpeta de scripts" in out["error"]
