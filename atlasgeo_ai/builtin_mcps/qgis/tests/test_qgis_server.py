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

    async def send_command(self, command_type, params, timeout=None):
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

        async def noop(*a, **k):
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

    async def no(ctx, msg, confirm=False):
        return False

    monkeypatch.setattr(q, "_confirm_destructive", no)
    out = run(q.remove_layer(None, "capa_1"))
    assert out["status"] == "cancelled" and c.sent == []


def test_remove_layer_confirmado_se_envia(fake, monkeypatch):
    c = fake({"status": "success", "result": {"removed": "capa_1"}})

    async def si(ctx, msg, confirm=False):
        return True

    monkeypatch.setattr(q, "_confirm_destructive", si)
    assert run(q.remove_layer(None, "capa_1")) == {"removed": "capa_1"}
    assert c.sent[0][0] == "remove_layer"


def test_delete_file_exige_confirmacion(fake, monkeypatch):
    c = fake()

    async def no(ctx, msg, confirm=False):
        return False

    monkeypatch.setattr(q, "_confirm_destructive", no)
    assert run(q.delete_file(None, "D:/x.tif"))["status"] == "cancelled"
    assert c.sent == []


def test_sin_elicitation_falla_cerrado_y_exige_confirm_explicito(fake):
    """Claude Code no soporta elicitation: sin confirm=True NO se borra nada."""
    c = fake({"status": "success", "result": {"status": "success"}})
    assert run(q.delete_file(None, "D:/x.qgz"))["status"] == "cancelled"
    assert run(q.remove_layer(None, "capa_1"))["status"] == "cancelled"
    assert c.sent == []
    assert run(q.delete_file(None, "D:/x.qgz", confirm=True)) == {"status": "success"}
    assert c.sent == [("delete_file", {"path": "D:/x.qgz", "confirm": True})]


def test_con_elicitation_manda_la_respuesta_del_usuario_no_el_parametro(fake):
    class Resp:
        action = "decline"
        data = None

    class Ctx:
        async def elicit(self, message, schema):
            return Resp()

    c = fake()
    assert run(q.delete_file(Ctx(), "D:/x.qgz", confirm=True))["status"] == "cancelled"
    assert c.sent == []


# ---- timeouts, errores de negocio y reintentos ------------------------------------------------------------
def test_error_de_negocio_en_result_se_lanza(fake):
    fake({"status": "success", "result": {"error": "Layer not found: x"}})
    with pytest.raises(RuntimeError, match="Layer not found"):
        run(q._send("remove_layer", {"layer_id": "x"}))


def test_error_de_ejecucion_incluye_traceback(fake):
    fake({"status": "success", "result": {"error": "Error de ejecucion: boom", "traceback": "Traceback...\nNameError"}})
    with pytest.raises(RuntimeError, match="NameError"):
        run(q._send("execute_code", {"code": "x"}))


def test_no_idempotentes_no_se_reenvian_tras_corte(fake):
    for cmd in ("execute_code", "run_processing", "save_project", "delete_file"):
        c = fake(ConnectionResetError("roto"), {"status": "success", "result": {"ok": True}})
        with pytest.raises(ConnectionResetError):
            run(q._send(cmd, {}))
        assert len(c.sent) == 1, cmd


def test_timeout_no_se_reintenta_ni_deja_conexion(fake, monkeypatch):
    c = fake(TimeoutError("lento"), {"status": "success", "result": {"ok": True}})
    invalidated = []

    async def inval(client=None):
        invalidated.append(client)

    monkeypatch.setattr(q, "_invalidate_connection", inval)
    with pytest.raises(TimeoutError):
        run(q._send("ping"))
    assert len(c.sent) == 1 and invalidated == [c]


def test_timeouts_por_comando():
    assert q._timeout_for("run_processing") == q.TIMEOUT_LONG
    assert q._timeout_for("ping") == q.TIMEOUT_DEFAULT
    assert q._is_idempotent("get_project_context") and not q._is_idempotent("execute_code")


# ---- cliente real contra un servidor TCP falso -------------------------------------------------------------
def _frame(obj):
    import json
    import struct

    data = json.dumps(obj).encode()
    return struct.pack(">I", len(data)) + data


async def _fake_server(handler):
    return await asyncio.start_server(handler, "127.0.0.1", 0)


def test_cliente_timeout_cierra_la_conexion_y_lanza(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    """Una respuesta tardia nunca debe leerse como la del comando siguiente."""
    import struct

    async def scenario():
        async def handler(reader, writer):
            await reader.readexactly(struct.unpack(">I", await reader.readexactly(4))[0])
            await asyncio.sleep(0.5)                       # responde tarde
            writer.write(_frame({"status": "success", "result": {"late": True}}))
            await writer.drain()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = q.QgisMCPClient(host="127.0.0.1", port=port)
        assert await client.connect()
        with pytest.raises(TimeoutError):
            await client.send_command("ping", {}, timeout=0.1)
        assert client.writer is None and client.reader is None
        with pytest.raises(ConnectionError):               # no hay socket del que leer la respuesta tardia
            await client.send_command("ping", {}, timeout=0.1)
        srv.close()

    run(scenario())


def test_cliente_serializa_peticiones_concurrentes(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    import struct

    async def scenario():
        async def handler(reader, writer):
            while True:
                try:
                    n = struct.unpack(">I", await reader.readexactly(4))[0]
                    import json

                    cmd = json.loads(await reader.readexactly(n))
                except asyncio.IncompleteReadError:
                    return
                await asyncio.sleep(0.05)
                writer.write(_frame({"status": "success", "result": {"echo": cmd["params"]["i"]}}))
                await writer.drain()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = q.QgisMCPClient(host="127.0.0.1", port=port)
        assert await client.connect()
        outs = await asyncio.gather(*(client.send_command("x", {"i": i}, timeout=5) for i in range(6)))
        assert [o["result"]["echo"] for o in outs] == list(range(6))     # cada uno recibe SU respuesta
        await client.disconnect()
        srv.close()

    run(scenario())


# ---- scripts persistidos y comandos internos del gateway -------------------------------------------------------
def test_scripts_distintos_con_mismo_reason_no_se_versionan_como_uno(fake, strict, monkeypatch):
    _aislar_cerebro(monkeypatch)
    c = fake(*({"status": "success", "result": {"n": 1}} for _ in range(2)))
    reason = "calculo sintetico largo que ninguna herramienta curada cubre"
    otro = LARGO.replace("* 2", "* 3")
    a = run(q.execute_code(LARGO, reason=reason))
    b = run(q.execute_code(otro, reason=reason))
    assert a["script"]["saved"] is True and b["script"]["saved"] is True
    assert a["script"]["script_id"] != b["script"]["script_id"]
    assert len(list((strict / "qgis").glob("*.py"))) == 2
    assert not list((strict / "qgis").glob("_versions/*"))
    assert c.sent[0][0] == "execute_code"


def test_script_name_explicito_define_el_id(fake, strict, monkeypatch):
    _aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"n": 1}})
    out = run(q.execute_code(LARGO, reason="calculo sintetico largo que ninguna herramienta cubre", script_name="Mi Calculo NDVI"))
    assert out["script"]["script_id"] == "qgis_mi_calculo_ndvi"


def test_reason_gateway_no_persiste(fake, strict, monkeypatch):
    registered = _aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"n": 1}})
    out = run(q.execute_code(LARGO, reason="gateway: validate_script"))
    assert "script" not in out and not (strict / "qgis").exists() and registered == []


# ---- read_skill: sin path traversal ----------------------------------------------------------------------------
def test_read_skill_rechaza_traversal_y_no_md(monkeypatch, tmp_path):
    base = tmp_path / "skills"
    base.mkdir()
    (base / "ok.md").write_text("hola", encoding="utf-8")
    (tmp_path / "secreto.md").write_text("no", encoding="utf-8")
    (tmp_path / "datos.txt").write_text("no", encoding="utf-8")
    monkeypatch.setattr(q, "PATH_SKILLS", str(base))
    monkeypatch.setattr(q, "USER_SKILLS_PATH", str(tmp_path / "vacio"))
    assert run(q.read_skill("ok.md"))["instructions"] == "hola"
    for bad in ("../secreto.md", "..\\secreto.md", str(tmp_path / "secreto.md"), "../datos.txt", "ok"):
        assert "error" in run(q.read_skill(bad)), bad


def test_config_tolera_puerto_no_numerico(monkeypatch):
    monkeypatch.setenv("QGIS_MCP_PORT", "abc")
    monkeypatch.setenv("QGIS_MCP_TIMEOUT", "")
    cfg = _load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.PORT == 9876 and cfg.TIMEOUT_DEFAULT == 30.0
    monkeypatch.setenv("QGIS_MCP_PORT", "9999")
    monkeypatch.setenv("QGIS_MCP_TIMEOUT", "45")
    cfg = _load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.PORT == 9999 and cfg.TIMEOUT_DEFAULT == 45.0



def _aislar_cerebro(monkeypatch):
    """El guardado registra en el cerebro y lanza graphify: en tests no se toca el perfil real."""
    from atlasgeo_ai.tools import graphify_mgr, knowledge, script_registry

    calls = []
    monkeypatch.setattr(knowledge, "register_validated", lambda sid, path, meta=None: calls.append(sid) or {"estado": "ok"})
    monkeypatch.setattr(graphify_mgr, "schedule_update", lambda *a, **k: {"estado": "omitido"})
    monkeypatch.setattr(script_registry, "record_created", lambda *a, **k: None)
    return calls


LARGO = chr(10).join(f"x{i} = {i} * 2" for i in range(25)) + chr(10) + "_result = {'n': x24}"


def test_execute_code_solo_guarda_lo_sustancial_y_no_repetido(fake, strict, monkeypatch):
    registered = _aislar_cerebro(monkeypatch)
    c = fake(*({"status": "success", "result": {"n": 48}} for _ in range(3)))
    reason = "calculo sintetico largo que ninguna herramienta curada cubre"

    corto = run(q.execute_code("a = 1" + chr(10) + "_result = {'a': a}", reason=reason))       # < 20 lineas: no se guarda
    assert "script" not in corto and not (strict / "qgis").exists()

    out = run(q.execute_code(LARGO, reason=reason))
    assert out["script"]["saved"] is True and c.sent[-1][0] == "execute_code"
    saved = list((strict / "qgis").glob("*.py"))
    assert len(saved) == 1 and "# SCRIPT_ID:" in saved[0].read_text(encoding="utf-8")
    assert registered == [out["script"]["script_id"]]                                # quedo en el cerebro

    otra = run(q.execute_code(LARGO, reason="otro motivo distinto para el mismo codigo"))   # mismo codigo
    assert otra["script"]["saved"] is False       # mismo codigo => mismo id: no se reescribe ni se versiona
    assert otra["script"].get("script_id") == out["script"]["script_id"]
    assert len(list((strict / "qgis").glob("*.py"))) == 1


def test_execute_code_fallido_no_se_guarda(fake, strict, monkeypatch):
    _aislar_cerebro(monkeypatch)
    fake({"status": "success", "result": {"error": "Error de ejecucion: NameError"}})
    with pytest.raises(RuntimeError, match="NameError"):
        run(q.execute_code(LARGO, reason="calculo sintetico largo que ninguna herramienta cubre"))
    assert not (strict / "qgis").exists()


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
    assert cmd == "execute_code" and "QgsMultiBandColorRenderer" in params["code"] and "'abc'" in params["code"]
    assert "error" in run(q.set_raster_style("abc", mode="otro"))


# ---- rechazo de codigo delegable, `reason` obligatorio y herramientas nuevas ---------------------------------
@pytest.fixture
def strict(monkeypatch, tmp_path):
    monkeypatch.delenv("ATLASGEO_QGIS_STRICT", raising=False)
    monkeypatch.setattr(q, "DIR_LOG", tmp_path / "logs")
    monkeypatch.setattr(q, "GENERATED_SCRIPTS_PATH", tmp_path / "qgis")
    q._CODE_CALLS["n"] = 0
    return tmp_path


REASON = "run_processing no cubre esta operacion porque necesito una logica propia"


@pytest.mark.parametrize("code, tool", [
    ("processing.run('native:buffer', {'INPUT': a, 'DISTANCE': 5, 'OUTPUT': 'x.gpkg'})", "run_processing"),
    ("l = QgsRasterLayer('D:/a.tif', 'a')\nQgsProject.instance().addMapLayer(l)", "load_layer_from_path"),
    ("canvas.setExtent(l.extent())\ncanvas.refresh()", "zoom_to_layer"),
    ("l.setLabeling(QgsVectorLayerSimpleLabeling(s))\nl.setLabelsEnabled(True)", "set_vector_labels"),
    ("lay = QgsPrintLayout(QgsProject.instance())\nQgsLayoutExporter(lay).exportToPdf('a.pdf', s)", "export_qgis_layout"),
    ("QgsVectorFileWriter.writeAsVectorFormatV3(l, 'a.gpkg', ctx, opt)", "native:savefeatures"),
])
def test_codigo_que_ya_tiene_herramienta_se_rechaza(fake, strict, code, tool):
    c = fake({"status": "success"})
    out = run(q.execute_code(code, reason=REASON))
    assert out["status"] == "rejected" and any(tool in t for t in out["use_instead"])
    assert c.sent == []                                     # no llego a QGIS
    assert not (strict / "qgis").exists()                   # ni se guardo como script
    assert "rejected_delegable" in (strict / "logs" / "qgis_execute_code.jsonl").read_text(encoding="utf-8")


def test_codigo_con_logica_propia_pasa_si_trae_reason(fake, strict):
    c = fake({"status": "success", "result": {"total": 3}})
    code = "tot = 0\nfor f in lyr.getFeatures():\n    tot += f['ha']\nprocessing.run('native:buffer', {})\n_result = tot"
    out = run(q.execute_code(code, reason=REASON))
    assert out.get("status") != "rejected" and c.sent[0][0] == "execute_code"


@pytest.mark.parametrize("reason", ["", "   ", "no existe", "ultimo recurso"])
def test_execute_code_exige_reason(fake, strict, reason):
    c = fake({"status": "success"})
    out = run(q.execute_code("x = 1 + 1\n_result = x", reason=reason))
    assert out["status"] == "rejected" and "reason" in out["error"] and c.sent == []


def test_modo_no_estricto_deja_pasar(fake, strict, monkeypatch):
    monkeypatch.setenv("ATLASGEO_QGIS_STRICT", "0")
    c = fake({"status": "success"})
    out = run(q.execute_code("processing.run('native:buffer', {})"))
    assert out.get("status") != "rejected" and c.sent


def test_capa_en_memoria_no_se_confunde_con_cargar_un_archivo():
    assert q._delegable_tools("l = QgsVectorLayer('Point?crs=EPSG:4326', 'tmp', 'memory')\nQgsProject.instance().addMapLayer(l)") == []


@pytest.fixture()
def ws(monkeypatch, tmp_path):
    """Workspace de prueba: la guarda de rutas solo deja escribir dentro de el."""
    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("QGIS_MCP_ALLOWED_ROOTS", str(root))
    monkeypatch.setattr(q.outguard, "allowed_roots", lambda: [root.resolve()])
    return root


def test_herramientas_nuevas_generan_codigo_valido_y_validan_entradas(monkeypatch, ws):
    import ast

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(params["code"])
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(q, "_send", fake_send)
    run(q.set_vector_labels("id1", field="nombre", expression=False, enabled=True))
    run(q.set_vector_labels("id1", enabled=False))
    run(q.export_qgis_layout(str(ws / "out" / "a.pdf"), title="Mapa", layer_ids=["id1"], scale=25000))
    run(q.export_qgis_layout(str(ws / "out" / "a.png")))
    run(q.set_raster_style("id2", mode="pseudocolor", bands=[1]))      # sin min/max: no debe emitir `null`
    assert len(sent) == 5
    for code in sent:
        ast.parse(code)
        assert " null" not in code and " true" not in code and " false" not in code
    assert "error" in run(q.export_qgis_layout(str(ws / "a.pdf"), orientation="diagonal"))


def test_export_layers_to_gpkg_genera_codigo_valido_y_valida_entradas(monkeypatch, ws):
    import ast

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(params["code"])
        return {"result": {"status": "ok"}}

    monkeypatch.setattr(q, "_send", fake_send)
    final = ws / "out" / "final.gpkg"
    run(q.export_layers_to_gpkg(str(final), [{"layer_id": "a1", "name": "NDWI"}, {"path": "x.shp", "name": "NBR"}], overwrite=True))
    assert len(sent) == 1
    ast.parse(sent[0])
    assert repr(str(final.resolve())) in sent[0] and "CreateOrOverwriteLayer" in sent[0]
    assert "error" in run(q.export_layers_to_gpkg(str(final), []))


# ---- guarda de rutas de escritura, carpeta de salida y exito falso (auditoria QGIS) ---------------------------
def test_run_processing_rechaza_salidas_fuera_del_workspace(monkeypatch, ws, tmp_path):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {"algorithm": "native:buffer", "output": {}}

    monkeypatch.setattr(q, "_send", fake_send)
    with pytest.raises(RuntimeError, match="fuera de los workspaces"):
        run(q.run_processing("native:buffer", {"INPUT": "a", "OUTPUT": str(tmp_path / "otro" / "x.gpkg")}))
    assert sent == []                                              # nunca llego a QGIS


def test_run_processing_crea_la_carpeta_y_detecta_salida_no_creada(monkeypatch, ws):
    out = ws / "nueva" / "carpeta" / "r.tif"

    async def fake_send(cmd, params=None):
        return {"algorithm": "gdal:cliprasterbyextent", "output": {"OUTPUT": str(out)}}   # dice exito, no escribe

    monkeypatch.setattr(q, "_send", fake_send)
    with pytest.raises(RuntimeError, match="NO creo la salida"):
        run(q.run_processing("gdal:cliprasterbyextent", {"INPUT": "a", "OUTPUT": str(out)}))
    assert out.parent.is_dir()                                     # la carpeta de salida si se creo


def test_run_processing_deja_pasar_temporales_y_salidas_validas(monkeypatch, ws):
    async def fake_send(cmd, params=None):
        return {"algorithm": "native:buffer", "output": {"OUTPUT": "Buffered_x"}}

    monkeypatch.setattr(q, "_send", fake_send)
    for value in ("TEMPORARY_OUTPUT", "memory:", "postgres:dbname=x"):
        assert run(q.run_processing("native:buffer", {"INPUT": "a", "OUTPUT": value}, load_outputs=False))["output"]


def test_save_project_y_exportes_respetan_la_guarda(monkeypatch, ws, tmp_path):
    called = []

    async def fake_send(cmd, params=None):
        called.append(cmd)
        return {"result": {"status": "ok"}, "status": "success"}

    monkeypatch.setattr(q, "_send", fake_send)
    fuera = str(tmp_path / "fuera" / "p.qgz")
    assert run(q.save_project(fuera))["status"] == "error"
    assert "error" in run(q.export_map_image(str(tmp_path / "fuera" / "m.png")))
    assert "error" in run(q.export_qgis_layout(str(tmp_path / "fuera" / "l.pdf")))
    assert "error" in run(q.export_layers_to_gpkg(str(tmp_path / "fuera" / "g.gpkg"), [{"layer_id": "a", "name": "n"}]))
    assert called == [] and not (tmp_path / "fuera").exists()
    assert run(q.save_project(str(ws / "p.qgz")))["status"] == "success"          # dentro del workspace pasa


def test_sin_workspace_ni_raices_no_se_escribe_nada(monkeypatch, tmp_path):
    monkeypatch.setattr(q.outguard, "allowed_roots", lambda: [])
    with pytest.raises(q.outguard.PathAccessError, match="ningun workspace"):
        q.outguard.confine(str(tmp_path / "x.tif"))


def _crs_send(sent, geographic):
    async def fake_send(cmd, params=None):
        sent.append(cmd)
        if cmd == "execute_code":
            return {"result": {"authid": "EPSG:4326" if geographic else "EPSG:32718", "geographic": geographic}}
        return {"algorithm": "native:buffer", "output": {"OUTPUT": "Buffered_1"}}
    return fake_send


def test_buffer_en_grados_se_rechaza_y_en_metros_pasa(monkeypatch):
    sent = []
    monkeypatch.setattr(q, "_send", _crs_send(sent, geographic=True))
    with pytest.raises(RuntimeError, match="GRADOS"):
        run(q.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000, "OUTPUT": "TEMPORARY_OUTPUT"}))
    assert "run_processing" not in sent
    # distancia pequena (grados plausibles), confirmacion explicita o CRS proyectado: pasan
    assert run(q.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 0.01}, load_outputs=False))["output"]
    assert run(q.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000}, load_outputs=False, confirm_geographic=True))["output"]
    monkeypatch.setattr(q, "_send", _crs_send(sent, geographic=False))
    assert run(q.run_processing("native:buffer", {"INPUT": "capa", "DISTANCE": 1000}, load_outputs=False))["output"]


def test_busqueda_pone_los_algoritmos_nativos_primero(monkeypatch):
    async def fake_send(cmd, params=None):
        return [{"id": "gdal:buffervectors"}, {"id": "grass:v.buffer"}, {"id": "native:buffer"}, {"id": "qgis:variabledistancebuffer"}]

    monkeypatch.setattr(q, "_send", fake_send)
    ids = [a["id"] for a in run(q.search_geoprocessing_tools("buffer"))]
    assert ids == ["native:buffer", "qgis:variabledistancebuffer", "gdal:buffervectors", "grass:v.buffer"]


def test_remove_temporary_layers_exige_confirmacion_y_el_plugin_la_registra(monkeypatch):
    from pathlib import Path

    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {"status": "success", "removed": 2}

    class NoElicit:
        async def elicit(self, **kw):
            raise RuntimeError("sin elicitation")

    monkeypatch.setattr(q, "_send", fake_send)
    assert run(q.remove_temporary_layers(NoElicit()))["status"] == "cancelled" and sent == []
    assert run(q.remove_temporary_layers(NoElicit(), confirm=True))["removed"] == 2
    src = (Path(q.__file__).resolve().parents[2] / "plugin_mcp_qgis" / "mcp_plugin.py").read_text(encoding="utf-8")
    assert '"remove_temporary_layers": self.remove_temporary_layers' in src and '"is_temporary"' in src


def test_list_active_tasks_vacio_devuelve_estructura(monkeypatch):
    async def fake_send(cmd, params=None):
        return []

    monkeypatch.setattr(q, "_send", fake_send)
    assert run(q.list_active_tasks()) == {"tasks": [], "count": 0}


def test_recorte_con_mascara_enorme_se_rechaza_antes_de_ejecutar(monkeypatch, ws):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        if cmd == "execute_code":
            return {"result": {"estimate": {"width": 100000, "height": 100000, "gb": 37.2}}}
        return {"algorithm": "gdal:cliprasterbymasklayer", "output": {}}

    monkeypatch.setattr(q, "_send", fake_send)
    params = {"INPUT": "ndvi_1", "MASK": "distritos_1", "CROP_TO_CUTLINE": True, "OUTPUT": str(ws / "c.tif")}
    with pytest.raises(RuntimeError, match="Recorte rechazado"):
        run(q.run_processing("gdal:cliprasterbymasklayer", params))
    assert "run_processing" not in sent                            # el recorte no se lanzo


# ---- Tanda B: token compartido, puerto unico, canal interno firmado, confirm en el plugin ---------------------
import json as _json
import struct as _struct
import types as _types
from unittest.mock import MagicMock as _MagicMock


@pytest.fixture()
def perfil(monkeypatch, tmp_path):
    """Perfil de usuario aislado (ATLASGEO_HOME) y sin variables de autenticacion heredadas."""
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    for var in ("QGIS_MCP_TOKEN", "QGIS_MCP_AUTH", "QGIS_MCP_PORT"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path / "perfil"


def test_config_token_y_puerto_se_leen_del_perfil(perfil, monkeypatch):
    cfg = _load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.read_token() == "" and cfg.resolve_port() == 9876 and cfg.auth_enabled() is True
    perfil.mkdir(parents=True)
    (perfil / "qgis_mcp_token").write_text("abc123\n", encoding="utf-8")
    (perfil / "qgis_mcp.json").write_text(_json.dumps({"port": 9911}), encoding="utf-8")
    assert cfg.read_token() == "abc123" and cfg.resolve_port() == 9911
    monkeypatch.setenv("QGIS_MCP_TOKEN", "desde_env")
    monkeypatch.setenv("QGIS_MCP_PORT", "9922")
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    cfg = _load_isolated(QGIS_DIR, "src.setting.config")
    assert cfg.read_token() == "desde_env" and cfg.resolve_port() == 9922 and cfg.auth_enabled() is False


def _handshake_scenario(monkeypatch, client_token):
    monkeypatch.setenv("QGIS_MCP_TOKEN", client_token)
    seen = []

    async def scenario():
        async def handler(reader, writer):
            n = _struct.unpack(">I", await reader.readexactly(4))[0]
            msg = _json.loads(await reader.readexactly(n))
            seen.append(msg)
            if msg.get("auth") == "secreto":
                writer.write(_frame({"status": "success", "result": {"authenticated": True}}))
                await writer.drain()
            else:
                writer.close()

        srv = await _fake_server(handler)
        port = srv.sockets[0].getsockname()[1]
        client = q.QgisMCPClient(host="127.0.0.1", port=port)
        ok = await client.connect()
        await client.disconnect()
        srv.close()
        return ok

    return run(scenario()), seen


def test_cliente_envia_token_en_el_handshake(perfil, monkeypatch):
    ok, seen = _handshake_scenario(monkeypatch, "secreto")
    assert ok is True and seen == [{"auth": "secreto"}]
    ok, seen = _handshake_scenario(monkeypatch, "otro")
    assert ok is False and seen == [{"auth": "otro"}]


def _plugin(monkeypatch):
    """Carga mcp_plugin.py con un QGIS/Qt de mentira (solo se prueba la logica de red/autenticacion)."""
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
    spec = importlib.util.spec_from_file_location(
        "mcp_plugin_under_test", QGIS_DIR / "plugin_mcp_qgis" / "mcp_plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _server_with_socket(plugin):
    srv = plugin.QgisMCPServer(port=1)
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


def test_plugin_genera_token_solo_usuario_y_lo_reutiliza(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    token = plugin._load_or_create_token()
    assert len(token) >= 32 and (perfil / "qgis_mcp_token").read_text(encoding="utf-8") == token
    assert plugin._load_or_create_token() == token
    plugin._write_port_file(9911)
    assert _json.loads((perfil / "qgis_mcp.json").read_text(encoding="utf-8"))["port"] == 9911
    plugin._remove_port_file()
    assert not (perfil / "qgis_mcp.json").exists()


def test_plugin_cierra_la_conexion_sin_token_valido(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"type": "execute_code", "params": {"code": "import os"}})   # sin handshake
    assert sock.disconnectFromHost.called and replies[-1]["message"] == "unauthorized"
    assert all(r.get("result", {}).get("ran") is None for r in replies)           # no se ejecuto nada

    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"auth": "token-incorrecto"})
    assert sock.disconnectFromHost.called and replies[-1]["status"] == "error"


def test_plugin_acepta_comandos_tras_el_handshake_correcto(perfil, monkeypatch):
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"auth": srv.token}, {"type": "ping", "params": {}})
    assert not sock.disconnectFromHost.called
    assert replies[0]["result"] == {"authenticated": True} and replies[1]["result"] == {"ran": "ping"}


def test_plugin_auth_desactivada_con_qgis_mcp_auth_0(perfil, monkeypatch):
    monkeypatch.setenv("QGIS_MCP_AUTH", "0")
    plugin = _plugin(monkeypatch)
    srv, sock, replies = _server_with_socket(plugin)
    _feed(srv, sock, {"type": "ping", "params": {}})
    assert not sock.disconnectFromHost.called and replies[0]["result"] == {"ran": "ping"}
    assert not (perfil / "qgis_mcp_token").exists()


def test_plugin_delete_file_exige_confirm_true(perfil, monkeypatch, tmp_path):
    plugin = _plugin(monkeypatch)
    srv = plugin.QgisMCPServer(port=1)
    f = tmp_path / "p.qgz"
    f.write_text("x", encoding="utf-8")
    assert "confirm" in srv.delete_file(str(f))["error"] and f.exists()
    assert "confirm" in srv.delete_file(str(f), confirm="true")["error"] and f.exists()
    assert srv.delete_file(str(f), confirm=True)["status"] == "success" and not f.exists()


def test_canal_interno_firmado_no_se_salta_con_prefijo_de_texto(monkeypatch, strict):
    code = "processing.run('native:buffer', {})"
    monkeypatch.setenv("ATLASGEO_INTERNAL_KEY", "clave-del-gateway")
    sig = q.internal_signature(code, "clave-del-gateway")
    assert q._is_internal_call(code, f"gateway:{sig}: validate_script") is True
    assert q._is_internal_call(code, "gateway: validate_script ejecuta el script") is False       # texto libre
    assert q._is_internal_call(code + " ", f"gateway:{sig}: x") is False                          # firma de otro codigo
    assert q._is_internal_call(code, "otro motivo cualquiera") is False


def test_canal_interno_modo_compatible_sin_clave(monkeypatch, strict):
    monkeypatch.delenv("ATLASGEO_INTERNAL_KEY", raising=False)
    assert q._is_internal_call("x = 1", "gateway: validate_script") is True                       # gateway sin actualizar
    monkeypatch.setenv("ATLASGEO_QGIS_LEGACY_GATEWAY", "0")
    assert q._is_internal_call("x = 1", "gateway: validate_script") is False


def test_execute_code_con_firma_valida_salta_los_filtros(fake, strict, monkeypatch):
    monkeypatch.setenv("ATLASGEO_INTERNAL_KEY", "k")
    c = fake({"status": "success", "result": {"ok": True}})
    code = "processing.run('native:buffer', {})"
    out = run(q.execute_code(code, reason=f"gateway:{q.internal_signature(code, 'k')}: ejecuta"))
    assert out.get("status") != "rejected" and c.sent[0][0] == "execute_code"
    out = run(q.execute_code(code, reason="gateway: me salto los filtros"))
    assert out["status"] == "rejected"


def test_load_postgis_layer_envia_la_conexion_guardada_en_qgis_y_nunca_credenciales(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append((cmd, params))
        return {"status": "success", "layer_id": "lyr_pg", "name": params["name"]}

    monkeypatch.setattr(q, "_send", fake_send)
    res = run(q.load_postgis_layer("prueba12", "atlas_t2", "parcelas", sql="uso = 'bosque'"))
    assert res["layer_id"] == "lyr_pg"
    cmd, params = sent[0]
    assert cmd == "load_postgis_layer" and params["connection"] == "prueba12" and params["name"] == "atlas_t2.parcelas"
    assert params["sql"] == "uso = 'bosque'" and not any("pass" in k for k in params)


def test_load_postgis_layer_rechaza_nombres_y_filtros_peligrosos_sin_llamar_a_qgis(monkeypatch):
    sent = []

    async def fake_send(cmd, params=None):
        sent.append(cmd)
        return {}

    monkeypatch.setattr(q, "_send", fake_send)
    for kwargs in ({"table": 'p"; DROP TABLE x; --'}, {"schema": "a;b"}, {"connection": "x' OR '1"}, {"sql": "1=1; DROP TABLE t"}, {"sql": "x" * 501}):
        args = {"connection": "c", "schema": "s", "table": "t", **kwargs}
        assert run(q.load_postgis_layer(**args))["status"] == "error"
    assert sent == []


def test_el_plugin_de_qgis_registra_el_comando_load_postgis_layer():
    from pathlib import Path

    src = (Path(q.__file__).resolve().parents[2] / "plugin_mcp_qgis" / "mcp_plugin.py").read_text(encoding="utf-8")
    assert '"load_postgis_layer": self.load_postgis_layer' in src and "def load_postgis_layer(" in src
    body = src.split("def load_postgis_layer(")[1].split("def save_project")[0]
    # Invariante: la contrasena nunca sale de QGIS. Solo se PREGUNTA si hay una guardada (bool) para no abrir el dialogo
    # modal de credenciales; no se lee su valor para devolverlo, ni se pide la URI con secretos, ni se compone "password=".
    assert "createConnection(connection)" in body
    assert "uri(True)" not in body and "password=" not in body.lower() and "return" not in body.split("uri.password()")[1].split("\n")[0]


def test_prefer_native_ordena_por_proveedor_y_tolera_entradas_raras():
    res = [{"id": "gdal:buffervectors"}, {"id": "grass:v.buffer"}, {"id": "native:buffer"}, {"id": "otro:x"}, "no-dict"]
    ids = [a.get("id") if isinstance(a, dict) else a for a in q._prefer_native(res)]
    assert ids[0] == "native:buffer" and ids.index("gdal:buffervectors") < ids.index("grass:v.buffer")
    assert q._prefer_native({"error": "x"}) == {"error": "x"}


def test_salidas_fuera_de_los_workspaces_se_rechazan_con_un_error_uniforme(monkeypatch, tmp_path):
    monkeypatch.setenv(q.outguard.ENV_ALLOWED_ROOTS, str(tmp_path))
    ok, rejected = q._confined_output(str(tmp_path / "out" / "a.png"))
    assert rejected is None and ok.endswith("a.png")
    _, rejected = q._confined_output(str(tmp_path.parent / "fuera.png"))
    assert "Ruta de salida rechazada" in rejected["error"]


def test_el_plugin_serializa_fechas_en_iso_y_el_tipo_de_geometria_por_nombre():
    src = (QGIS_DIR / "plugin_mcp_qgis" / "mcp_plugin.py").read_text(encoding="utf-8")
    assert "isinstance(value, (QDateTime, QDate, QTime))" in src and "Qt.DateFormat.ISODate" in src
    assert "QgsWkbTypes.geometryDisplayString" in src
