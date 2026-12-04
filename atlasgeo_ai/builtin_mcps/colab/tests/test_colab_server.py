# ==============================================================================
# SCRIPT_ID: colab_server_tests
# DESCRIPTION: Tests offline del MCP de Colab y de su registro en el gateway: tools expuestas, resultado para el LLM,
#   politica de aceleradores, rutas permitidas al subir/bajar y tablas del gateway (check-first, peligrosas).
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de las tools con dobles de Google y del kernel"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio

import pytest

from atlasgeo_ai.builtin_mcps.colab import server
from atlasgeo_ai.builtin_mcps.colab.engine import session, settings

EXPECTED_TOOLS = {"colab_status", "colab_connect", "colab_run_code", "colab_files", "colab_upload",
                  "colab_download", "colab_drive_list", "colab_drive_save", "colab_drive_load",
                  "colab_drive_download", "colab_interrupt", "colab_restart", "colab_stop", "colab_send_layer",
                  "colab_layers", "colab_get_layer", "colab_report", "colab_save_script", "colab_scripts", "colab_remove_script",
                  "colab_run_script"}


@pytest.fixture
def shared(colab, monkeypatch):
    monkeypatch.setattr(session, "_shared", colab)
    return colab


def test_tools_registradas_con_esquema():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    assert set(tools) >= EXPECTED_TOOLS
    assert tools["colab_run_code"].inputSchema["required"] == ["code"]


def test_run_code_devuelve_resumen_para_el_llm(shared):
    out = asyncio.run(server.colab_run_code("print('x')"))
    assert out["status"] == "ok" and out["output"] == "hola\nmundo\n"
    assert out["execution_id"] and session.read_execution(out["execution_id"])["source"] == "llm"


def test_error_del_motor_vuelve_como_mensaje(shared):
    out = asyncio.run(server.colab_connect("T4"))
    assert "llm_accelerators" in out["error"]


def test_subir_fuera_del_workspace_se_rechaza(shared, tmp_path):
    ajeno = tmp_path / "ajeno.csv"
    ajeno.write_text("a")
    out = asyncio.run(server.colab_upload(str(ajeno)))
    assert "workspace" in out["error"]


def test_bajar_sin_workspace_lo_pide(shared):
    assert "workspace" in asyncio.run(server.colab_download("res.tif"))["error"]


def test_inactividad_apaga_desde_el_servidor(shared, fake_runtimes, clock):
    shared.connect("CPU")
    clock.now += settings.read_settings()["idle_minutes"] * 60 + 1
    assert shared.enforce_idle() is True and fake_runtimes.deleted


def test_gateway_trata_run_code_como_programar_y_como_peligrosa():
    from atlasgeo_ai.gateway import check_first, lazy_catalog
    from atlasgeo_ai.gateway.config import get_server_registry

    assert "colab_run_code" in check_first.GATED_TOOLS
    assert "colab_run_code" in lazy_catalog.DANGEROUS_TOOLS
    assert any(spec.name == "colab" for spec in get_server_registry())
