# ==============================================================================
# SCRIPT_ID: odm_client_tests
# DESCRIPTION: Tests del cliente NodeODM (F8) contra un NodeODM SIMULADO (servidor
#   HTTP local en un hilo que imita los endpoints reales: /task/new, /info,
#   /cancel, /remove, /output, /list, /download/all.zip). Verifica multipart,
#   formularios urlencoded, extraccion segura del zip y errores de conexion.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura del cliente ODM"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.odm import server as odm  # noqa: E402

CALLS: list[dict] = []


class FakeNodeODM(BaseHTTPRequestHandler):
    def log_message(self, *a):  # silencio
        pass

    def _send(self, body: bytes, ctype="application/json", code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(n)
        CALLS.append({"path": self.path, "ctype": self.headers.get("Content-Type", ""), "body": raw})
        if self.path == "/task/new":
            return self._send(json.dumps({"uuid": "abc-123"}).encode())
        if self.path in ("/task/cancel", "/task/remove"):
            fields = parse_qs(raw.decode())
            return self._send(json.dumps({"success": fields.get("uuid") == ["abc-123"]}).encode())
        self._send(b"{}", code=404)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/task/abc-123/info":
            return self._send(json.dumps({"uuid": "abc-123", "status": {"code": 20}, "progress": 42}).encode())
        if u.path == "/task/abc-123/output":
            line = int(parse_qs(u.query).get("line", ["0"])[0])
            lines = [f"linea {i}" for i in range(5)][line:]
            return self._send("\n".join(lines).encode(), "text/plain")
        if u.path == "/task/list":
            return self._send(json.dumps([{"uuid": "abc-123"}]).encode())
        if u.path == "/task/abc-123/download/all.zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("odm_orthophoto/odm_orthophoto.tif", b"tif")
                zf.writestr("../escape.txt", b"no debe salir")
            return self._send(buf.getvalue(), "application/zip")
        self._send(b"{}", code=404)


@pytest.fixture()
def node():
    CALLS.clear()
    srv = HTTPServer(("127.0.0.1", 0), FakeNodeODM)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def run(coro):
    return asyncio.run(coro)


def test_start_reconstruction_sube_multipart(node, tmp_path):
    (tmp_path / "a.jpg").write_bytes(b"jpgA")
    (tmp_path / "b.JPG").write_bytes(b"jpgB")
    (tmp_path / "notas.txt").write_text("x", encoding="utf-8")
    res = run(odm.start_reconstruction(str(tmp_path), node, {"dsm": True}))
    assert res["task_id"] == "abc-123" and res["images_uploaded"] == 2
    call = CALLS[-1]
    assert call["path"] == "/task/new" and call["ctype"].startswith("multipart/form-data")
    assert b'"name": "dsm"' in call["body"] and b"jpgA" in call["body"] and b"notas" not in call["body"]


def test_start_reconstruction_valida_carpeta(node, tmp_path):
    assert "no existe" in run(odm.start_reconstruction(str(tmp_path / "nada"), node))["error"]
    assert "No se encontraron" in run(odm.start_reconstruction(str(tmp_path), node))["error"]


def test_status_y_list(node):
    assert run(odm.get_task_status("abc-123", node))["progress"] == 42
    assert run(odm.list_tasks(node)) == [{"uuid": "abc-123"}]


def test_cancel_y_remove_usan_formulario_urlencoded(node):
    assert run(odm.cancel_task("abc-123", node)) == {"success": True}
    assert CALLS[-1]["path"] == "/task/cancel" and "x-www-form-urlencoded" in CALLS[-1]["ctype"]
    assert run(odm.remove_task("abc-123", node)) == {"success": True}
    assert CALLS[-1]["path"] == "/task/remove"


def test_get_task_output_desde_una_linea(node):
    res = run(odm.get_task_output("abc-123", 3, node))
    assert res["lines"] == ["linea 3", "linea 4"] and res["from_line"] == 3


def test_download_outputs_extrae_sin_escapar_de_la_carpeta(node, tmp_path):
    out = tmp_path / "salida"
    res = run(odm.download_outputs("abc-123", str(out), node))
    assert res["files_extracted"] == 2
    assert (out / "odm_orthophoto" / "odm_orthophoto.tif").read_bytes() == b"tif"
    assert not (tmp_path / "escape.txt").exists()          # zip-slip neutralizado por zipfile


def test_errores_de_conexion_son_accionables():
    url = "http://127.0.0.1:9"                              # puerto sin servidor
    assert "No se pudo conectar" in run(odm.get_task_status("x", url))["error"]
    assert "No se pudo conectar" in run(odm.cancel_task("x", url))["error"]
    assert "No se pudo conectar" in run(odm.get_task_output("x", 0, url))["error"]
