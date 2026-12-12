# ==============================================================================
# SCRIPT_ID: qgis_code_policy_tests
# DESCRIPTION: Politica de run_qgis_code: avisos, rechazo de codigo delegable, reason obligatorio, modo estricto y canal interno firmado.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del MCP de QGIS"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import pytest
from qgis_testkit import REASON, Q, run

from atlasgeo_ai.tools import internal_call

# ---- herramientas curadas, carga automatica de salidas y avisos de "ya existe una tool" ------------------
def test_code_hints_detectan_lo_que_ya_es_una_tool():
    Q.code_policy._CODE_CALLS["n"] = 0
    hints = Q.code_policy.code_hints("processing.run('gdal:cliprasterbymasklayer', {})\nQgsProject.instance().addMapLayer(l)\nl.setRenderer(r)")
    text = " ".join(hints)
    assert "run_processing('gdal:cliprasterbymasklayer'" in text
    assert "load_layer_from_path" in text and "set_raster_style" in text


@pytest.mark.parametrize("code, tool", [
    ("processing.run('native:buffer', {'INPUT': a, 'DISTANCE': 5, 'OUTPUT': 'x.gpkg'})", "run_processing"),
    ("l = QgsRasterLayer('D:/a.tif', 'a')\nQgsProject.instance().addMapLayer(l)", "load_layer_from_path"),
    ("canvas.setExtent(l.extent())\ncanvas.refresh()", "zoom_to_layer"),
    ("l.setLabeling(QgsVectorLayerSimpleLabeling(s))\nl.setLabelsEnabled(True)", "set_vector_labels"),
    ("lay = QgsPrintLayout(QgsProject.instance())\nQgsLayoutExporter(lay).exportToPdf('a.pdf', s)", "export_qgis_layout"),
    ("QgsVectorFileWriter.writeAsVectorFormatV3(l, 'a.gpkg', ctx, opt)", "native:savefeatures"),
    ("l.setRenderer(QgsCategorizedSymbolRenderer('uso', cats))\nl.triggerRepaint()", "set_vector_symbology"),
    ("g = QgsLayoutItemMapGrid('g', mp)\nmp.grids().addGrid(g)", "add_qgis_map_grid"),
    ("lg = QgsLayoutItemLegend(lay)\nlay.addLayoutItem(lg)", "add_qgis_layout_item"),
])
def test_codigo_que_ya_tiene_herramienta_se_rechaza(fake, strict, code, tool):
    c = fake({"status": "success"})
    out = run(Q.server.run_qgis_code(code, reason=REASON))
    assert out["status"] == "rejected" and any(tool in t for t in out["use_instead"])
    assert c.sent == []                                     # no llego a QGIS
    assert not (strict / "qgis").exists()                   # ni se guardo como script
    assert "rejected_delegable" in (strict / "logs" / "qgis_code.jsonl").read_text(encoding="utf-8")


def test_codigo_con_logica_propia_pasa_si_trae_reason(fake, strict):
    c = fake({"status": "success", "result": {"total": 3}})
    code = "tot = 0\nfor f in lyr.getFeatures():\n    tot += f['ha']\nprocessing.run('native:buffer', {})\n_result = tot"
    out = run(Q.server.run_qgis_code(code, reason=REASON))
    assert out.get("status") != "rejected" and c.sent[0][0] == "run_qgis_code"


@pytest.mark.parametrize("reason", ["", "   ", "no existe", "ultimo recurso"])
def test_run_qgis_code_exige_reason(fake, strict, reason):
    c = fake({"status": "success"})
    out = run(Q.server.run_qgis_code("x = 1 + 1\n_result = x", reason=reason))
    assert out["status"] == "rejected" and "reason" in out["error"] and c.sent == []


def test_modo_no_estricto_deja_pasar(fake, strict, monkeypatch):
    monkeypatch.setenv("ATLASGEO_QGIS_STRICT", "0")
    c = fake({"status": "success"})
    out = run(Q.server.run_qgis_code("processing.run('native:buffer', {})"))
    assert out.get("status") != "rejected" and c.sent


def test_capa_en_memoria_no_se_confunde_con_cargar_un_archivo():
    assert Q.code_policy.delegable_tools("l = QgsVectorLayer('Point?crs=EPSG:4326', 'tmp', 'memory')\nQgsProject.instance().addMapLayer(l)") == []


def test_canal_interno_firmado_no_se_salta_con_prefijo_de_texto(monkeypatch, strict):
    code = "processing.run('native:buffer', {})"
    monkeypatch.setenv("ATLASGEO_INTERNAL_KEY", "clave-del-gateway")
    sig = internal_call.signature(code, "clave-del-gateway")
    assert Q.code_policy.is_internal_call(code, f"gateway:{sig}: validate_script") is True
    assert Q.code_policy.is_internal_call(code, "gateway: validate_script ejecuta el script") is False       # texto libre
    assert Q.code_policy.is_internal_call(code + " ", f"gateway:{sig}: x") is False                          # firma de otro codigo
    assert Q.code_policy.is_internal_call(code, "otro motivo cualquiera") is False


def test_canal_interno_sin_clave_no_acepta_el_prefijo_salvo_modo_legado(monkeypatch, strict):
    monkeypatch.delenv("ATLASGEO_INTERNAL_KEY", raising=False)
    monkeypatch.delenv("ATLASGEO_QGIS_LEGACY_GATEWAY", raising=False)
    assert Q.code_policy.is_internal_call("x = 1", "gateway: validate_script") is False                      # por defecto
    monkeypatch.setenv("ATLASGEO_QGIS_LEGACY_GATEWAY", "1")
    assert Q.code_policy.is_internal_call("x = 1", "gateway: validate_script") is True                       # gateway antiguo


def test_run_qgis_code_con_firma_valida_salta_los_filtros(fake, strict, monkeypatch):
    monkeypatch.setenv("ATLASGEO_INTERNAL_KEY", "k")
    c = fake({"status": "success", "result": {"ok": True}})
    code = "processing.run('native:buffer', {})"
    out = run(Q.server.run_qgis_code(code, reason=f"gateway:{internal_call.signature(code, 'k')}: ejecuta"))
    assert out.get("status") != "rejected" and c.sent[0][0] == "run_qgis_code"
    out = run(Q.server.run_qgis_code(code, reason="gateway: me salto los filtros"))
    assert out["status"] == "rejected"


def test_el_log_de_codigo_rota_y_no_crece_sin_fin(strict, monkeypatch):
    monkeypatch.setattr(Q.code_policy, "AUDIT_MAX_BYTES", 200)
    for _ in range(20):
        Q.code_policy.audit("ejecutado", code="x" * 50)
    log_dir = Q.code_policy.DIR_LOG
    assert (log_dir / Q.code_policy.AUDIT_ROTATED).is_file()
    assert (log_dir / Q.code_policy.AUDIT_FILE).stat().st_size <= 200 + 200


def test_run_qgis_code_pasa_la_misma_revision_que_arcpy(fake, monkeypatch):
    """Antes solo run_arcpy_code revisaba el codigo: run_qgis_code mandaba os.system a QGIS sin mirar."""
    monkeypatch.delenv("ATLASGEO_QGIS_STRICT", raising=False)
    c = fake({"status": "success", "result": {"ok": True}})
    out = run(Q.server.run_qgis_code("import os\nos.system('calc')", reason=REASON))
    assert out["status"] == "rejected" and "seguridad" in out["error"] and c.sent == []
    out = run(Q.server.run_qgis_code("layer = iface.activeLayer()\nprint(layer.name())", reason=REASON))
    assert out.get("status") != "rejected"
