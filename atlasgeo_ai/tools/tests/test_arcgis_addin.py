# ==============================================================================
# SCRIPT_ID: tools_arcgis_addin_tests
# DESCRIPTION: Instalador del add-in de ArcGIS Pro (`atlasgeo arcgis install-addin`): eleccion de la
#   variante .NET segun la version de Pro, copia a la carpeta de add-ins, desinstalacion, y el protocolo de
#   archivos con el puente (latido, cola atomica, respuesta). Todo en tmp_path.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de commands/arcgis_cmd.py y arcgis_mcp/live_bridge.py"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.builtin_mcps.arcgispro.arcgis_mcp import live_bridge  # noqa: E402
from atlasgeo_ai.commands import arcgis_cmd  # noqa: E402


@pytest.fixture()
def carpetas(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    for variant in ("net6", "net8"):
        (dist / f"AtlasBridge_{variant}.esriAddinX").write_bytes(variant.encode())
    monkeypatch.setattr(arcgis_cmd, "ADDIN_DIR", dist)
    monkeypatch.setattr(arcgis_cmd, "addins_folder", lambda: tmp_path / "Documents" / "ArcGIS" / "AddIns" / "ArcGISPro")
    return tmp_path


@pytest.mark.parametrize("version,variant", [((3, 1, 0), "net6"), ((3, 2, 4), "net6"), ((3, 3, 0), "net8"), ((3, 4, 9), "net8"), ((3, 6, 1), "net8")])
def test_la_variante_depende_del_net_de_pro(version, variant):
    assert arcgis_cmd.variant_for(version) == variant


def test_instala_la_variante_correcta_y_desinstala(carpetas):
    rep = arcgis_cmd.install((3, 5, 0))
    assert rep["ok"] and rep["variant"] == "net8"
    target = Path(rep["installed_to"])
    assert target.read_bytes() == b"net8" and target.name == "AtlasBridge.esriAddinX"
    assert arcgis_cmd.install((3, 1, 2))["variant"] == "net6" and target.read_bytes() == b"net6"    # reinstalar cambia de variante
    assert arcgis_cmd.uninstall()["removed"] is True and not target.exists()
    assert arcgis_cmd.uninstall()["removed"] is False


def test_rechaza_pro_anterior_a_3_1_y_pro_ausente(carpetas, monkeypatch):
    assert "anterior a 3.1" in arcgis_cmd.install((3, 0, 5))["error"]
    monkeypatch.setattr(arcgis_cmd, "pro_version", lambda: None)
    assert "No se encontro ArcGIS Pro" in arcgis_cmd.install()["error"]


def test_falta_la_variante_compilada_da_instrucciones(carpetas):
    (carpetas / "dist" / "AtlasBridge_net8.esriAddinX").unlink()
    rep = arcgis_cmd.install((3, 5, 0))
    assert not rep["ok"] and "build.py --only net8" in rep["error"]


def test_los_addins_compilados_del_repo_son_zips_validos():
    dist = Path(arcgis_cmd.__file__).resolve().parents[1] / "builtin_mcps" / "arcgispro" / "addin" / "dist"
    packages = list(dist.glob("AtlasBridge_*.esriAddinX"))
    if not packages:
        pytest.skip("add-in no compilado (python atlasgeo_ai/builtin_mcps/arcgispro/addin/build.py)")
    for pkg in packages:
        names = set(zipfile.ZipFile(pkg).namelist())
        assert {"Config.daml", "Install/AtlasBridge.dll"} <= names


def test_protocolo_del_puente_latido_cola_y_respuesta(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    assert live_bridge.heartbeat() is None
    folder = live_bridge.bridge_dir()
    (folder / "heartbeats").mkdir(parents=True)
    (folder / "heartbeats" / "42.json").write_text(json.dumps({"time": time.time(), "pid": 42, "project": "P"}), encoding="utf-8")
    assert live_bridge.heartbeat() is not None and live_bridge.heartbeat(42) is not None and live_bridge.heartbeat(43) is None

    rid = live_bridge.submit(["C:/a.shp"], map_name="ZEE", layer_names=["A"], pid=42)
    queued = json.loads((folder / "queue" / f"{rid}.json").read_text(encoding="utf-8"))
    assert queued == {"action": "load_layers", "paths": ["C:/a.shp"], "map": "ZEE", "layer_names": ["A"], "zoom": True, "pid": 42}
    assert not list((folder / "queue").glob("*.tmp"))

    assert live_bridge.wait_result(rid, timeout=0.3, poll=0.1) is None
    (folder / "results").mkdir()
    (folder / "results" / f"{rid}.json").write_text(json.dumps({"id": rid, "added": [1]}), encoding="utf-8")
    assert live_bridge.wait_result(rid, timeout=1, poll=0.1)["added"] == [1]
    assert not (folder / "results" / f"{rid}.json").exists()


def test_submit_action_encola_accion_generica_con_pid(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    rid = live_bridge.submit_action("set_symbology", {"layer": "Zona", "fill_color": [255, 0, 0]}, pid=42)
    queued = json.loads((live_bridge.bridge_dir() / "queue" / f"{rid}.json").read_text(encoding="utf-8"))
    assert queued == {"action": "set_symbology", "layer": "Zona", "fill_color": [255, 0, 0], "pid": 42}


def test_status_avisa_si_el_addin_en_ejecucion_es_mas_viejo(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    monkeypatch.setattr(arcgis_cmd, "pro_version", lambda: (3, 5, 0))
    folder = live_bridge.bridge_dir() / "heartbeats"
    folder.mkdir(parents=True)
    (folder / "7.json").write_text(json.dumps({"time": time.time(), "pid": 7, "project": "P", "version": "1.4.0"}), encoding="utf-8")
    rep = arcgis_cmd.status()
    assert rep["bridge_outdated"] is True and rep["bridge_version"] == "1.4.0" and "bridge_hint" in rep
    (folder / "7.json").write_text(json.dumps({"time": time.time(), "pid": 7, "bridge_version": arcgis_cmd.BRIDGE_VERSION}), encoding="utf-8")
    assert arcgis_cmd.status()["bridge_outdated"] is False


def test_matriz_de_variantes_unica_es_coherente_con_build_y_csproj():
    addin = Path(arcgis_cmd.__file__).resolve().parents[1] / "builtin_mcps" / "arcgispro" / "addin"
    matrix = json.loads((addin / "variants.json").read_text(encoding="utf-8"))
    assert {v["name"] for v in matrix["variants"]} == {"net6", "net8"}
    assert f'<Version>{matrix["bridge_version"]}</Version>' in (addin / "AtlasBridge.csproj").read_text(encoding="utf-8")
    assert f'version="{matrix["bridge_version"]}"' in (addin / "Config.daml").read_text(encoding="utf-8")
