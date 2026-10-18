# ==============================================================================
# SCRIPT_ID: views_cli_audit_robusto_tests
# DESCRIPTION: Auditoria de la CLI: codigos de salida (Ctrl+C, EOF, excepcion
#   sin capturar, tuberia rota), validacion de argumentos, borrados peligrosos
#   (workspace --delete, skill remove, lock del daemon) y tablas con markup.
# INPUTS: {}
# OUTPUTS: {"asserts": "la CLI nunca vuelca un traceback ni borra de mas"}
# DEPENDENCIES: [pytest, atlasgeo_ai.views.cli, atlasgeo_ai.commands]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import types
from pathlib import Path

import pytest

pytest.importorskip("fastapi")

from atlasgeo_ai.views.cli import main as cli_main  # noqa: E402
from atlasgeo_ai.views.cli.common import _print  # noqa: E402
from atlasgeo_ai.views.cli.parser import build_parser  # noqa: E402


def _ns(**kw):
    return types.SimpleNamespace(**kw)


# ------------------------------------------------------------ codigos de salida

def _run_main(monkeypatch, handler, argv=("doctor",)):
    monkeypatch.setattr(cli_main, "_cmd_doctor", handler)
    monkeypatch.delenv("ATLASGEO_DEBUG", raising=False)
    with pytest.raises(SystemExit) as ei:
        cli_main.main(list(argv))
    return ei.value.code


def test_ctrl_c_sale_con_130_sin_traceback(monkeypatch, capsys):
    def boom(_a):
        raise KeyboardInterrupt

    assert _run_main(monkeypatch, boom) == 130
    assert "Traceback" not in capsys.readouterr().err


def test_excepcion_inesperada_sale_con_1_y_mensaje(monkeypatch, capsys):
    def boom(_a):
        raise ValueError("dato corrupto")

    assert _run_main(monkeypatch, boom) == 1
    err = capsys.readouterr().err
    assert "ValueError" in err and "dato corrupto" in err and "Traceback" not in err


def test_debug_permite_ver_el_traceback(monkeypatch):
    def boom(_a):
        raise ValueError("x")

    monkeypatch.setattr(cli_main, "_cmd_doctor", boom)
    monkeypatch.setenv("ATLASGEO_DEBUG", "1")
    with pytest.raises(ValueError):
        cli_main.main(["doctor"])


def test_stdin_cerrado_sale_con_1(monkeypatch, capsys):
    def boom(_a):
        raise EOFError

    assert _run_main(monkeypatch, boom) == 1
    assert "interactiva" in capsys.readouterr().err


def test_tuberia_rota_sale_con_0(monkeypatch):
    def boom(_a):
        raise BrokenPipeError

    real_stdout = cli_main.sys.stdout
    try:
        assert _run_main(monkeypatch, boom) == 0
    finally:
        cli_main.sys.stdout = real_stdout


def test_sin_subcomando_solo_banner(monkeypatch, capsys):
    cli_main.main([])
    assert capsys.readouterr().out.strip()


# ------------------------------------------------------------ parser

@pytest.mark.parametrize("argv", [
    ["ui", "--port", "99999"],
    ["ui", "--port", "0"],
    ["ui", "--port", "abc"],
    ["postgis", "add", "--alias", "x", "--port", "-1"],
    ["memory", "search", "q", "--limit", "0"],
    ["memory", "search", "q", "--limit", "-3"],
])
def test_parser_rechaza_argumentos_fuera_de_rango(argv):
    with pytest.raises(SystemExit) as ei:
        build_parser().parse_args(argv)
    assert ei.value.code == 2


def test_parser_acepta_puerto_valido():
    assert build_parser().parse_args(["ui", "--port", "8080"]).port == 8080


# ------------------------------------------------------------ _print

def test_print_tolera_objetos_no_serializables(capsys):
    _print({"ruta": Path("C:/a b/ñ"), "conjunto": {1}})
    assert "ñ" in capsys.readouterr().out


# ------------------------------------------------------------ gateway stop

def test_gateway_stop_no_mata_pids_invalidos(monkeypatch, capsys):
    from atlasgeo_ai.gateway import daemon as gw_daemon
    from atlasgeo_ai.views.cli import handlers

    async def sin_respuesta(*_a, **_k):
        raise ConnectionRefusedError

    killed: list = []
    removed: list = []
    monkeypatch.setattr(gw_daemon, "send_control_command", sin_respuesta)
    monkeypatch.setattr(gw_daemon, "remove_lock_file", lambda *a, **k: removed.append(1))
    monkeypatch.setattr(os, "kill", lambda pid, sig: killed.append(pid))
    for pid in (0, -5, 1, os.getpid(), "123", None, True):
        monkeypatch.setattr(gw_daemon, "read_lock_file", lambda p=pid: {"pid": p})
        handlers._cmd_gateway_stop(_ns())
    assert killed == []
    assert len(removed) == 7


# ------------------------------------------------------------ borrados peligrosos

def test_workspace_remove_delete_no_borra_carpeta_fuera_del_perfil(tmp_path, monkeypatch, capsys):
    from atlasgeo_ai.commands import workspace_cmd
    from atlasgeo_ai.tools import resources

    home = tmp_path / "home"
    monkeypatch.setenv("ATLASGEO_HOME", str(home))
    datos = tmp_path / "Documentos del usuario"
    datos.mkdir()
    (datos / "tesis.docx").write_text("importante", encoding="utf-8")

    cfg = _ns(list_workspaces=lambda: {"ws": {"origen": "creado", "path": str(datos)}})
    monkeypatch.setattr(workspace_cmd, "AtlasConfig", lambda: cfg)
    monkeypatch.setattr(resources, "remove_workspace", lambda alias: {"estado": "desregistrado"})
    workspace_cmd.workspace_remove(_ns(alias="ws", delete=True))
    assert (datos / "tesis.docx").exists()
    assert "no se borra" in capsys.readouterr().out


def test_workspace_remove_delete_borra_lo_creado_bajo_el_perfil(tmp_path, monkeypatch):
    from atlasgeo_ai.commands import workspace_cmd
    from atlasgeo_ai.paths import workspace_dir
    from atlasgeo_ai.tools import resources

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    carpeta = workspace_dir() / "mio"
    carpeta.mkdir(parents=True)
    cfg = _ns(list_workspaces=lambda: {"mio": {"origen": "creado", "path": str(carpeta)}})
    monkeypatch.setattr(workspace_cmd, "AtlasConfig", lambda: cfg)
    monkeypatch.setattr(resources, "remove_workspace", lambda alias: {"estado": "desregistrado"})
    workspace_cmd.workspace_remove(_ns(alias="mio", delete=True))
    assert not carpeta.exists()


@pytest.mark.parametrize("nombre", ["..", "", ".", "../otra", "a/../.."])
def test_skill_remove_no_sale_de_la_carpeta_de_skills(tmp_path, monkeypatch, nombre):
    from atlasgeo_ai.commands import skill_cmd
    from atlasgeo_ai.paths import user_skills_dir

    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    skills = user_skills_dir()
    (skills / "legit").mkdir(parents=True)
    (skills / "legit" / "SKILL.md").write_text("x", encoding="utf-8")
    vecina = tmp_path / "home" / "otra"
    vecina.mkdir()
    (vecina / "dato.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(skill_cmd.resources, "remove_skill",
                        lambda name, yes=True: {"estado": "eliminada", "skill": name})
    skill_cmd.cmd_remove(_ns(name=nombre))
    assert (skills / "legit" / "SKILL.md").exists()
    assert (vecina / "dato.txt").exists()
    assert skills.exists()


# ------------------------------------------------------------ tablas / rutas

def test_tabla_con_markup_de_rich_no_lanza(capsys):
    pytest.importorskip("rich")
    from atlasgeo_ai.commands import db_cmd, mcp_cmd, skill_cmd, workspace_cmd

    for mod in (db_cmd, mcp_cmd, skill_cmd, workspace_cmd):
        mod._table("t [/bold]", ["a"], [["[/rojo] cierre suelto", "[bold]x"][:1], ["C:\\datos\\[2024]\\x"]])
    assert "cierre suelto" in capsys.readouterr().out


def test_spatialite_list_ruta_vacia_es_faltante(monkeypatch, capsys):
    from atlasgeo_ai.commands import db_cmd

    monkeypatch.setattr(db_cmd, "list_spatial_dbs", lambda cfg: {"a": {"path": ""}, "b": "corrupto"})
    monkeypatch.setattr(db_cmd, "AtlasConfig", lambda: None)
    db_cmd.spatialite_list(_ns())
    out = capsys.readouterr().out
    assert out.count("faltante") == 2 and " ok" not in out


def test_spatialite_add_resuelve_relativa_a_la_carpeta_actual(tmp_path, monkeypatch, capsys):
    from atlasgeo_ai.commands import db_cmd

    (tmp_path / "datos ñ.gpkg").write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    vistos = []
    monkeypatch.setattr(db_cmd, "add_spatial_db",
                        lambda alias, p: vistos.append(p) or {"db": alias, "path": p})
    db_cmd.spatialite_add(_ns(path="datos ñ.gpkg", alias="a"))
    assert vistos and Path(vistos[0]) == (tmp_path / "datos ñ.gpkg").resolve()


def test_lidar_classify_no_sobrescribe_la_nube_original(tmp_path, capsys):
    from atlasgeo_ai.commands import lidar_cmd

    nube = tmp_path / "nube origen.las"
    nube.write_bytes(b"LASF")
    args = _ns(input=str(nube), output=str(nube), method="ground", preview=False)
    with pytest.raises(SystemExit) as ei:
        lidar_cmd.lidar_classify(args)
    assert ei.value.code == 1
    assert nube.read_bytes() == b"LASF"
