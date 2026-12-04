# ==============================================================================
# SCRIPT_ID: colab_engine_tests
# DESCRIPTION: Tests offline del motor de Colab: ajustes, errores de Google, runtimes, salidas, archivos, sesion de
#   Google y sesion compartida (maquina, kernel, bootstrap, ejecuciones, inactividad, politica de aceleradores).
#   Lo que habla con Google y con la maquina real se verifico en vivo aparte (prueba tecnica y F0).
# INPUTS: {}
# OUTPUTS: {"asserts": "comportamiento del motor con dobles de Google y del kernel"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import auth, bootstrap, outputs, runtimes, session, settings, transfer
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, explain_google_error
from atlasgeo_ai.builtin_mcps.colab.tests.conftest import FakeKernel


# ---------------------------------------------------------------- ajustes y errores

def test_ajustes_por_defecto_y_validacion():
    cfg = settings.read_settings()
    assert cfg["idle_minutes"] == settings.DEFAULT_IDLE_MINUTES and cfg["llm_accelerators"] is False
    assert settings.update_settings(idle_minutes="45", llm_accelerators=1)["idle_minutes"] == 45
    assert settings.read_settings()["llm_accelerators"] is True
    with pytest.raises(ColabError):
        settings.update_settings(idle_minutes=1)
    with pytest.raises(ColabError):
        settings.update_settings(quota_project="Proyecto Malo")


@pytest.mark.parametrize("status,reason,needle", [
    (403, "SERVICE_DISABLED", "enable-api"),
    (403, "USER_BLOCKED_BY_ADMIN", "organizacion"),
    (401, "", "vuelve a iniciar sesion"),
    (429, "RESOURCE_EXHAUSTED", "cuota"),
])
def test_errores_de_google_explican_que_hacer(status, reason, needle):
    body = {"error": {"message": "x", "details": [{"reason": reason}] if reason else []}}
    assert needle in explain_google_error(status, body, "p")


# ---------------------------------------------------------------- runtimes

def test_spec_y_etiquetas_de_aceleradores():
    assert runtimes.spec_for("cpu") == {"variant": "VARIANT_CPU", "accelerator": "NONE", "shape": "SHAPE_STANDARD"}
    assert runtimes.spec_for("T4")["variant"] == "VARIANT_GPU"
    assert runtimes.spec_for("v5e1")["variant"] == "VARIANT_TPU"
    assert runtimes.label_of({"accelerator": "NONE"}) == "CPU"
    assert not runtimes.is_accelerated("CPU") and runtimes.is_accelerated("T4")


def test_segundos_restantes_del_token_con_nanosegundos():
    now = datetime(2026, 12, 4, 3, 0, 0, tzinfo=timezone.utc)
    assert 600 < runtimes.seconds_left("2026-12-04T03:10:00.793854502Z", now) < 601
    assert runtimes.seconds_left(None, now) == 0


class _Resp:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code, self._body, self.ok = status, body, 200 <= status < 300

    def json(self) -> Any:
        return self._body


class _Http:
    def __init__(self, answers: list[_Resp]) -> None:
        self.answers, self.calls = answers, []

    def request(self, method: str, url: str, **kwargs: Any) -> _Resp:
        self.calls.append((method, url, kwargs.get("json")))
        return self.answers.pop(0)


def test_crear_maquina_espera_la_operacion_y_lee_connection_info():
    ready = {"name": "runtimes/r1", "runtimeSpec": {"accelerator": "NONE"},
             "connectionInfo": {"url": "https://vm", "token": "t", "expireTime": "2999-01-01T00:00:00Z"}}
    http = _Http([_Resp(200, {"name": "operations/o1", "metadata": {"runtime": "runtimes/r1"}}),
                  _Resp(200, {"name": "operations/o1", "done": True, "response": ready})])
    rt = runtimes.Runtimes(http, "p", sleep=lambda s: None).create("CPU")
    assert rt["connectionInfo"]["url"] == "https://vm"
    assert http.calls[0][2] == {"runtimeSpec": runtimes.spec_for("CPU")}
    assert http.calls[1][1].endswith("/v1/operations/o1")


def test_api_deshabilitada_da_error_accionable():
    http = _Http([_Resp(403, {"error": {"message": "x", "details": [{"reason": "SERVICE_DISABLED"}]}})])
    with pytest.raises(ColabError, match="enable-api"):
        runtimes.Runtimes(http, "p").list()


def test_maquinas_elegibles_solo_forma_estandar():
    http = _Http([_Resp(200, {"runtimeSpecs": [
        {"eligible": True, "key": {"variant": "VARIANT_CPU", "accelerator": "NONE", "shape": "SHAPE_STANDARD"}},
        {"key": {"variant": "VARIANT_GPU", "accelerator": "A100", "shape": "SHAPE_STANDARD"}},
        {"eligible": True, "key": {"variant": "VARIANT_GPU", "accelerator": "T4", "shape": "SHAPE_STANDARD"}},
        {"eligible": True, "key": {"variant": "VARIANT_GPU", "accelerator": "T4", "shape": "SHAPE_HIGHMEM"}}]})])
    assert runtimes.Runtimes(http, "p").eligible() == ["CPU", "T4"]


# ---------------------------------------------------------------- salidas

def test_salidas_unen_texto_guardan_imagen_html_y_limpian_el_error(tmp_path):
    png = base64.b64encode(b"\x89PNGfake").decode()
    recs = outputs.to_records([
        {"output_type": "stream", "name": "stdout", "text": "a"},
        {"output_type": "stream", "name": "stdout", "text": ["b", "c\n"]},
        {"output_type": "display_data", "data": {"image/png": png, "text/plain": "<Figure>"}},
        {"output_type": "execute_result", "data": {"text/html": "<table></table>", "text/plain": "df"}},
        {"output_type": "error", "ename": "ZeroDivisionError", "evalue": "division by zero",
         "traceback": ["\x1b[0;31mZeroDivisionError\x1b[0m: division by zero"]},
    ], tmp_path)
    assert [r["kind"] for r in recs] == ["stream", "image", "html", "error"]
    assert recs[0]["text"] == "abc\n"
    assert (tmp_path / recs[1]["file"]).read_bytes() == b"\x89PNGfake"
    assert (tmp_path / recs[2]["file"]).read_text(encoding="utf-8") == "<table></table>"
    assert recs[3]["traceback"] == ["ZeroDivisionError: division by zero"]
    summary = outputs.llm_summary(recs, tmp_path)
    assert summary["output"] == "abc\n" and summary["error"]["type"] == "ZeroDivisionError"
    assert len(summary["files"]) == 2 and "base64" not in json.dumps(summary)


def test_widget_sin_html_se_anuncia_como_texto(tmp_path):
    recs = outputs.to_records([{"output_type": "display_data", "data": {outputs.WIDGET_MIME: {"model_id": "x"}}}], tmp_path)
    assert recs[0]["kind"] == "text" and "widget" in recs[0]["text"]


# ---------------------------------------------------------------- archivos

def test_ruta_remota_no_sale_de_la_carpeta_de_trabajo():
    assert transfer.clean_remote("datos\\a.tif") == "datos/a.tif"
    assert transfer.clean_remote("/x/../y.csv") == "y.csv"
    assert transfer.clean_remote("") == ""


class _ContentsHttp:
    """Servidor Jupyter cuya raiz es / (la carpeta de trabajo es content/atlasgeo)."""

    def __init__(self) -> None:
        self.puts: list[dict[str, Any]] = []
        self.files = {"content/atlasgeo/res.tif": b"TIF"}

    def request(self, method: str, url: str, **kwargs: Any) -> _Resp:
        path = url.split("/api/contents/", 1)[1].replace("%2F", "/")
        params = kwargs.get("params") or {}
        assert params[transfer.PROXY_PARAM] == "tok"
        if method == "PUT":
            self.puts.append(kwargs["json"])
            return _Resp(201, {})
        if path == "content/atlasgeo" and params.get("content") == "0":
            return _Resp(200, {"type": "directory"})
        if path in self.files:
            if params.get("content") == "0":
                return _Resp(200, {"type": "file", "size": len(self.files[path])})
            return _Resp(200, {"content": base64.b64encode(self.files[path]).decode()})
        return _Resp(404, {})


def test_subida_por_trozos_y_bajada_sin_sobrescribir(tmp_path, monkeypatch):
    monkeypatch.setattr(transfer, "CHUNK_BYTES", 4)
    http = _ContentsHttp()
    contents = transfer.Contents("https://vm", "tok", http=http)
    src = tmp_path / "datos.csv"
    src.write_bytes(b"0123456789")
    out = contents.upload(src, "entrada/datos.csv")
    files = [p for p in http.puts if p.get("type") == "file"]
    assert [p["chunk"] for p in files] == [1, 2, -1]
    assert out["remote"] == "entrada/datos.csv"
    assert any(p.get("type") == "directory" for p in http.puts)          # crea la subcarpeta remota
    dest = tmp_path / "out" / "res.tif"
    dest.parent.mkdir()
    dest.write_bytes(b"viejo")
    got = contents.download("res.tif", dest)
    assert Path(got["path"]).name == "res_2.tif" and Path(got["path"]).read_bytes() == b"TIF"
    assert dest.read_bytes() == b"viejo"


def test_archivo_pequeno_se_sube_sin_trozos(tmp_path):
    http = _ContentsHttp()
    src = tmp_path / "a.txt"
    src.write_text("hola")
    transfer.Contents("https://vm", "tok", http=http).upload(src)
    assert "chunk" not in http.puts[-1]


# ---------------------------------------------------------------- sesion de Google

def test_sin_token_pide_iniciar_sesion_y_proyecto_por_defecto_es_el_de_gee():
    with pytest.raises(ColabError, match="login"):
        auth.credentials()
    assert auth.quota_project() == "mi-proyecto-1"
    settings.update_settings(quota_project="otro-proyecto")
    assert auth.quota_project() == "otro-proyecto"
    assert auth.status()["logged_in"] is False


def test_login_abre_un_proceso_aparte_del_modulo():
    calls = []

    class _Proc:
        pid = 7

    res = auth.login(popen=lambda cmd, **kw: calls.append(cmd) or _Proc())
    assert res["status"] == "started" and calls[0][1:] == ["-m", auth.__name__]
    assert settings.read_settings()["login_started"]


# ---------------------------------------------------------------- sesion compartida

def test_conectar_crea_una_maquina_y_prepara_el_kernel_una_vez(colab, fake_runtimes):
    st = colab.connect("CPU")
    assert st["connected"] and st["accelerator"] == "CPU" and fake_runtimes.created == ["CPU"]
    kernel = FakeKernel.instances[-1]
    setup = [bootstrap.KERNEL_SETUP]
    assert kernel.executed == setup
    colab.connect("CPU")                                     # reutiliza: ni otra maquina ni otro bootstrap
    assert fake_runtimes.created == ["CPU"] and kernel.executed == setup
    state = json.loads(settings.state_path().read_text(encoding="utf-8"))
    assert state["kernel_id"] == "k1" and state["bootstrapped_kernel"] == "k1"


def test_el_llm_no_pide_gpu_sin_permiso(colab):
    with pytest.raises(ColabError, match="llm_accelerators"):
        colab.connect("T4", source="llm")
    settings.update_settings(llm_accelerators=True)
    assert colab.connect("T4", source="llm")["accelerator"] == "T4"


def test_cambiar_de_acelerador_pide_detener_la_maquina(colab):
    colab.connect("CPU")
    with pytest.raises(ColabError, match="detenla"):
        colab.connect("T4")


def test_ejecutar_conecta_si_hace_falta_y_deja_el_registro(colab, fake_runtimes):
    rec = colab.run("print('hola')", source="llm")
    assert fake_runtimes.created == ["CPU"]
    assert rec["status"] == "ok" and rec["outputs"] == [{"kind": "stream", "name": "stdout", "text": "hola\nmundo\n"}]
    saved = session.read_execution(rec["id"])
    assert saved["source"] == "llm" and saved["ended_at"] >= saved["started_at"]
    assert colab.status()["running"] == []
    assert [r["id"] for r in session.list_executions()] == [rec["id"]]


def test_ejecucion_con_error(colab):
    rec = colab.run("raise ValueError('malo')")
    assert rec["status"] == "error" and rec["outputs"][0]["ename"] == "ValueError"


def test_earth_engine_se_inicializa_y_se_renueva(fake_runtimes, clock):
    colab = session.ColabSession(http_session=lambda: None, kernel_factory=FakeKernel,
                                 ee_token=lambda: ("tok-ee", "mi-proyecto-1"), clock=clock)
    colab.run("x = 1")
    colab.run("y = 2")
    kernel = FakeKernel.instances[-1]
    assert sum("ee.Initialize" in c for c in kernel.executed) == 1
    clock.now += bootstrap.EE_REFRESH_S + 1
    colab.run("z = 3")
    assert sum("ee.Initialize" in c for c in kernel.executed) == 2


def test_apagado_por_inactividad(colab, fake_runtimes, clock):
    colab.connect("CPU")
    assert colab.enforce_idle() is False
    clock.now += settings.DEFAULT_IDLE_MINUTES * 60 + 1
    assert colab.enforce_idle() is True
    assert fake_runtimes.deleted == ["runtimes/r1"] and colab.status()["connected"] is False


def test_ejecucion_colgada_no_impide_el_apagado_para_siempre(colab, fake_runtimes, clock):
    colab.connect("CPU")
    colab._mark_running("huerfana", add=True)
    clock.now += settings.DEFAULT_IDLE_MINUTES * 60 + 1
    assert colab.enforce_idle() is False
    clock.now += session.STALE_RUN_S
    assert colab.enforce_idle() is True


def test_maquina_apagada_por_google_se_explica_y_se_limpia(colab, fake_runtimes, monkeypatch):
    colab.connect("CPU")
    fake_runtimes.machines.clear()
    colab._kernel = None

    def falla(self):
        raise ColabError("socket cerrado")

    monkeypatch.setattr(FakeKernel, "connect", falla)
    with pytest.raises(ColabError, match="Google apago la maquina"):
        colab.run("print(1)")
    assert colab.status()["connected"] is False


def test_token_del_proxy_se_renueva_antes_de_caducar(colab, fake_runtimes):
    fake_runtimes.expire = "2000-01-01T00:00:00Z"
    colab.connect("CPU")
    first = json.loads(settings.state_path().read_text(encoding="utf-8"))["token"]
    colab.run("print(1)")
    assert json.loads(settings.state_path().read_text(encoding="utf-8"))["token"] != first


def test_reiniciar_vuelve_a_preparar_el_kernel(colab):
    colab.connect("CPU")
    assert colab.restart()["restarted"] is True
    state = json.loads(settings.state_path().read_text(encoding="utf-8"))
    assert state["bootstrapped_kernel"] is None
    colab.run("print(1)")
    assert FakeKernel.instances[-1].executed[0] == bootstrap.KERNEL_SETUP


def test_interrumpir_usa_la_api_rest_sin_websocket(colab):
    colab.connect("CPU")
    assert colab.interrupt() == {"interrupted": True}
    assert FakeKernel.instances[-1].interrupted is True


def test_detener_borra_la_maquina(colab, fake_runtimes):
    colab.connect("CPU")
    out = colab.stop()
    assert out["stopped"] is True and fake_runtimes.deleted == ["runtimes/r1"]
    assert colab.stop()["stopped"] is False


def test_id_de_ejecucion_invalido_no_sale_de_la_carpeta():
    assert session.execution_folder("../x") is None and session.read_execution("..") is None


# ---------------------------------------------------------------- widgets (F4)

def _fake_ipywidgets(monkeypatch, *, version: int, fail_embed: bool = False):
    """ipywidgets simulado: la 8 publica el widget con _repr_mimebundle_, la 7 (la de Colab) con _ipython_display_."""
    import sys
    import types

    shown: list[dict] = []

    class Widget:
        _view_name = "MapView"
        _model_id = "m1"

    if version >= 8:
        Widget._repr_mimebundle_ = lambda self, **kw: {"text/plain": "Map()", outputs.WIDGET_MIME: {"model_id": "m1"}}
    else:
        Widget._ipython_display_ = lambda self, **kw: shown.append({"text/plain": "Map()", outputs.WIDGET_MIME: {}})

    def embed_snippet(views):
        if fail_embed:
            raise RuntimeError("sin estado")
        return '<script type="application/vnd.jupyter.widget-state+json">{"m1": {}}</script>'

    mod = types.ModuleType("ipywidgets")
    mod.Widget = Widget
    mod.embed = types.ModuleType("ipywidgets.embed")
    mod.embed.embed_snippet = embed_snippet
    display_mod = types.ModuleType("IPython.display")
    display_mod.display = lambda data, raw=False: shown.append(data)
    monkeypatch.setitem(sys.modules, "ipywidgets", mod)
    monkeypatch.setitem(sys.modules, "ipywidgets.embed", mod.embed)
    monkeypatch.setitem(sys.modules, "IPython.display", display_mod)
    return Widget, shown


def test_widget_8_se_publica_tambien_como_html_embebido(monkeypatch, tmp_path):
    Widget, _ = _fake_ipywidgets(monkeypatch, version=8)
    exec(bootstrap.WIDGETS_SETUP, {})
    bundle = Widget()._repr_mimebundle_()
    assert outputs.WIDGET_MIME in bundle and "widget-state+json" in bundle["text/html"]
    recs = outputs.to_records([{"output_type": "display_data", "data": bundle}], tmp_path)
    assert recs[0]["kind"] == "html"


def test_widget_7_de_colab_se_publica_como_html_embebido(monkeypatch):
    Widget, shown = _fake_ipywidgets(monkeypatch, version=7)
    exec(bootstrap.WIDGETS_SETUP, {})
    Widget()._ipython_display_()
    assert "widget-state+json" in shown[-1]["text/html"] and outputs.WIDGET_MIME in shown[-1]


def test_widget_sin_estado_queda_como_antes(monkeypatch):
    Widget, shown = _fake_ipywidgets(monkeypatch, version=7, fail_embed=True)
    exec(bootstrap.WIDGETS_SETUP, {})
    Widget()._ipython_display_()
    assert "text/html" not in shown[-1]


def test_html_que_no_dibuja_nada_no_se_muestra(tmp_path):
    recs = outputs.to_records([
        {"output_type": "display_data", "data": {"text/html": "\n <style>.geemap-dark{color:white}</style>\n"}},
        {"output_type": "display_data", "data": {"text/html": "<div>mapa</div>"}}], tmp_path)
    assert [r["kind"] for r in recs] == ["html"]


def test_preparacion_del_kernel_incluye_widgets():
    assert bootstrap.WIDGETS_SETUP in bootstrap.KERNEL_SETUP
    compile(bootstrap.KERNEL_SETUP, "kernel_setup", "exec")


# ---------------------------------------------------------------- cuadernos (F5)

def test_cuaderno_con_las_ejecuciones_y_sus_salidas(colab, tmp_path):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    import nbformat

    first = colab.run("print('a')")
    second = colab.run("x = 1")
    path = tmp_path / "analisis.ipynb"
    nbformat.write(notebook.build([first["id"], second["id"]]), str(path))
    nb = json.loads(path.read_text(encoding="utf-8"))
    assert ["".join(o["text"]) for o in nb["cells"][0]["outputs"]] == ["hola\n", "mundo\n"]   # salidas originales
    assert notebook.code_cells(path) == ["print('a')", "x = 1"]


def test_cuaderno_acepta_salidas_con_campos_del_kernel(colab, tmp_path):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook, session as ses

    rec = colab.run("m")
    raw = [{"output_type": "display_data", "data": {"text/html": "<b>m</b>"}, "metadata": {}, "transient": {}},
           {"output_type": "execute_result", "data": {"text/plain": "1"}, "metadata": {}, "transient": {}},
           {"output_type": "clear_output", "wait": False}]
    (ses.execution_folder(rec["id"]) / ses.RAW_FILE).write_text(json.dumps({"outputs": raw}), encoding="utf-8")
    outs = notebook.build([rec["id"]]).cells[0].outputs
    assert [o["output_type"] for o in outs] == ["display_data", "execute_result"]
    assert all("transient" not in o for o in outs) and outs[1]["execution_count"] == 1


def test_cuaderno_sin_ejecuciones_o_con_id_ajeno(colab, tmp_path):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    with pytest.raises(ColabError):
        notebook.build([])
    with pytest.raises(ColabError):
        notebook.build(["../x"])
    bad = tmp_path / "x.ipynb"
    bad.write_text("no es json", encoding="utf-8")
    with pytest.raises(ColabError):
        notebook.code_cells(bad)


def test_guardar_cuaderno_en_drive_y_actualizarlo(colab, monkeypatch):
    from atlasgeo_ai.builtin_mcps.colab.engine import drive, notebook

    sent, stored = [], []

    class _Drive:
        def _send(self, method, url, data, headers):
            sent.append({"method": method, "url": url, "body": data.decode("utf-8"), "headers": headers})
            stored[:] = [{"id": "f123", "name": "mi analisis.ipynb", "mimeType": notebook.COLAB_MIME}]
            return _Resp(200, {"id": "f123", "name": "mi analisis.ipynb"})

        def post(self, url, params, data, timeout, headers):
            return self._send("POST", url, data, headers)

        def patch(self, url, params, data, timeout, headers):
            return self._send("PATCH", url, data, headers)

    monkeypatch.setattr(auth, "authorized_session", lambda: _Drive())
    monkeypatch.setattr(drive, "folder_id", lambda http: "carpeta")
    monkeypatch.setattr(drive, "children", lambda http, parent: list(stored))
    rec = colab.run("print('a')")
    out = notebook.save_to_drive([rec["id"]], "mi analisis")
    assert out["url"] == "https://colab.research.google.com/drive/f123" and not out["updated"]
    assert out["drive_path"] == "AtlasGeo-AI/colab/mi analisis.ipynb"
    assert '"parents": ["carpeta"]' in sent[0]["body"] and notebook.COLAB_MIME in sent[0]["body"]
    again = notebook.save_to_drive([rec["id"]], "mi analisis.ipynb")              # mismo nombre: nueva version
    assert again["updated"] and sent[1]["method"] == "PATCH" and sent[1]["url"].endswith("/f123")


def test_paso_de_workflow_lee_el_codigo_de_un_py(tmp_path):
    from atlasgeo_ai.tools import recipes

    script = tmp_path / "analisis.py"
    script.write_text("print('hola')", encoding="utf-8")
    args = recipes.inline_code_file("colab_run_code", {recipes.CODE_FILE_KEY: str(script)})
    assert args == {"code": "print('hola')"}


# ---------------------------------------------------------------- helpers comunes

class _Resp:
    def __init__(self, status: int, body: Any) -> None:
        self.status_code, self.ok, self._body = status, status < 400, body

    def json(self) -> Any:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


def test_respuesta_de_google_correcta_o_error_con_su_codigo():
    from atlasgeo_ai.builtin_mcps.colab.engine.errors import raise_for_google

    assert raise_for_google(_Resp(200, {"id": "x"}), "p") == {"id": "x"}
    assert raise_for_google(_Resp(200, ValueError("no json")), "p") == {}
    with pytest.raises(ColabError) as err:
        raise_for_google(_Resp(404, {"error": {"message": "no existe"}}), "p")
    assert err.value.status == 404


def test_detener_una_maquina_que_google_ya_borro(colab, fake_runtimes, monkeypatch):
    colab.connect("CPU")

    def ya_borrada(name):
        raise ColabError("Google respondio 404", status=404)

    monkeypatch.setattr(fake_runtimes, "delete", ya_borrada)
    assert colab.stop()["stopped"] is True and not colab.status()["connected"]


def test_workspace_y_destinos_comunes(tmp_path):
    roots = {"ws": tmp_path}
    with pytest.raises(ColabError, match="Elige"):
        settings.workspace_root(roots, " ")
    with pytest.raises(ColabError, match="no registrado"):
        settings.workspace_root(roots, "otro")
    root = settings.workspace_root(roots, "ws")
    assert settings.download_dest(root, "sub/a.tif") == tmp_path / "outputs" / "colab" / "a.tif"


def test_nombre_libre_comun(tmp_path):
    from atlasgeo_ai.paths import free_path

    (tmp_path / "a.tif").write_bytes(b"")
    (tmp_path / "a_2.tif").write_bytes(b"")
    assert free_path(tmp_path / "b.tif") == tmp_path / "b.tif"
    assert free_path(tmp_path / "a.tif") == tmp_path / "a_3.tif"


def test_fallo_antes_del_kernel_queda_en_el_historial(colab):
    session.record_failure("e-fallo", "x = 1", "Inicia sesion")
    rec = session.read_execution("e-fallo")
    assert rec["status"] == "failed" and rec["message"] == "Inicia sesion"
