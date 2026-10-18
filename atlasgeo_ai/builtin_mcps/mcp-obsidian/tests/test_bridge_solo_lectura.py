# ==============================================================================
# SCRIPT_ID: obsidian_bridge_solo_lectura_tests
# DESCRIPTION: El puente Obsidian es de SOLO LECTURA: no reenvia herramientas de
#   escritura, no deja pasar rutas fuera de la carpeta conectada, oculta las
#   herramientas de escritura en tools/list y sobrevive a mensajes malformados y
#   cortes de red (probado de punta a punta con un plugin simulado).
# INPUTS: {}
# OUTPUTS: {"asserts": "politica de solo lectura y robustez"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

BRIDGE = Path(__file__).resolve().parents[1] / "obsidian_mcp_bridge.py"
_spec = importlib.util.spec_from_file_location("obsidian_bridge_under_test", BRIDGE)
bridge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bridge)


@pytest.fixture(autouse=True)
def solo_lectura(monkeypatch):
    monkeypatch.delenv("OBSIDIAN_ALLOW_WRITE", raising=False)


@pytest.mark.parametrize("nombre", [
    "write_file", "create_note", "delete_note", "append_to_note", "patch_note", "moveFile",
    "rename-note", "updateFrontmatter", "obsidian_edit_note", "execute_command", "replace_in_file",
])
def test_herramientas_de_escritura_bloqueadas(nombre):
    assert bridge.is_write_tool(nombre)
    msg = bridge.guard_request({"method": "tools/call", "params": {"name": nombre, "arguments": {}}})
    assert msg and "SOLO LECTURA" in msg


@pytest.mark.parametrize("nombre", ["search_vault", "read_note", "list_vault_files", "get_note", "searchNotes"])
def test_herramientas_de_lectura_pasan(nombre):
    assert bridge.guard_request({"method": "tools/call", "params": {"name": nombre, "arguments": {"query": "x"}}}) is None


def test_allow_write_explicito_desbloquea(monkeypatch):
    monkeypatch.setenv("OBSIDIAN_ALLOW_WRITE", "1")
    assert bridge.guard_request({"method": "tools/call", "params": {"name": "write_file", "arguments": {}}}) is None


@pytest.mark.parametrize("ruta", [
    "../../etc/passwd", "..\\..\\Windows\\win.ini", "notas/../../secreto.md", "/etc/passwd",
    "C:\\Users\\x\\.ssh\\id_rsa", "C:/Windows/win.ini", "~/secreto", "\\\\servidor\\share\\f.md",
])
def test_rutas_que_salen_de_la_carpeta_se_rechazan(ruta):
    msg = bridge.guard_request({"method": "tools/call", "params": {"name": "read_note", "arguments": {"path": ruta}}})
    assert msg and "sale de la carpeta" in msg


def test_ruta_anidada_en_argumentos_tambien_se_rechaza():
    args = {"items": [{"file": "ok.md"}, {"file": "../fuera.md"}]}
    assert bridge.guard_request({"method": "tools/call", "params": {"name": "read_note", "arguments": args}})


@pytest.mark.parametrize("ruta", ["Proyectos/nota.md", "a b/c.md", "nota..final.md", "carpeta/..hidden"])
def test_rutas_relativas_normales_pasan(ruta):
    assert bridge.guard_request({"method": "tools/call", "params": {"name": "read_note", "arguments": {"path": ruta}}}) is None


def test_consulta_con_puntos_no_es_ruta():
    msg = bridge.guard_request({"method": "tools/call", "params": {"name": "search_vault", "arguments": {"query": "../ruta"}}})
    assert msg is None


def test_tools_list_oculta_escritura():
    resp = {"jsonrpc": "2.0", "id": 1, "result": {"tools": [{"name": "read_note"}, {"name": "write_file"}, {"name": "deleteNote"}]}}
    out = bridge.filter_tools_list(resp)
    assert [t["name"] for t in out["result"]["tools"]] == ["read_note"]


def test_filtro_tolera_respuestas_raras():
    for raro in (None, [], {"result": None}, {"result": {"tools": "x"}}, {"result": {"tools": [1, None]}}):
        bridge.filter_tools_list(raro)


# ----------------------------- de punta a punta -----------------------------

class _Plugin(BaseHTTPRequestHandler):
    recibidos: list = []
    modo = "ok"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        msg = json.loads(self.rfile.read(n))
        _Plugin.recibidos.append(msg)
        if _Plugin.modo == "cortar":
            self.connection.close()
            return
        if msg.get("method") == "tools/list":
            body = {"jsonrpc": "2.0", "id": msg["id"], "result": {"tools": [{"name": "read_note"}, {"name": "write_file"}]}}
        else:
            body = {"jsonrpc": "2.0", "id": msg.get("id"), "result": {"ok": True}}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def plugin():
    _Plugin.recibidos = []
    _Plugin.modo = "ok"
    srv = HTTPServer(("127.0.0.1", 0), _Plugin)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/mcp"
    srv.shutdown()


def _correr(url: str, lineas: list[str]) -> list[dict]:
    env = {**os.environ, "OBSIDIAN_BEARER_TOKEN": "tok"}
    env.pop("OBSIDIAN_ALLOW_WRITE", None)
    proc = subprocess.run(
        [sys.executable, "-I", str(BRIDGE), url], input="\n".join(lineas) + "\n",
        capture_output=True, text=True, encoding="utf-8", timeout=60, env=env,
    )
    assert proc.returncode == 0, proc.stderr
    return [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]


def test_e2e_escritura_y_fuga_no_llegan_al_plugin(plugin):
    out = _correr(plugin, [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "write_file", "arguments": {"path": "a.md", "content": "x"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "read_note", "arguments": {"path": "../../secreto"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "read_note", "arguments": {"path": "ok.md"}}}),
    ])
    por_id = {m["id"]: m for m in out}
    assert "error" in por_id[1] and "error" in por_id[2]
    assert [t["name"] for t in por_id[3]["result"]["tools"]] == ["read_note"]
    assert por_id[4]["result"] == {"ok": True}
    metodos = [(m.get("method"), (m.get("params") or {}).get("name")) for m in _Plugin.recibidos]
    assert ("tools/call", "write_file") not in metodos
    assert metodos.count(("tools/call", "read_note")) == 1


def test_e2e_mensajes_malformados_no_matan_el_puente(plugin):
    out = _correr(plugin, ["5", "null", "[1,2]", '"texto"', "{no json", json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"})])
    assert out and out[-1]["id"] == 9 and out[-1]["result"] == {"ok": True}


def test_e2e_conexion_cortada_a_mitad_devuelve_error_y_sigue_vivo(plugin):
    _Plugin.modo = "cortar"
    out = _correr(plugin, [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
    ])
    assert [m["id"] for m in out] == [1, 2] and all("error" in m for m in out)
