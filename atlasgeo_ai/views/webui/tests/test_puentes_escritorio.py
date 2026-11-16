# ==============================================================================
# SCRIPT_ID: webui_puentes_escritorio_tests
# DESCRIPTION: Sistema > Configuración muestra los puentes de ArcGIS Pro, ENVI y Metashape con su estado
#   (sin instalar / version antigua / instalado / conectado) y un boton que los instala como job de la consola.
# INPUTS: {}
# OUTPUTS: {"asserts": "los puentes en vivo se instalan tambien desde la web"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.tools import console  # noqa: E402
from atlasgeo_ai.views.webui.views import system  # noqa: E402


@pytest.fixture()
def estados(monkeypatch):
    def set_(arc, envi, metashape=None):
        monkeypatch.setattr(system, "_arcgis_bridge", lambda: arc)
        monkeypatch.setattr(system, "_envi_bridge", lambda: envi)
        monkeypatch.setattr(system, "_metashape_bridge", lambda: metashape or {"present": False})
    return set_


def test_configuracion_trae_los_puentes_con_boton(estados):
    estados({"present": True, "installed": False, "version": "3.3"},
            {"present": True, "installed": True, "current": True, "alive": True, "version": "5.6"},
            {"present": True, "installed": True, "current": False, "version": "2.2.1"})
    html = system.desktop_card()
    assert 'data-job="install-arcgis-addin"' in html and 'data-job="install-envi-extension"' in html
    assert 'data-job="install-metashape-bridge"' in html and "Metashape" in html
    assert "sin instalar" in html and "conectado ahora" in html
    assert ">Instalar<" in html and ">Reinstalar<" in html and ">Actualizar<" in html


def test_version_antigua_ofrece_actualizar(estados):
    estados({"present": False}, {"present": True, "installed": True, "current": False, "version": "5.6"})
    html = system.desktop_card()
    assert "versión antigua" in html and ">Actualizar<" in html
    assert 'data-job="install-arcgis-addin"' not in html          # sin ArcGIS Pro no hay boton


def test_una_deteccion_rota_no_tumba_la_vista(monkeypatch):
    def roto():
        raise RuntimeError("registro ilegible")
    monkeypatch.setattr(system, "_arcgis_bridge", roto)
    monkeypatch.setattr(system, "_envi_bridge", roto)
    monkeypatch.setattr(system, "_metashape_bridge", roto)
    assert "no detectado" in system.desktop_card()


def test_la_vista_configuracion_incluye_la_seccion():
    from atlasgeo_ai.views.webui import registry

    html = registry.render("config", {})
    assert "QGIS, ArcGIS Pro, ENVI y Metashape" in html and "Puentes en vivo" in html


class _Job:
    def __init__(self):
        self.lines = []

    def emit(self, kind, msg):
        self.lines.append((kind, msg))


def test_jobs_registrados_y_con_titulo():
    for kind in ("install-arcgis-addin", "install-envi-extension", "install-metashape-bridge"):
        assert kind in console.HANDLERS and kind in console.TITLES


def test_job_de_metashape_instala_y_avisa(monkeypatch):
    from atlasgeo_ai.commands import metashape_cmd

    monkeypatch.setattr(metashape_cmd, "install", lambda: {"ok": True, "installed_to": "C:/x/scripts",
                                                           "bridge_version": "1.0.0"})
    job = _Job()
    asyncio.run(console.h_install_metashape_bridge(job, {}))
    assert job.lines[1][0] == "ok" and "C:/x/scripts" in job.lines[1][1]


def test_job_de_envi_instala_y_avisa(monkeypatch):
    from atlasgeo_ai.commands import envi_cmd

    monkeypatch.setattr(envi_cmd, "install", lambda: {"ok": True, "installed_to": "C:/x/atlasgeo_bridge.sav",
                                                      "bridge_version": "2.1.0"})
    job = _Job()
    asyncio.run(console.h_install_envi_extension(job, {}))
    assert job.lines[1][0] == "ok" and "atlasgeo_bridge.sav" in job.lines[1][1]


def test_job_de_envi_falla_con_el_mensaje(monkeypatch):
    from atlasgeo_ai.commands import envi_cmd

    monkeypatch.setattr(envi_cmd, "install", lambda: {"ok": False, "error": "¿ENVI abierto? cierralo"})
    with pytest.raises(SystemExit, match="ENVI abierto"):
        asyncio.run(console.h_install_envi_extension(_Job(), {}))
