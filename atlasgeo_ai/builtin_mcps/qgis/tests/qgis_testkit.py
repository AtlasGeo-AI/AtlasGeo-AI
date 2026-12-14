"""Utilidades compartidas por las pruebas del MCP de QGIS (sin QGIS): modulos del servidor, configuracion recien
leida del entorno, cliente TCP falso, servidor de mentira y QGIS/Qt simulado para el plugin."""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import json as _json
import struct as _struct
import sys
import types as _types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock as _MagicMock

import pytest

QGIS_DIR = Path(__file__).resolve().parents[1]        # .../builtin_mcps/qgis

_SUBMODULES = (
    "client", "code_policy", "confirmation", "connection", "headless", "lifespan", "outguard", "processing_guards",
    "server", "snippet_runner", "atlasgeo_tools",
)


PACKAGE = "atlasgeo_ai.builtin_mcps.qgis.mcp_qgis"


def fresh_config():
    """Copia NUEVA de `mcp_qgis.config`, leida con el entorno actual (sus constantes se calculan al importarla). No
    sustituye al modulo que usa el servidor: las demas pruebas siguen viendo la configuracion de siempre."""
    spec = importlib.util.spec_from_file_location(f"_{PACKAGE}.config_fresh", QGIS_DIR / "mcp_qgis" / "config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_qgis() -> SimpleNamespace:
    """Modulos del servidor de QGIS (los mismos objetos que usa el servidor, para que los parches de una prueba lleguen
    a sus herramientas)."""
    importlib.import_module(f"{PACKAGE}.server")
    ns = {name: sys.modules[f"{PACKAGE}.{name}"] for name in _SUBMODULES}
    ns["config"] = sys.modules[f"{PACKAGE}.config"]
    return SimpleNamespace(**ns)


try:
    Q = load_qgis()
except ImportError as exc:  # pragma: no cover
    pytest.skip(f"mcp no disponible: {exc}", allow_module_level=True)


def run(coro):
    return asyncio.run(coro)


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []

    async def send_command(self, command_type, params, timeout=None):
        self.sent.append((command_type, params))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


# ---- servidor TCP falso (cliente real contra un servidor de mentira) ----------------------------------------
def _frame(obj):
    data = _json.dumps(obj).encode()
    return _struct.pack(">I", len(data)) + data


async def _fake_server(handler):
    return await asyncio.start_server(handler, "127.0.0.1", 0)


# ---- plugin de QGIS con un QGIS/Qt de mentira ---------------------------------------------------------------
PLUGIN_PKG = "plugin_mcp_qgis_under_test"
PLUGIN_MODULES = ("server", "plugin", "ui")      # importan al resto del paquete


def _plugin(monkeypatch):
    """Carga el paquete del plugin con un QGIS/Qt de mentira. Devuelve el paquete: sus modulos quedan como atributos
    (plugin.server, plugin.atlas_paths, plugin.ui, plugin.commands.processing...)."""
    import importlib.util

    class Stub(_types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__"):
                raise AttributeError(name)
            m = _MagicMock()
            setattr(self, name, m)
            return m

    names = ["qgis", "qgis.core", "qgis.PyQt", "qgis.PyQt.QtCore", "qgis.PyQt.QtGui", "qgis.PyQt.QtNetwork",
             "qgis.PyQt.QtWidgets", "qgis.PyQt.QtSvg"]
    for n in names:
        monkeypatch.setitem(sys.modules, n, Stub(n))
    sys.modules["qgis.PyQt.QtCore"].QObject = type("QObject", (), {"__init__": lambda self, *a, **k: None})
    # El plugin define una clase que hereda de QDialog: debe ser una clase real, no un MagicMock.
    sys.modules["qgis.PyQt.QtWidgets"].QDialog = type("QDialog", (), {"__init__": lambda self, *a, **k: None})
    pkg_dir = QGIS_DIR / "plugin_mcp_qgis"
    for name in [k for k in sys.modules if k == PLUGIN_PKG or k.startswith(PLUGIN_PKG + ".")]:
        monkeypatch.delitem(sys.modules, name)
    spec = importlib.util.spec_from_file_location(PLUGIN_PKG, pkg_dir / "__init__.py",
                                                  submodule_search_locations=[str(pkg_dir)])
    pkg = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, PLUGIN_PKG, pkg)
    spec.loader.exec_module(pkg)
    for sub in PLUGIN_MODULES:
        importlib.import_module(f"{PLUGIN_PKG}.{sub}")
    return pkg


def _server_with_socket(plugin):
    srv = plugin.server.QgisMCPServer(port=1)
    sock = _MagicMock()
    srv.clients[sock] = b""
    replies = []
    srv._send_response = lambda s, r: replies.append(r)
    srv.execute_command = lambda cmd, sock=None: {"status": "success", "result": {"ran": cmd.get("type")}}
    return srv, sock, replies


def _feed(srv, sock, *messages):
    data = b"".join(_frame(m) for m in messages)
    sock.readAll.return_value.data.return_value = data
    srv.on_ready_read(sock)


# ---- datos de prueba compartidos --------------------------------------------------------------------------------


LARGO = chr(10).join(f"x{i} = {i} * 2" for i in range(25)) + chr(10) + "_result = {'n': x24}"
REASON = "run_processing no cubre esta operacion porque necesito una logica propia"
