"""Base comun de los servidores: cada llamada a una tool queda en el log de su servidor sin cambiar la respuesta."""

import asyncio
import logging

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import TextContent

from atlasgeo_ai import paths
from atlasgeo_ai.builtin_mcps import server_kit
from atlasgeo_ai.core import logs


@pytest.fixture
def log_folder(tmp_path, monkeypatch):
    monkeypatch.setenv(paths.ENV_LOGS_PATH, str(tmp_path))
    monkeypatch.setattr(logs, "_files", {})
    yield tmp_path
    for handler in logs._files.values():
        if handler is not None:
            handler.close()


def _read(folder, server):
    path = folder / f"{server}.log"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _server():
    mcp = server_kit.AtlasGeoFastMCP("prueba", "Prueba-Server")

    @mcp.tool()
    async def sumar(a: int, b: int) -> dict:
        return {"total": a + b}

    @mcp.tool()
    async def conectar(url: str, password: str) -> dict:
        return {"error": "sin conexion"}

    @mcp.tool()
    async def romper(ruta: str) -> dict:
        raise ValueError("archivo corrupto")

    return mcp


def test_llamada_correcta_queda_registrada(log_folder):
    asyncio.run(_server().call_tool("sumar", {"a": 1, "b": 2}))
    assert "sumar ok" in _read(log_folder, "prueba")


def test_error_devuelto_queda_como_aviso_y_oculta_secretos(log_folder):
    asyncio.run(_server().call_tool("conectar", {"url": "http://x", "password": "S3cr3t"}))
    contenido = _read(log_folder, "prueba")
    assert "WARNING" in contenido and "sin conexion" in contenido
    assert "password=***" in contenido and "S3cr3t" not in contenido


def test_excepcion_deja_traceback_y_se_propaga(log_folder):
    with pytest.raises(ToolError):
        asyncio.run(_server().call_tool("romper", {"ruta": "/datos/a.tif"}))
    contenido = _read(log_folder, "prueba")
    assert "romper fallo" in contenido and "Traceback" in contenido and "archivo corrupto" in contenido


def test_argumentos_invalidos_quedan_como_aviso_sin_traceback(log_folder):
    with pytest.raises(ToolError):
        asyncio.run(_server().call_tool("sumar", {"a": 1}))
    contenido = _read(log_folder, "prueba")
    assert "sumar rechazada, argumentos invalidos: b: Field required" in contenido
    assert "Traceback" not in contenido


def test_handler_de_bajo_nivel_decorado(log_folder):
    @server_kit.traced_tools("prueba")
    async def call_tool(name, arguments):
        return [TextContent(type="text", text='{"status": "error", "message": "proyecto cerrado"}')]

    asyncio.run(call_tool("rustgis_status", {}))
    assert "rustgis_status devolvio error" in _read(log_folder, "prueba")


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        ([TextContent(type="text", text='{"total": 3}')], None),
        (([TextContent(type="text", text="{}")], {"error": "malo"}), "malo"),
        ({"status": "error", "message": "x"}, "x"),
    ],
)
def test_result_failure(result, expected):
    assert server_kit.result_failure(result) == expected


def test_importar_un_servidor_no_configura_el_logger_raiz():
    before = list(logging.getLogger().handlers)
    server_kit.AtlasGeoFastMCP("prueba")
    assert logging.getLogger().handlers == before
