# ==============================================================================
# SCRIPT_ID: colab_drive_tests
# DESCRIPTION: Pruebas de la carpeta de Drive de Colab: el codigo que corre en la maquina (contra un Drive en
#   memoria), el resultado que vuelve al equipo, el token limitado que no entra al historial, el guardado antes de
#   apagar y la CLI `atlasgeo colab drive`.
# INPUTS: {}
# OUTPUTS: {}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import hashlib
import io
import itertools
import json
import sys
import types
from typing import Any

import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import drive, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.builtin_mcps.colab.tests.conftest import FakeKernel
from atlasgeo_ai.commands import colab_cmd
from atlasgeo_ai.views.cli.parser import build_parser

ROOT_ID = "carpeta-colab"


class FakeResponse:
    def __init__(self, status: int = 200, body: Any = None, headers: dict[str, str] | None = None,
                 content: bytes = b"") -> None:
        self.status_code, self.headers = status, headers or {}
        self._body, self._content = body, content
        self.ok = status < 400
        self.text = json.dumps(body) if body is not None else ""
        self.content = self.text.encode() if body is not None else content

    def json(self) -> Any:
        return self._body

    def iter_content(self, size: int):
        yield from (self._content[i:i + size] for i in range(0, len(self._content), size))

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> None:
        return None


class FakeDrive:
    """Drive en memoria con lo que usa el codigo de la maquina: listar, crear carpetas, subir y bajar."""

    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        self.uploads: dict[str, dict[str, Any]] = {}
        self.ids = (f"id{n}" for n in itertools.count(1))
        self.puts = 0

    def session(self) -> Any:
        fake = self

        class Session:
            headers: dict[str, str] = {}

            def get(self, url, params=None, **kw):
                return fake.get(url, params or {})

            def post(self, url, params=None, json=None, **kw):
                return fake.create(url, json or {})

            def patch(self, url, params=None, json=None, **kw):
                return fake.start_update(url.rsplit("/", 1)[-1])

            def put(self, url, data=None, **kw):
                return fake.finish(url, data.read())

        return Session()

    def get(self, url: str, params: dict[str, Any]) -> FakeResponse:
        if params.get("alt") == "media":
            return FakeResponse(content=self.items[url.rsplit("/", 1)[-1]]["data"])
        parent = params["q"].split("'")[1]
        files = [{k: v for k, v in i.items() if k != "data"} for i in self.items.values() if i["parent"] == parent]
        return FakeResponse(body={"files": files})

    def create(self, url: str, meta: dict[str, Any]) -> FakeResponse:
        if "upload" in url:
            ticket = f"https://subida/{len(self.uploads)}"
            self.uploads[ticket] = {"meta": meta}
            return FakeResponse(headers={"Location": ticket})
        new_id = next(self.ids)
        self.items[new_id] = {"id": new_id, "name": meta["name"], "mimeType": meta["mimeType"], "parent": meta["parents"][0]}
        return FakeResponse(body={"id": new_id, "name": meta["name"], "mimeType": meta["mimeType"]})

    def start_update(self, file_id: str) -> FakeResponse:
        ticket = f"https://subida/{len(self.uploads)}"
        self.uploads[ticket] = {"id": file_id}
        return FakeResponse(headers={"Location": ticket})

    def finish(self, ticket: str, data: bytes) -> FakeResponse:
        self.puts += 1
        up = self.uploads.pop(ticket)
        file_id = up.get("id") or next(self.ids)
        item = self.items.get(file_id) or {"id": file_id, "name": up["meta"]["name"], "mimeType": "text/plain",
                                           "parent": up["meta"]["parents"][0]}
        item.update(data=data, md5Checksum=hashlib.md5(data).hexdigest())
        self.items[file_id] = item
        return FakeResponse(body={"id": file_id})


class MachineRunner:
    """Ejecuta aqui el codigo que iria a la maquina: carpeta de trabajo temporal y `requests` falso."""

    def __init__(self, workdir: Any, fake: FakeDrive, monkeypatch) -> None:
        self.workdir, self.codes = workdir, []
        module = types.ModuleType("requests")
        module.Session = fake.session
        monkeypatch.setitem(sys.modules, "requests", module)

    def run_internal(self, code: str, idle_timeout: float) -> list[dict[str, Any]]:
        self.codes.append(code)
        out = io.StringIO()
        real = sys.stdout
        sys.stdout = out
        try:
            exec(code, {})
        finally:
            sys.stdout = real
        return [{"output_type": "stream", "name": "stdout", "text": out.getvalue()}]


@pytest.fixture
def machine(tmp_path, monkeypatch):
    workdir = tmp_path / "maquina"
    (workdir / "sub").mkdir(parents=True)
    (workdir / "a.csv").write_text("x,y\n1,2\n")
    (workdir / "sub" / "b.txt").write_text("hola")
    fake = FakeDrive()
    monkeypatch.setattr(settings, "WORKDIR", str(workdir))
    monkeypatch.setattr(drive.auth, "authorized_session", lambda: None)
    monkeypatch.setattr(drive.auth, "quota_project", lambda: "mi-proyecto-1")
    monkeypatch.setattr(drive, "_scoped_token", lambda: "token-solo-drive")
    monkeypatch.setattr(drive, "folder_id", lambda http: ROOT_ID)
    return workdir, fake, MachineRunner(workdir, fake, monkeypatch)


def test_guarda_todo_y_no_vuelve_a_subir_lo_igual(machine):
    workdir, fake, runner = machine
    first = drive.save(runner)
    assert sorted((f["path"], f["status"]) for f in first["files"]) == [("a.csv", "saved"), ("sub/b.txt", "saved")]
    assert fake.puts == 2 and not first["errors"]
    assert [f["status"] for f in drive.save(runner)["files"]] == ["unchanged", "unchanged"]
    (workdir / "a.csv").write_text("x,y\n3,4\n")
    again = {f["path"]: f["status"] for f in drive.save(runner, ["a.csv"])["files"]}
    assert again == {"a.csv": "updated"} and fake.puts == 3
    assert len([i for i in fake.items.values() if i["name"] == "a.csv"]) == 1      # nueva version, no copia


def test_un_archivo_que_no_existe_vuelve_como_error(machine):
    _, _, runner = machine
    res = drive.save(runner, ["no_existe.tif", "a.csv"])
    assert [f["path"] for f in res["files"]] == ["a.csv"]
    assert res["errors"][0]["path"] == "no_existe.tif"


def test_trae_a_la_maquina_sin_sobrescribir(machine, monkeypatch):
    workdir, fake, runner = machine
    drive.save(runner)
    saved = [{"id": i["id"], "path": "sub/b.txt" if i["name"] == "b.txt" else i["name"]}
             for i in fake.items.values() if "data" in i]
    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "x", "files": saved})
    res = drive.load(runner, ["sub"])
    assert res["files"] == [{"path": "sub/b.txt", "remote": "sub/b_2.txt"}]
    assert (workdir / "sub" / "b_2.txt").read_text() == "hola"


def test_traer_algo_que_no_esta_en_drive_explica(machine, monkeypatch):
    _, _, runner = machine
    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "x", "files": []})
    with pytest.raises(ColabError, match="No estan en la carpeta de Drive"):
        drive.load(runner, ["nada.tif"])


def test_sin_resultado_de_la_maquina_explica(machine):
    class Silent:
        def run_internal(self, code, idle_timeout):
            return []

    with pytest.raises(ColabError, match="no informo"):
        drive.save(Silent())


def test_el_token_no_queda_en_el_historial(colab, monkeypatch):
    monkeypatch.setattr(drive.auth, "authorized_session", lambda: None)
    monkeypatch.setattr(drive.auth, "quota_project", lambda: "mi-proyecto-1")
    monkeypatch.setattr(drive, "_scoped_token", lambda: "token-solo-drive")
    monkeypatch.setattr(drive, "folder_id", lambda http: ROOT_ID)
    monkeypatch.setattr(FakeKernel, "execute", lambda self, code, on_output=None, idle_timeout=None: (
        self.executed.append(code) or [{"output_type": "stream", "name": "stdout", "text": drive.RESULT_MARKER + "[]\n"}]))
    colab.connect("CPU")
    drive.save(colab)
    assert any("token-solo-drive" in c for c in FakeKernel.instances[-1].executed)
    assert not session.list_executions(limit=50)                 # fuera del historial y de la pestaña


def test_apagar_guarda_en_drive_si_esta_activado(colab, monkeypatch):
    calls = []
    monkeypatch.setattr(drive, "save", lambda runner, paths=None: calls.append(runner) or {"files": [], "errors": []})
    colab.connect("CPU")
    assert "drive" not in colab.stop()                              # desactivado: no guarda
    settings.update_settings(drive_autosave=True)
    colab.connect("CPU")
    assert colab.stop()["drive"] == {"files": [], "errors": []} and calls == [colab]
    assert colab.stop()["stopped"] is False and len(calls) == 1      # ya apagada: no vuelve a guardar


def test_apagar_sin_drive_apaga_igual(colab, fake_runtimes, monkeypatch):
    def falla(runner, paths=None):
        raise ColabError("sin conexion")

    monkeypatch.setattr(drive, "save", falla)
    settings.update_settings(drive_autosave=True)
    colab.connect("CPU")
    out = colab.stop()
    assert out["stopped"] and out["drive"] == {"skipped": "sin conexion"} and fake_runtimes.deleted


def test_apagar_con_una_ejecucion_en_curso_no_espera_a_drive(colab, monkeypatch):
    monkeypatch.setattr(drive, "save", lambda runner, paths=None: pytest.fail("no debia guardar"))
    settings.update_settings(drive_autosave=True)
    colab.connect("CPU")
    colab._mark_running("e1", add=True)
    assert "en curso" in colab.stop()["drive"]["skipped"]


def test_ajuste_drive_autosave_es_booleano():
    assert settings.read_settings()["drive_autosave"] is False
    assert settings.update_settings(drive_autosave=1)["drive_autosave"] is True


def test_cli_colab_drive(monkeypatch, capsys):
    args = build_parser().parse_args(["colab", "drive", "save", "a.csv", "sub"])
    assert (args.action, args.drive_action, args.rutas) == ("drive", "save", ["a.csv", "sub"])
    monkeypatch.setattr(drive, "save", lambda runner, paths: {"files": [{"path": p, "status": "saved"} for p in paths],
                                                              "errors": []})
    colab_cmd.cmd_drive(args)
    assert "Guardado: a.csv (saved)" in capsys.readouterr().out
    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "AtlasGeo-AI/colab", "files": [], "hidden": []})
    colab_cmd.cmd_drive(build_parser().parse_args(["colab", "drive", "list"]))
    assert "(vacia)" in capsys.readouterr().out


def test_ocultar_carpetas_solo_en_atlasgeo(monkeypatch, capsys):
    assert drive.set_hidden("/datos/viejos/", True) == ["datos/viejos"]
    assert drive.set_hidden("gee", True) == ["datos/viejos", "gee"]
    assert drive.set_hidden("gee", False) == ["datos/viejos"] == drive.hidden_folders()
    with pytest.raises(ColabError, match="carpeta"):
        drive.set_hidden("  ", True)
    files = [{"path": "datos/viejos/a.csv", "size": 1}, {"path": "datos/b.csv", "size": 2}]
    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "x", "files": files, "hidden": drive.hidden_folders()})
    colab_cmd.cmd_drive(build_parser().parse_args(["colab", "drive", "list"]))
    out = capsys.readouterr().out
    assert "datos/b.csv" in out and "a.csv" not in out and "ocultas en AtlasGeo: datos/viejos" in out
    colab_cmd.cmd_drive(build_parser().parse_args(["colab", "drive", "show", "datos/viejos"]))
    assert "(ninguna)" in capsys.readouterr().out


# ---------------------------------------------------------------- abrir un cuaderno de Drive

def _ipynb_bytes() -> bytes:
    import nbformat

    nb = nbformat.v4.new_notebook()
    nb.cells = [nbformat.v4.new_markdown_cell("# titulo"),
                nbformat.v4.new_code_cell("print('a')", outputs=[nbformat.v4.new_output("stream", name="stdout", text="a\n")]),
                nbformat.v4.new_code_cell("1/0", outputs=[nbformat.v4.new_output("error", ename="ZeroDivisionError",
                                                                                  evalue="division by zero", traceback=[])])]
    return nbformat.writes(nb).encode("utf-8")


def test_abrir_cuaderno_de_drive_trae_celdas_y_salidas(monkeypatch):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    class Http:
        def get(self, url, params, timeout):
            assert url.endswith("/nb1") and params == {"alt": "media"}
            return FakeResponse(content=_ipynb_bytes())

    monkeypatch.setattr(drive.auth, "authorized_session", lambda: Http())
    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "x", "files": [{"id": "nb1", "path": "analisis.ipynb"}]})
    out = notebook.open_from_drive("analisis.ipynb")
    assert out["name"] == "analisis" and out["cells"][0] == {"markdown": "# titulo"}
    assert [c["code"] for c in out["cells"][1:]] == ["print('a')", "1/0"]
    first, second = (session.read_execution(c["exec"]) for c in out["cells"][1:])
    assert first["imported"] and first["status"] == "ok" and first["outputs"][0]["text"] == "a\n"
    assert second["status"] == "error"
    assert not session.list_executions(limit=50)                    # no se ejecutaron: fuera del historial
    rebuilt = notebook.build([c if "markdown" in c else {"exec": c["exec"]} for c in out["cells"]])
    assert rebuilt.cells[0].cell_type == "markdown" and rebuilt.cells[0].source == "# titulo"
    assert rebuilt.cells[1].outputs[0]["text"] == "a\n"              # al volver a guardarlo conserva las salidas
    assert rebuilt.cells[1].execution_count == 1                     # el texto no cuenta como ejecucion


def test_leer_un_ipynb_del_equipo_con_texto(tmp_path):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    path = tmp_path / "a.ipynb"
    path.write_bytes(_ipynb_bytes())
    assert notebook.read_cells(path) == [{"markdown": "# titulo"}, {"code": "print('a')"}, {"code": "1/0"}]
    assert notebook.code_cells(path) == ["print('a')", "1/0"]


def test_abrir_de_drive_algo_que_no_es_cuaderno_o_no_esta(monkeypatch):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    monkeypatch.setattr(drive, "list_saved", lambda: {"folder": "x", "files": []})
    with pytest.raises(ColabError, match="No es un cuaderno"):
        notebook.open_from_drive("datos.csv")
    with pytest.raises(ColabError, match="No esta en la carpeta"):
        notebook.open_from_drive("otro.ipynb")
