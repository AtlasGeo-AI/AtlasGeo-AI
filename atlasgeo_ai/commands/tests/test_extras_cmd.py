# ==============================================================================
# SCRIPT_ID: test_extras_cmd
# DESCRIPTION: Tests de `atlasgeo install extras`: resolucion de nombres, lectura de los extras
#   de pyproject, comando de instalacion (checkout y entorno aislado) y errores claros.
# INPUTS: {}
# OUTPUTS: {"asserts": "pytest"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import argparse
import sys

import pytest

from atlasgeo_ai.commands import extras_cmd


def test_resolve_une_nombres_sueltos_y_separados_por_coma_sin_duplicados():
    assert extras_cmd.resolve(["lidar,geo", "lidar"]) == ["lidar", "geo"]


def test_resolve_all_excluye_lidar_pdal():
    todos = extras_cmd.resolve([], select_all=True)
    assert "lidar-pdal" not in todos
    assert {"lidar", "geo", "remote_sensing"} <= set(todos)
    assert not {"lidar-ml", "lidar-gpu"} & set(todos)             # unificados en `lidar`


def test_resolve_rechaza_un_extra_desconocido():
    with pytest.raises(ValueError, match="foo"):
        extras_cmd.resolve(["lidar", "foo"])


def test_cada_extra_declarado_tiene_requisitos_en_pyproject():
    for name in extras_cmd.EXTRAS:
        assert extras_cmd.requirements_of(name), f"el extra {name} no tiene requisitos"


def test_requirements_of_normaliza_guion_bajo(monkeypatch):
    monkeypatch.setattr(extras_cmd, "_requirements", lambda: ['pystac-client>=0.8; extra == "remote-sensing"'])
    assert extras_cmd.requirements_of("remote_sensing") == ["pystac-client>=0.8"]


def test_comando_en_entorno_aislado_instala_en_este_python_y_junta_extras(monkeypatch):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: "uv")
    cmd, cwd = extras_cmd.build_command(["lidar", "remote_sensing"], checkout=False)
    assert cwd is None
    assert cmd[:5] == ["uv", "pip", "install", "--python", sys.executable]
    assert "rasterio>=1.3.0" in cmd
    assert cmd.count("rasterio>=1.3.0") == 1   # compartido por dos extras: se pide una sola vez


def test_comando_en_checkout_usa_uv_sync_inexact(monkeypatch):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: "uv")
    cmd, cwd = extras_cmd.build_command(["lidar", "geo"], checkout=True)
    assert cmd == ["uv", "sync", "--inexact", "--extra", "lidar", "--extra", "geo"]
    assert cwd is not None


def test_sin_uv_da_un_error_claro(monkeypatch):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: None)
    with pytest.raises(RuntimeError, match="uv"):
        extras_cmd.build_command(["lidar"], checkout=False)


def test_missing_incluye_extras_del_propio_paquete(monkeypatch):
    """`laspy[lazrs]` instalado sin lazrs debe contar como incompleto."""
    versiones = {"laspy": "2.5.0"}

    def fake_version(name):
        if name in versiones:
            return versiones[name]
        raise extras_cmd.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(extras_cmd.metadata, "version", fake_version)
    monkeypatch.setattr(extras_cmd.metadata, "requires", lambda _n: ['lazrs>=0.7; extra == "lazrs"'])
    assert extras_cmd._missing_in("laspy[lazrs]>=2.5.0") == ["lazrs"]


def test_run_dry_run_muestra_el_comando_y_no_instala(monkeypatch, capsys):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: "uv")
    llamadas = []
    monkeypatch.setattr(extras_cmd.subprocess, "run", lambda *a, **k: llamadas.append(a))
    args = argparse.Namespace(nombres=["lidar"], all=False, list=False, dry_run=True)
    extras_cmd.run(args)
    assert "uv" in capsys.readouterr().out
    assert llamadas == []


def test_run_con_extra_desconocido_sale_con_codigo_2():
    args = argparse.Namespace(nombres=["nope"], all=False, list=False, dry_run=True)
    with pytest.raises(SystemExit) as exc:
        extras_cmd.run(args)
    assert exc.value.code == 2


def test_run_propaga_el_codigo_de_error_de_uv(monkeypatch):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: "uv")

    class R:
        returncode = 3

    monkeypatch.setattr(extras_cmd.subprocess, "run", lambda *a, **k: R())
    args = argparse.Namespace(nombres=["geo"], all=False, list=False, dry_run=False)
    with pytest.raises(SystemExit) as exc:
        extras_cmd.run(args)
    assert exc.value.code == 3


RECIBO = {"requirements": [{"name": "atlasgeo-ai"}, {"name": "geopandas", "specifier": ">=1.0"}]}


def test_tool_command_conserva_lo_registrado_y_suma_los_extras_nuevos(monkeypatch):
    monkeypatch.setattr(extras_cmd, "requirements_of", lambda e: {"lidar": ["rasterio>=1.3.0", "numpy>=1.26.0"]}[e])
    cmd = extras_cmd.build_tool_command("uv", ["lidar"], RECIBO)
    assert cmd[:4] == ["uv", "tool", "install", "atlasgeo-ai"]
    withs = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--with"]
    assert withs == ["geopandas>=1.0", "rasterio>=1.3.0", "numpy>=1.26.0"]


def test_tool_command_no_duplica_si_se_pide_dos_veces(monkeypatch):
    monkeypatch.setattr(extras_cmd, "requirements_of", lambda e: ["geopandas>=1.0"])
    cmd = extras_cmd.build_tool_command("uv", ["geo"], RECIBO)
    assert cmd.count("geopandas>=1.0") == 1


@pytest.mark.parametrize("origen", ["path", "directory"])
def test_tool_command_reinstala_desde_el_mismo_whl_o_carpeta(monkeypatch, tmp_path, origen):
    fuente = tmp_path / "atlasgeo_ai-1.0-py3-none-any.whl"
    fuente.write_bytes(b"whl") if origen == "path" else fuente.mkdir()
    monkeypatch.setattr(extras_cmd, "requirements_of", lambda e: ["laspy[lazrs]>=2.7.0"])
    recibo = {"requirements": [{"name": "atlasgeo-ai", origen: str(fuente)}, {"name": "geopandas"}]}
    cmd = extras_cmd.build_tool_command("uv", ["lidar"], recibo)
    assert cmd[:4] == ["uv", "tool", "install", f"atlasgeo-ai @ {fuente.resolve().as_uri()}"]
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "--with"] == ["geopandas", "laspy[lazrs]>=2.7.0"]


def test_tool_command_con_el_whl_movido_explica_como_reinstalar(tmp_path):
    recibo = {"requirements": [{"name": "atlasgeo-ai", "path": str(tmp_path / "ya_no_esta.whl")}]}
    with pytest.raises(RuntimeError, match=r"ya no existe.*\[lidar\]"):
        extras_cmd.build_tool_command("uv", ["lidar"], recibo)


def test_tool_command_rechaza_un_origen_que_no_se_puede_repetir():
    recibo = {"requirements": [{"name": "atlasgeo-ai", "editable": "C:/src/atlasgeo"}]}
    with pytest.raises(RuntimeError, match="editable"):
        extras_cmd.build_tool_command("uv", ["lidar"], recibo)


def test_build_command_usa_uv_tool_install_si_hay_recibo(monkeypatch):
    monkeypatch.setattr(extras_cmd.shutil, "which", lambda _n: "uv")
    monkeypatch.setattr(extras_cmd, "tool_receipt", lambda: RECIBO)
    cmd, cwd = extras_cmd.build_command(["geo"], checkout=False)
    assert cmd[1:3] == ["tool", "install"] and cwd is None
