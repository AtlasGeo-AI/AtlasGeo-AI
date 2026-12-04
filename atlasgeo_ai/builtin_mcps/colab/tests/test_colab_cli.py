# ==============================================================================
# SCRIPT_ID: colab_cli_tests
# DESCRIPTION: Tests offline de `atlasgeo colab ...`: parser, ajustes, ejecutar un .py o un .ipynb con la sesion
#   compartida, historial, cuaderno en el workspace y errores sin traceback.
# INPUTS: {}
# OUTPUTS: {"asserts": "salida y efectos de los comandos con dobles de Google y del kernel"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import nbformat
import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import session, settings
from atlasgeo_ai.commands import colab_cmd
from atlasgeo_ai.views.cli.parser import build_parser


@pytest.fixture
def shared(colab, monkeypatch, tmp_path):
    monkeypatch.setattr(session, "_shared", colab)
    monkeypatch.setattr(colab_cmd, "workspace_roots", lambda **k: {"ws": tmp_path / "ws"})
    return colab


def _run(argv: list[str]) -> None:
    args = build_parser().parse_args(["colab", *argv])
    from atlasgeo_ai.views.cli.handlers import _cmd_colab

    _cmd_colab(args)


def test_config_cambia_y_muestra_los_ajustes(shared, capsys):
    _run(["config", "--idle-minutes", "45", "--llm-accelerators", "si"])
    cfg = settings.read_settings()
    assert cfg["idle_minutes"] == 45 and cfg["llm_accelerators"] is True
    assert "idle_minutes: 45" in capsys.readouterr().out


def test_error_sale_sin_traceback(shared):
    with pytest.raises(SystemExit, match="Error:"):
        _run(["config", "--idle-minutes", "1"])


def test_run_de_un_py_y_de_un_ipynb(shared, tmp_path, capsys):
    script = tmp_path / "a.py"
    script.write_text("print('x')", encoding="utf-8")
    _run(["run", str(script)])
    assert "hola\nmundo\n" in capsys.readouterr().out
    nb = nbformat.v4.new_notebook()
    nb.cells = [nbformat.v4.new_markdown_cell("titulo"), nbformat.v4.new_code_cell("x = 1"),
                nbformat.v4.new_code_cell("raise ValueError()")]
    path = tmp_path / "c.ipynb"
    nbformat.write(nb, str(path))
    with pytest.raises(SystemExit):                       # la celda con error deja el comando en 1
        _run(["run", str(path)])
    assert session.list_executions()[0]["code"] == "x = 1" + colab_cmd.NOTEBOOK_CELL_SEPARATOR + "raise ValueError()"


def test_history_y_cuaderno_en_drive(shared, monkeypatch, capsys):
    from atlasgeo_ai.builtin_mcps.colab.engine import notebook

    rec = shared.run("print('x')")
    _run(["history"])
    assert rec["id"] in capsys.readouterr().out
    sent = {}
    monkeypatch.setattr(notebook, "save_to_drive", lambda ids, name: sent.update(ids=ids, name=name) or {
        "updated": False, "drive_path": "AtlasGeo-AI/colab/informe.ipynb", "url": "https://colab/x"})
    _run(["notebook", "informe"])
    assert sent == {"ids": [rec["id"]], "name": "informe"}
    assert "AtlasGeo-AI/colab/informe.ipynb" in capsys.readouterr().out


def test_el_comando_suelta_el_kernel_al_terminar(shared, tmp_path):
    script = tmp_path / "a.py"
    script.write_text("print('x')", encoding="utf-8")
    _run(["run", str(script)])
    assert shared._kernel is None                         # sin el, el socket del cliente no deja salir a la CLI
