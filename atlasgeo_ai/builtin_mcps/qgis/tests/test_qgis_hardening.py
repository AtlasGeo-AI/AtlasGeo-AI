"""Auditoria de robustez del plugin y cliente QGIS: run_processing diferido (carreras, cliente desconectado,
fugas en _active_runs/_jobs, excepciones en el callback), mensajes malformados, buffers gigantes sin autenticar,
run_qgis_code con SystemExit y respuestas con longitud absurda.

Reutiliza el QGIS/Qt de mentira y los helpers de qgis_testkit.py (la fixture `perfil` esta en conftest.py).
"""

from __future__ import annotations

import asyncio
import json as _json
import struct as _struct
import sys
from unittest.mock import MagicMock as _MagicMock

import pytest

import qgis_testkit as base  # pytest agrega tests/ a sys.path
from qgis_testkit import _plugin, _server_with_socket

Q = base.Q
run = base.run


def _con_algoritmo():
    """Prepara el QGIS de mentira para que run_processing tome la ruta en segundo plano (con hilos)."""
    core = sys.modules["qgis.core"]
    core.QgsProcessingAlgorithm.Flag.FlagNoThreading = 1
    alg = _MagicMock()
    alg.flags.return_value = 0
    alg.checkParameterValues.return_value = (True, "")
    core.QgsApplication.processingRegistry.return_value.createAlgorithmById.return_value = alg
    core.QgsProcessingFeedback.return_value.htmlLog.side_effect = None
    core.QgsApplication.taskManager.return_value.addTask.side_effect = None
    return core


def test_salida_temporal_pasa_al_proyecto_y_devuelve_su_id(monkeypatch):
    plugin = _plugin(monkeypatch)
    layer = _MagicMock()
    layer.id.return_value = "tmp_1"
    ctx = _MagicMock()
    ctx.takeResultLayer.side_effect = lambda v: layer if v == "tmp_1" else None
    out = plugin.commands.processing.adopt_temporary_layers("native:buffer", {"OUTPUT": "tmp_1", "RUTA": "C:/a.gpkg"}, ctx)
    assert out["OUTPUT"] == "tmp_1" and out["RUTA"] == "C:/a.gpkg"
    assert "NOTA_temporal" in out
    layer.setName.assert_called_once_with("buffer_OUTPUT")
    layer.setCustomProperty.assert_called_once_with(plugin.commands.processing.ATLASGEO_TEMP_PROPERTY, True)


def test_remove_temporary_layers_solo_quita_las_capas_de_atlasgeo(monkeypatch):
    """Una capa de memoria que el usuario creo a mano no es un resultado de AtlasGeo: se queda en el proyecto."""
    plugin = _plugin(monkeypatch)
    layers = plugin.commands.layers
    mark = plugin.commands.processing.ATLASGEO_TEMP_PROPERTY

    def capa(ident, de_atlasgeo):
        lyr = _MagicMock()
        lyr.id.return_value, lyr.name.return_value = ident, ident
        lyr.customProperty.side_effect = lambda key, default=None: de_atlasgeo if key == mark else default
        return lyr

    project = layers.QgsProject.instance.return_value
    project.mapLayers.return_value = {"a": capa("buffer_OUTPUT", True), "b": capa("borrador_usuario", False)}
    out = layers.LayerCommands().remove_temporary_layers()
    assert out["layers"] == ["buffer_OUTPUT"]
    project.removeMapLayer.assert_called_once_with("buffer_OUTPUT")


def test_salida_sin_capas_temporales_no_cambia(monkeypatch):
    plugin = _plugin(monkeypatch)
    ctx = _MagicMock()
    ctx.takeResultLayer.return_value = None
    ctx.temporaryLayerStore.return_value.mapLayer.return_value = None
    assert plugin.commands.processing.adopt_temporary_layers("native:buffer", {"OUTPUT": "C:/a.gpkg"}, ctx) == {"OUTPUT": "C:/a.gpkg"}
    assert plugin.commands.processing.adopt_temporary_layers("native:buffer", None, ctx) == {}


def _lanzar(core, srv, sock, reply=None):
    replies = []
    out = srv.run_processing("native:buffer", {"INPUT": "x"}, _reply=reply or replies.append, _client=sock)
    done = core.QgsProcessingAlgRunnerTask.return_value.executed.connect.call_args[0][0]
    return out, replies, done


def test_run_processing_diferido_responde_y_libera(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    core = _con_algoritmo()
    srv, sock, _r = _server_with_socket(plugin)
    out, replies, done = _lanzar(core, srv, sock)
    assert out is plugin.commands.processing.DEFERRED and len(srv._active_runs) == 1 and len(srv._jobs[sock]) == 1
    done(True, {"OUTPUT": "C:/a.gpkg"})
    assert replies == [{"status": "success", "result": {"algorithm": "native:buffer", "output": {"OUTPUT": "C:/a.gpkg"}}}]
    assert srv._active_runs == {} and sock not in srv._jobs          # nada queda retenido


def test_run_processing_done_nunca_lanza_y_siempre_responde(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    core = _con_algoritmo()
    srv, sock, _r = _server_with_socket(plugin)
    core.QgsProcessingFeedback.return_value.htmlLog.side_effect = RuntimeError("feedback roto")
    _out, replies, done = _lanzar(core, srv, sock)
    done(False)                                                        # el log del feedback falla
    assert replies and replies[0]["status"] == "error" and srv._active_runs == {}

    # results que no es un dict y respuesta que falla: no debe propagar la excepcion (es un slot de Qt)
    srv2, sock2, _r2 = _server_with_socket(plugin)

    def reply_falla(_resp):
        raise OSError("socket cerrado")

    _out, _rep, done2 = _lanzar(core, srv2, sock2, reply=reply_falla)
    done2(True, 12345)
    assert srv2._active_runs == {} and sock2 not in srv2._jobs


def test_run_processing_si_no_se_puede_encolar_no_deja_fugas(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    core = _con_algoritmo()
    srv, sock, _r = _server_with_socket(plugin)
    core.QgsApplication.taskManager.return_value.addTask.side_effect = RuntimeError("sin gestor de tareas")
    try:
        with pytest.raises(RuntimeError):
            srv.run_processing("native:buffer", {}, _reply=lambda r: None, _client=sock)
        assert srv._active_runs == {} and sock not in srv._jobs
    finally:
        core.QgsApplication.taskManager.return_value.addTask.side_effect = None


def test_run_processing_cliente_desconectado_cancela_y_no_responde(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    core = _con_algoritmo()
    srv, sock, _r = _server_with_socket(plugin)
    enviadas = []
    srv._send_response = lambda s, r: enviadas.append(r)
    _out, _rep, done = _lanzar(core, srv, sock, reply=lambda r: srv._reply_later(sock, r))
    srv.on_disconnected(sock)
    assert core.QgsProcessingFeedback.return_value.cancel.called       # el algoritmo se cancela
    done(False)                                                        # QGIS termina la tarea cancelada
    assert enviadas == [] and srv._active_runs == {} and sock not in srv._jobs


def test_run_qgis_code_sys_exit_no_cierra_qgis(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    out = srv.run_qgis_code("import sys\nsys.exit(0)")
    assert "error" in out and "Error de ejecuci" in out["error"]
    assert "error" in srv.run_qgis_code("raise SystemExit")
    assert srv.run_qgis_code("_result = {'a': 1}")["result"] == {"a": 1}


def test_plugin_mensaje_gigante_sin_autenticar_se_corta(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv, sock, _replies = _server_with_socket(plugin)
    sock.readAll.return_value.data.return_value = _struct.pack(">I", 5_000_000) + b"x" * 200_000
    srv.on_ready_read(sock)
    assert sock.disconnectFromHost.called and srv.clients[sock] == b""


@pytest.mark.parametrize("payload", [b"[1, 2]", b"7", b"null", b'"texto"', b'{"type": "ping", "params": null}',
                                      b'{"type": "ping", "params": [1]}', b'{"type": ["x"]}', b"\xff\xfe"])
def test_plugin_mensajes_malformados_no_lanzan(perfil, monkeypatch, payload):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    sock = _MagicMock()
    srv.clients[sock] = b""
    enviadas = []
    srv._send_response = lambda s, r: enviadas.append(r)
    sock.readAll.return_value.data.return_value = _struct.pack(">I", len(payload)) + payload
    srv.on_ready_read(sock)                                             # no debe lanzar
    assert len(enviadas) == 1 and enviadas[0]["status"] in ("error", "success")


def test_plugin_mensaje_truncado_espera_el_resto(perfil, monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    sock = _MagicMock()
    srv.clients[sock] = b""
    enviadas = []
    srv._send_response = lambda s, r: enviadas.append(r)
    cuerpo = _json.dumps({"type": "ping", "params": {}}).encode()
    marco = _struct.pack(">I", len(cuerpo)) + cuerpo
    sock.readAll.return_value.data.return_value = marco[:6]
    srv.on_ready_read(sock)
    assert enviadas == []
    sock.readAll.return_value.data.return_value = marco[6:]
    srv.on_ready_read(sock)
    assert enviadas[0]["result"] == {"pong": True}


def test_plugin_save_project_solo_guarda_proyectos(perfil, monkeypatch, tmp_path):
    plugin = _plugin(monkeypatch)
    srv = plugin.server.QgisMCPServer(port=1)
    victima = tmp_path / "config.ini"
    victima.write_text("original", encoding="utf-8")
    out = srv.save_project(str(victima))
    assert "error" in out and victima.read_text(encoding="utf-8") == "original"
    assert not plugin.commands.project.QgsProject.instance.return_value.write.called
    plugin.commands.project.QgsProject.instance.return_value.write.return_value = True
    assert srv.save_project(str(tmp_path / "p.qgz"))["status"] == "success"


def test_cliente_respuesta_con_longitud_absurda_se_descarta(monkeypatch):
    async def scenario():
        async def handler(reader, writer):
            await reader.readexactly(4)
            await reader.read(65536)
            writer.write(_struct.pack(">I", 0xFFFFFFF0))      # promete ~4 GB
            await writer.drain()
            await asyncio.sleep(5)

        srv = await base._fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        monkeypatch.setenv("QGIS_MCP_AUTH", "0")
        client = Q.client.QgisMCPClient(host="127.0.0.1", port=port)
        assert await client.connect() is True
        with pytest.raises(RuntimeError):
            await client.send_command("ping", {}, timeout=3)
        assert client.writer is None                             # conexion cerrada, no reutilizable
        srv.close()

    run(scenario())
