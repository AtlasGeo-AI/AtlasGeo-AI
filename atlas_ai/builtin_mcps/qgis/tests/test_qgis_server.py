# ==============================================================================
# SCRIPT_ID: qgis_mcp_tests
# DESCRIPTION: Tests del MCP de QGIS sin QGIS: se sustituye la conexion TCP por
#   un cliente falso y se comprueba desempaquetado de respuestas, reintentos,
#   confirmacion de acciones destructivas y guardado de scripts.
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento de _send y de las tools"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path

import pytest

QGIS_DIR = Path(__file__).resolve().parents[1]        # .../builtin_mcps/qgis
def _load_isolated(pkg_dir: Path, modname: str):
    """Importa un MCP cuyo paquete interno se llama `src` sin pisar el `src` de otro MCP."""
    saved = {k: v for k, v in sys.modules.items() if k == "src" or k.startswith("src.")}
    for k in saved:
        del sys.modules[k]
    sys.path.insert(0, str(pkg_dir))
    try:
        return importlib.import_module(modname)
    finally:
        sys.path.remove(str(pkg_dir))
        for k in [k for k in sys.modules if k == "src" or k.startswith("src.")]:
            del sys.modules[k]
        sys.modules.update(saved)


try:
    q = _load_isolated(QGIS_DIR, "src.mcp_qgis.server")
except ImportError as exc:  # pragma: no cover
    pytest.skip(f"mcp no disponible: {exc}", allow_module_level=True)


def run(coro):
    return asyncio.run(coro)


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent = []

    async def send_command(self, command_type, params):
        self.sent.append((command_type, params))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture()
def fake(monkeypatch):
    def install(*replies):
        c = FakeClient(replies)

        async def get_conn():
            return c

        async def noop():
            return None

        async def nosleep(_):
            return None

        monkeypatch.setattr(q, "get_qgis_connection", get_conn)
        monkeypatch.setattr(q, "_invalidate_connection", noop)
        monkeypatch.setattr(q.asyncio, "sleep", nosleep)
        monkeypatch.setattr(q, "_first_successful_connection", True)
        return c

    return install


def test_send_devuelve_el_resultado_desempaquetado(fake):
    c = fake({"status": "success", "result": {"layers": 3}})
    assert run(q._send("get_project_context", {})) == {"layers": 3}
    assert c.sent == [("get_project_context", {})]


def test_send_convierte_error_de_qgis_en_excepcion(fake):
    fake({"status": "error", "message": "algoritmo no existe"})
    with pytest.raises(RuntimeError, match="algoritmo no existe"):
        run(q._send("run_processing", {}))


def test_send_reintenta_ante_error_de_conexion_y_se_recupera(fake):
    c = fake(ConnectionResetError("roto"), {"status": "success", "result": {"ok": True}})
    assert run(q._send("ping")) == {"ok": True}
    assert len(c.sent) == 2


def test_send_agota_reintentos_y_propaga(fake):
    n = q._MAX_RETRIES
    fake(*[ConnectionResetError("roto")] * n)
    with pytest.raises(ConnectionResetError):
        run(q._send("ping"))


def test_remove_layer_cancelado_no_envia_nada(fake, monkeypatch):
    c = fake()

    async def no(ctx, msg):
        return False

    monkeypatch.setattr(q, "_confirm_destructive", no)
    out = run(q.remove_layer(None, "capa_1"))
    assert out["status"] == "cancelled" and c.sent == []


def test_remove_layer_confirmado_se_envia(fake, monkeypatch):
    c = fake({"status": "success", "result": {"removed": "capa_1"}})

    async def si(ctx, msg):
        return True

    monkeypatch.setattr(q, "_confirm_destructive", si)
    assert run(q.remove_layer(None, "capa_1")) == {"removed": "capa_1"}
    assert c.sent[0][0] == "remove_layer"


def test_delete_file_exige_confirmacion(fake, monkeypatch):
    c = fake()

    async def no(ctx, msg):
        return False

    monkeypatch.setattr(q, "_confirm_destructive", no)
    assert run(q.delete_file(None, "D:/x.tif"))["status"] == "cancelled"
    assert c.sent == []


def test_execute_code_guarda_el_script_y_reporta(fake, monkeypatch, tmp_path):
    c = fake({"status": "success", "result": {"stdout": "hola"}})
    monkeypatch.setattr(q, "GENERATED_SCRIPTS_PATH", tmp_path / "qgis")
    out = run(q.execute_code("print('hola')"))
    saved = list((tmp_path / "qgis").glob("qgis_script_*.py"))
    assert len(saved) == 1 and saved[0].read_text(encoding="utf-8") == "print('hola')"
    assert "Script guardado" in out["_file_saved_status"]
    assert c.sent[0] == ("execute_code", {"code": "print('hola')"})


def test_las_tools_conservan_su_descripcion():
    """Regresion: un import antes del docstring dejaba execute_code sin descripcion MCP."""
    tools = {t.name: t for t in run(q.mcp.list_tools())}
    for name in ("execute_code", "run_processing", "remove_layer", "delete_file"):
        assert name in tools and (tools[name].description or "").strip(), name


# ---- herramientas curadas, carga automatica de salidas y avisos de "ya existe una tool" ------------------
def test_code_hints_detectan_lo_que_ya_es_una_tool():
    q._CODE_CALLS["n"] = 0
    hints = q._code_hints("processing.run('gdal:cliprasterbymasklayer', {})\nQgsProject.instance().addMapLayer(l)\nl.setRenderer(r)")
    text = " ".join(hints)
    assert "run_processing('gdal:cliprasterbymasklayer'" in text
    assert "load_layer_from_path" in text and "set_raster_style" in text


def test_run_processing_carga_las_salidas_en_el_proyecto(monkeypatch, tmp_path):
    out = tmp_path / "ndvi.tif"
    out.write_bytes(b"x")
    calls = []

    async def fake_send(cmd, params=None):
        calls.append(cmd)
        if cmd == "run_processing":
            return {"algorithm": "gdal:rastercalculator", "output": {"OUTPUT": str(out), "NOTA": "texto"}}
        return {"status": "success", "layer_id": "lyr_1", "name": params["name"]}

    monkeypatch.setattr(q, "_send", fake_send)
    res = run(q.run_processing("gdal:rastercalculator", {"EXPRESSION": "A"}))
    assert res["loaded_layers"][0]["layer_id"] == "lyr_1"
    assert calls == ["run_processing", "load_layer_from_path"]
    calls.clear()
    res = run(q.run_processing("gdal:rastercalculator", {}, load_outputs=False))
    assert "loaded_layers" not in res and calls == ["run_processing"]


def test_herramientas_curadas_estan_registradas_y_envian_codigo_fijo(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append((cmd, params))
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(q, "_send", fake_send)
    for name in ("zoom_to_layer", "set_raster_style", "get_raster_info", "load_layers", "export_map_image"):
        assert hasattr(q, name)
    assert run(q.set_raster_style("abc", mode="rgb", bands=[4, 3, 2])) == {"status": "ok"}
    cmd, params = sent[-1]
    assert cmd == "execute_code" and "QgsMultiBandColorRenderer" in params["code"] and '"abc"' in params["code"]
    assert "error" in run(q.set_raster_style("abc", mode="otro"))
