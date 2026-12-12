# ==============================================================================
# SCRIPT_ID: tools_tool_import_tests
# DESCRIPTION: Importar una tool desde la CLI/WebUI: reconoce su programa por la forma del codigo (Metashape y
#   RustGIS por `type`/`kind`), toma el nombre del archivo, lee los datos de prueba y la guarda con el mismo
#   validate_script(save=true) del gateway; el comando de la CLI pide confirmacion y habla con el daemon.
# INPUTS: {}
# OUTPUTS: {"asserts": "tools.tool_import, commands.tools_cmd.tools_import"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from atlasgeo_ai.tools import tool_import

QGIS = "from qgis.core import QgsProcessingAlgorithm\nclass Area(QgsProcessingAlgorithm):\n    pass\n"
ARCGIS = "class area(object):\n    def getParameterInfo(self):\n        return []\n    def execute(self, p, m):\n        pass\n"
METASHAPE = ("class resumen:\n    parameters = [{'name': 'x', 'type': 'float'}]\n"
             "    def execute(self, ctx, params):\n        return {}\n")
RUSTGIS = ("class contar:\n    parameters = [{'name': 'capa', 'kind': 'layer'}]\n"
           "    def execute(self, ctx, params):\n        return ''\n")


def test_reconoce_el_programa_por_la_forma_del_codigo():
    assert tool_import.detect_server(QGIS) == ("qgis", None)
    assert tool_import.detect_server(ARCGIS) == ("arcgispro", None)
    assert tool_import.detect_server(METASHAPE) == ("metashape", None)
    assert tool_import.detect_server(RUSTGIS) == ("rustgis", None)
    server, problem = tool_import.detect_server("print(1)\n")
    assert server is None and "Pidele a Atlas que lo convierta" in problem


def test_nombre_datos_de_prueba_y_resumen():
    assert tool_import.tool_name("C:/x/area_por_clase.py") == ("area_por_clase", None)
    assert "llamarse como la tool" in tool_import.tool_name("C:/x/mi tool.py")[1]
    assert ".py" in tool_import.tool_name("C:/x/area.txt")[1]
    values, problem = tool_import.parse_test_parameters(["capa=C:\\datos\\d.gpkg", "n=2", "ok=true", "lista=[1,2]"])
    assert problem is None and values == {"capa": "C:\\datos\\d.gpkg", "n": 2, "ok": True, "lista": [1, 2]}
    assert "clave=valor" in tool_import.parse_test_parameters(["sin_igual"])[1]
    info = tool_import.summary("import os\nfrom qgis.core import X\nclass A:\n    pass\n")
    assert info == {"classes": ["A"], "imports": ["os", "qgis"], "lines": 4}
    assert "no es Python valido" in tool_import.summary("class (:")["error"]


class _Router:
    def __init__(self, saved):
        self.saved, self.calls = saved, []

    async def call_local(self, name, arguments):
        self.calls.append((name, arguments))
        return {"isError": not self.saved.get("saved"),
                "content": [{"type": "text", "text": json.dumps(self.saved)}]}


def test_guarda_con_el_mismo_validate_script_del_gateway():
    router = _Router({"saved": True, "tool_id": "atlasgeoai:contar"})
    res = asyncio.run(tool_import.run(router, {"code": RUSTGIS, "name": "contar", "test_parameters": {"capa": "a.gpkg"}}))
    assert res == {"server": "rustgis", "saved": True, "tool_id": "atlasgeoai:contar"}
    name, args = router.calls[0]
    assert name == "validate_script" and args["save"] is True and args["server"] == "rustgis"
    assert args["script_id"] == "contar" and args["test_parameters"] == {"capa": "a.gpkg"} and args["overwrite"] is False

    router = _Router({"saved": False, "error": "la tool fallo"})
    assert asyncio.run(tool_import.run(router, {"code": RUSTGIS, "name": "contar"}))["error"] == "la tool fallo"

    router = _Router({})
    res = asyncio.run(tool_import.run(router, {"code": "print(1)\n", "name": "suelto"}))
    assert "forma de una tool" in res["error"] and router.calls == []                  # nunca ejecuta codigo suelto
    res = asyncio.run(tool_import.run(router, {"code": "print(1)\n", "name": "suelto", "server": "qgis"}))
    assert "No es una tool de QGIS" in res["error"] and router.calls == []


@pytest.fixture
def archivo(tmp_path):
    path = tmp_path / "contar.py"
    path.write_text(RUSTGIS, encoding="utf-8")
    return path


def _args(path, **kw):
    return SimpleNamespace(archivo=str(path), server=None, test=["capa=C:/d.gpkg"], overwrite=False, yes=True, **kw)


def test_comando_tools_import(archivo, monkeypatch, capsys):
    from atlasgeo_ai.commands import tools_cmd
    from atlasgeo_ai.gateway import daemon_client as daemon

    sent = []

    async def send(port, command, timeout=5.0, token=None):
        sent.append((command, timeout))
        return {"ok": True, "saved": True, "tool_id": "atlasgeoai:contar", "test_result": {"messages": ["3"]},
                "card": {"server": "rustgis", "group": "Conteos", "run_with": "run_rustgis_tool(tool='contar')"}}

    monkeypatch.setattr(daemon, "send_control_command", send)
    tools_cmd.tools_import(_args(archivo))
    command, timeout = sent[0]
    assert command["cmd"] == "tool_import" and command["args"]["server"] == "rustgis"
    assert command["args"]["name"] == "contar" and command["args"]["test_parameters"] == {"capa": "C:/d.gpkg"}
    assert timeout == tool_import.IMPORT_TIMEOUT_S
    out = capsys.readouterr().out
    assert "Guardada atlasgeoai:contar [rustgis > Conteos]" in out and "fuentes de confianza" in out


def test_comando_tools_import_sin_gateway_o_cancelado(archivo, monkeypatch, capsys):
    from atlasgeo_ai.commands import tools_cmd
    from atlasgeo_ai.gateway import daemon_client as daemon
    from atlasgeo_ai.views.cli import ux

    async def no_daemon(*a, **kw):
        return None

    monkeypatch.setattr(daemon, "send_control_command", no_daemon)
    with pytest.raises(SystemExit, match="atlasgeo gateway start"):
        tools_cmd.tools_import(_args(archivo))

    monkeypatch.setattr(ux, "confirm", lambda *a, **kw: False)
    tools_cmd.tools_import(SimpleNamespace(archivo=str(archivo), server=None, test=[], overwrite=False, yes=False))
    assert "Cancelado" in capsys.readouterr().out
