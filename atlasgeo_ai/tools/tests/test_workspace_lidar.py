# ==============================================================================
# SCRIPT_ID: tools_workspace_lidar_tests
# DESCRIPTION: Tests de F7: el catalogo de workspaces reconoce nubes de puntos e
#   imagenes, inventario LiDAR para la WebUI, copia de archivos a un workspace
#   (CLI `workspace put`) con re-catalogo y conversion automatica de documentos,
#   y los jobs LiDAR que re-catalogan el workspace al producir un archivo nuevo.
#   Perfil y config del usuario redirigidos a tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de workspace/lidar_files/resources.put_files/console"}
# DEPENDENCIES: [pytest, laspy, numpy]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.gateway import workspace as ws_mod  # noqa: E402
from atlasgeo_ai.tools import config_store, console, ingest, resources  # noqa: E402
from atlasgeo_ai.tools.lidar_files import list_lidar_files  # noqa: E402


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(config_store, "CONFIG_PATH", tmp_path / "perfil" / "atlasgeo_config.json")
    root = tmp_path / "proyecto"
    root.mkdir()
    resources.add_workspace("demo", str(root))
    return root


def _las(path: Path) -> Path:
    np = pytest.importorskip("numpy")
    laspy = pytest.importorskip("laspy")
    xs, ys = np.meshgrid(np.arange(0.5, 20.0, 1.0), np.arange(0.5, 20.0, 1.0))
    header = laspy.LasHeader(point_format=3, version="1.2")
    header.scales = np.array([0.001, 0.001, 0.001])
    header.offsets = np.array([0.0, 0.0, 0.0])
    las = laspy.LasData(header)
    las.x, las.y, las.z = xs.ravel(), ys.ravel(), np.full(xs.size, 100.0)
    las.classification = np.full(xs.size, 2, dtype=np.uint8)
    las.write(str(path))
    return path


class _Job:
    def __init__(self):
        self.lines: list[tuple[str, str]] = []

    def emit(self, level, text):
        self.lines.append((level, text))


def test_scan_folder_reconoce_nubes_e_imagenes(tmp_path):
    (tmp_path / "vuelo.laz").write_bytes(b"x")
    (tmp_path / "otra.LAS").write_bytes(b"x")
    (tmp_path / "foto.JPG").write_bytes(b"x")
    (tmp_path / "mapa.tif").write_bytes(b"x")
    cat = ws_mod.scan_folder(tmp_path)
    assert {f["path"] for f in cat["nubes_puntos"]} == {"vuelo.laz", "otra.LAS"}
    assert [f["path"] for f in cat["imagenes"]] == ["foto.JPG"]
    assert [f["path"] for f in cat["rasters"]] == ["mapa.tif"]
    assert "nubes_puntos" in ws_mod.CATEGORY_ORDER and "imagenes" in ws_mod.CATEGORY_ORDER


def test_list_lidar_files_del_catalogo(profile):
    (profile / "sitio.laz").write_bytes(b"12345")
    (profile / "datos.csv").write_text("a", encoding="utf-8")
    resources.rescan_workspace("demo")
    files = list_lidar_files()
    assert [(f["workspace"], f["name"], f["size"]) for f in files] == [("demo", "sitio.laz", 5)]
    assert Path(files[0]["path"]).is_file()
    assert list_lidar_files("no_existe") == []


def test_list_lidar_files_tolera_catalogos_antiguos(profile, monkeypatch):
    """Catálogos previos a la categoría nubes_puntos guardaban los LAS en 'otros'."""
    monkeypatch.setattr(
        "atlasgeo_ai.gateway.workspace.get_catalog",
        lambda name: {"path": str(profile), "catalog": {"otros": [
            {"path": "viejo.las", "size": 9}, {"path": "notas.bin", "size": 1}]}},
    )
    assert [f["name"] for f in list_lidar_files("demo")] == ["viejo.las"]


def test_put_files_copia_recatalogo_y_no_sobrescribe(profile, tmp_path):
    src = tmp_path / "entrada"
    (src / "sub").mkdir(parents=True)
    (src / "sub" / "nube.las").write_bytes(b"1")
    (src / "capa.geojson").write_text("{}", encoding="utf-8")
    rep = resources.put_files("demo", [str(src), str(tmp_path / "no_existe.txt")], ingest=False)
    assert rep["estado"] == "ok" and rep["copiados"] == 2
    assert (profile / "entrada" / "sub" / "nube.las").is_file()
    assert any("no existe" in s for s in rep["omitidos"])
    assert rep["counts"].get("nubes_puntos") == 1 and rep["counts"].get("vectores") == 1

    again = resources.put_files("demo", [str(src)], ingest=False)
    assert again["copiados"] == 0 and len(again["omitidos"]) == 2
    forced = resources.put_files("demo", [str(src)], force=True, ingest=False)
    assert forced["copiados"] == 2


def test_put_files_convierte_documentos(profile, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest, "_default_converter", lambda p: "# Norma\n\nTexto de la norma técnica.")
    captured = {}

    def fake_ingest_many(paths, **kw):
        captured["paths"] = [Path(p).name for p in paths]
        return [{"ok": True, "file": Path(p).name, "destino": "docs"} for p in paths]

    monkeypatch.setattr("atlasgeo_ai.tools.ingest.ingest_many", fake_ingest_many)
    doc = tmp_path / "norma.docx"
    doc.write_bytes(b"x")
    rep = resources.put_files("demo", [str(doc)])
    assert captured["paths"] == ["norma.docx"] and rep["ingested"][0]["destino"] == "docs"


def test_put_files_workspace_inexistente(profile):
    assert resources.put_files("nada", ["x"])["estado"] == "no_registrado"


def test_job_lidar_recorta_y_recatalogo_el_workspace(profile):
    las = _las(profile / "nube.las")
    resources.rescan_workspace("demo")
    job = _Job()
    asyncio.run(console.h_lidar_clip_points(job, {"path": str(las), "bbox": "0,0,10,10"}))
    assert (profile / "nube_clip.las").is_file()
    names = {f["path"] for f in ws_mod.get_catalog("demo")["catalog"]["nubes_puntos"]}
    assert names == {"nube.las", "nube_clip.las"}                      # re-catalogado solo
    assert any("re-catalogado" in t for _, t in job.lines)


def test_job_lidar_chm_genera_producto_en_el_workspace(profile):
    pytest.importorskip("rasterio")
    las = _las(profile / "nube.las")
    job = _Job()
    asyncio.run(console.h_lidar_chm(job, {"path": str(las), "resolution": "2"}))
    assert (profile / "nube_chm.tif").is_file()
    rasters = {f["path"] for f in ws_mod.get_catalog("demo")["catalog"]["rasters"]}
    assert "nube_chm.tif" in rasters


def test_job_lidar_rechaza_rutas_fuera_de_workspaces(profile, tmp_path):
    fuera = _las(tmp_path / "fuera.las")
    with pytest.raises(SystemExit, match="fuera de workspaces"):
        asyncio.run(console.h_lidar_clip_points(_Job(), {"path": str(fuera), "bbox": "0,0,1,1"}))
    with pytest.raises(SystemExit, match="bbox inválido"):
        asyncio.run(console.h_lidar_clip_points(_Job(), {"path": str(profile / "x.las"), "bbox": "a,b"}))


def test_vista_lidar_lista_nubes_y_ofrece_subida(profile):
    (profile / "sitio.laz").write_bytes(b"12345")
    resources.rescan_workspace("demo")
    from atlasgeo_ai.views.webui import registry
    from atlasgeo_ai.views.webui import views as _v  # noqa: F401

    html = registry.render("lidar", {"workspaces": [{"name": "demo"}], "active_workspaces": ["demo"],
                                     "active_workspace": "demo"})
    assert "sitio.laz" in html and 'id="lidar-select"' in html and "id='drop-workspace'" in html
    assert 'id="lidar-upload-btn"' in html or "id='lidar-upload-btn'" in html
    assert "data-lidar-job='lidar-chm'" in html and "data-kind=\"lidar-clip-points\"" in html
    vacio = registry.render("lidar", {"workspaces": [], "active_workspaces": [], "active_workspace": ""})
    assert "Ningún workspace activo" in vacio and "lidar-upload-btn" not in vacio


def test_vista_lidar_solo_muestra_workspaces_activos(profile, tmp_path):
    """Con dos workspaces y uno solo activo, solo aparece ese y solo sus nubes."""
    otro = tmp_path / "otro"
    otro.mkdir()
    resources.add_workspace("otro", str(otro))
    (profile / "mia.laz").write_bytes(b"1")
    (otro / "ajena.laz").write_bytes(b"2")
    resources.rescan_workspace("demo")
    resources.rescan_workspace("otro")
    from atlasgeo_ai.views.webui import registry
    from atlasgeo_ai.views.webui import views as _v  # noqa: F401

    state = {"workspaces": [{"name": "demo"}, {"name": "otro"}], "active_workspaces": ["demo"],
             "active_workspace": "otro"}              # el "actual" no esta activo: no debe usarse
    html = registry.render("lidar", state)
    assert "mia.laz" in html and "ajena.laz" not in html
    assert "<option value='demo' selected>" in html and "<option value='otro'" not in html


def test_api_lidar_files_solo_activos(profile, tmp_path):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui.server import app

    otro = tmp_path / "otro"
    otro.mkdir()
    resources.add_workspace("otro", str(otro))
    (profile / "mia.las").write_bytes(b"1")
    (otro / "ajena.las").write_bytes(b"2")
    cfg = config_store.AtlasConfig()
    cfg.set_active_workspaces(["demo"])
    c = TestClient(app)
    todos = c.get("/api/lidar/files").json()
    assert [f["name"] for f in todos["files"]] == ["mia.las"] and todos["active"] == ["demo"]
    uno = c.get("/api/lidar/files?workspace=demo").json()
    assert [f["name"] for f in uno["files"]] == ["mia.las"]
    r = c.get("/api/lidar/files?workspace=otro")                       # existe pero no esta activo
    assert r.status_code == 400 and r.json()["files"] == []
    cfg.set_active_workspaces([])
    assert c.get("/api/lidar/files").json()["files"] == []


def test_cli_workspace_put_y_files(profile, tmp_path, capsys):
    from types import SimpleNamespace

    from atlasgeo_ai.commands import workspace_cmd

    f = tmp_path / "sitio.laz"
    f.write_bytes(b"12345")
    workspace_cmd.workspace_put(SimpleNamespace(alias="demo", paths=[str(f)], force=False, no_ingest=True))
    out = capsys.readouterr().out
    assert "1 archivo(s) copiado(s)" in out and "nubes_puntos=1" in out
    workspace_cmd.workspace_files(SimpleNamespace(alias="demo", categoria="nubes_puntos"))
    assert "sitio.laz" in capsys.readouterr().out
    workspace_cmd.workspace_put(SimpleNamespace(alias="zzz", paths=[], force=False, no_ingest=True))
    assert "no registrado" in capsys.readouterr().out


def test_scan_lidar_detecta_nubes_nuevas_sin_recatalogar(profile):
    from atlasgeo_ai.tools.lidar_files import scan_lidar_files

    (profile / "a.las").write_bytes(b"1")
    assert [f["name"] for f in scan_lidar_files()] == ["a.las"]
    (profile / "sub").mkdir()
    (profile / "sub" / "b_ground.laz").write_bytes(b"22")          # creada despues, sin rescan
    (profile / ".atlasgeo").mkdir(exist_ok=True)
    (profile / ".atlasgeo" / "oculta.las").write_bytes(b"3")
    names = [f["name"] for f in scan_lidar_files()]
    assert names == ["a.las", "b_ground.laz"]


def test_endpoint_lidar_files(profile):
    from fastapi.testclient import TestClient

    from atlasgeo_ai.views.webui import server

    (profile / "nueva.laz").write_bytes(b"1")
    c = TestClient(server.app)
    assert c.get("/api/lidar/files").json()["files"] == []                  # "demo" aun no esta activo
    config_store.AtlasConfig().set_active_workspaces(["demo"])
    files = c.get("/api/lidar/files").json()["files"]
    assert [f["name"] for f in files] == ["nueva.laz"] and files[0]["workspace"] == "demo"
