# ==============================================================================
# SCRIPT_ID: envi_robustez_tests
# DESCRIPTION: Auditoria de seguridad/robustez del MCP de ENVI sin ENVI real:
#   inyeccion en literales IDL (saltos de linea), apostrofes en rutas de usuario,
#   catalogos .task corruptos y salidas que apuntarian a un archivo de entrada.
# INPUTS: {}
# OUTPUTS: {"asserts": "el codigo IDL generado no se puede romper con entradas hostiles"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from atlasgeo_ai.builtin_mcps.envi import server as envi  # noqa: E402


# ----------------------------- literales IDL -----------------------------

@pytest.mark.parametrize("valor", ["a\nspawn,'calc'", "a\rb", "x\x00y"])
def test_literales_rechazan_saltos_de_linea_y_nul(valor):
    with pytest.raises(ValueError):
        envi._q(valor)
    with pytest.raises(ValueError):
        envi._idl_input("String", valor)
    with pytest.raises(ValueError):
        envi._idl_input("ENVIRaster", valor)


def test_apostrofe_se_duplica_y_no_cierra_el_literal():
    assert envi._q("O'Brien'; spawn, 'x") == "'O''Brien''; spawn, ''x'"


@pytest.mark.parametrize("valor,esperado", [
    (float("nan"), "!values.d_nan"),
    (float("inf"), "!values.d_infinity"),
    (float("-inf"), "-!values.d_infinity"),
])
def test_float_no_finito_no_genera_identificadores_idl(valor, esperado):
    assert envi._idl_input("Double", valor) == esperado


def test_ruta_con_apostrofe_en_perfil_de_usuario():
    """C:/Users/O'Brien/... rompia '!path=!path+...' y el .pro del bucle."""
    assert envi._sq(r"C:\Users\O'Brien\Temp") == "C:/Users/O''Brien/Temp"


def test_loop_pro_con_apostrofe_queda_balanceado(tmp_path, monkeypatch):
    box = tmp_path / "O'Brien"
    box.mkdir()
    capturado = {}

    class P:
        def poll(self):
            return None

    def fake_popen(cmd, **kw):
        capturado["cmd"] = cmd
        return P()

    monkeypatch.setattr(envi.subprocess, "Popen", fake_popen)
    envi._Session()._spawn(Path("envi_idl.exe"), box, "gui", "atlasgeo_envi_loop")
    arg = capturado["cmd"][2]
    # Todas las comillas simples del literal de ruta estan duplicadas: numero par de apostrofes.
    assert arg.count("'") % 2 == 0 and "O''Brien" in arg
    pro = (box / "atlasgeo_envi_start_gui.pro").read_text(encoding="utf-8")
    assert "O''Brien" in pro


# ----------------------------- catalogo y run_envi_task -----------------------------

def _home_con_tareas(tmp_path: Path, tareas: dict[str, object]) -> Path:
    home = tmp_path / "ENVI56"
    d = home / "resource" / "templates" / "tasks"
    d.mkdir(parents=True)
    for nombre, contenido in tareas.items():
        texto = contenido if isinstance(contenido, str) else json.dumps(contenido)
        (d / f"{nombre}.task").write_text(texto, encoding="utf-8")
    return home


def test_catalogo_ignora_tasks_corruptos(tmp_path, monkeypatch):
    home = _home_con_tareas(tmp_path, {
        "ok": {"name": "Buena", "parameters": [{"name": "INPUT_RASTER", "type": "ENVIRaster"}]},
        "params_dict": {"name": "Mala1", "parameters": {"a": 1}},
        "param_sin_name": {"name": "Mala2", "parameters": [{"type": "ENVIRaster"}]},
        "param_no_dict": {"name": "Mala3", "parameters": ["x"]},
        "nombre_num": {"name": 5, "parameters": []},
        "lista": [1, 2],
        "basura": "{no json",
    })
    monkeypatch.setenv("ENVI_HOME", str(home))
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "envi_idl.exe"
    cat = envi._catalog.__wrapped__(str(exe))
    assert set(cat) == {"buena"}


@pytest.fixture()
def tarea_falsa(tmp_path, monkeypatch):
    home = _home_con_tareas(tmp_path, {"t": {
        "name": "Copiar",
        "parameters": [
            {"name": "INPUT_RASTER", "type": "ENVIRaster", "direction": "INPUT", "required": True},
            {"name": "OUTPUT_RASTER_URI", "type": "ENVIURI", "direction": "INPUT"},
        ],
    }})
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "envi_idl.exe"
    monkeypatch.setenv("ENVI_HOME", str(home))
    monkeypatch.setattr(envi, "_find_exe", lambda: exe)
    envi._catalog.cache_clear()
    llamadas = []
    monkeypatch.setattr(envi, "_run_body", lambda *a, **k: llamadas.append(a) or {"error": "no debe ejecutarse"})
    yield llamadas
    envi._catalog.cache_clear()


def test_salida_igual_a_entrada_se_rechaza_incluso_con_overwrite(tarea_falsa, tmp_path):
    original = tmp_path / "original.dat"
    original.write_bytes(b"datos")
    res = envi._run_task_impl(
        "Copiar", {"input_raster": str(original), "output_raster_uri": str(original)}, None, True, 10
    )
    assert "entrada" in res["error"] and tarea_falsa == []
    assert original.read_bytes() == b"datos"


def test_parametro_con_salto_de_linea_se_rechaza_antes_de_ejecutar(tarea_falsa, tmp_path):
    original = tmp_path / "a.dat"
    original.write_bytes(b"x")
    res = envi._run_task_impl(
        "Copiar", {"input_raster": str(original), "output_raster_uri": str(tmp_path / "o\nspawn,'calc'.dat")},
        None, False, 10,
    )
    assert "no valido" in res["error"] and tarea_falsa == []


def test_display_con_ruta_hostil_devuelve_error(tmp_path, monkeypatch):
    hostil = tmp_path / "x.dat"
    hostil.write_bytes(b"x")
    monkeypatch.setattr(envi, "_need_exe", lambda: (Path("envi_idl.exe"), None))
    monkeypatch.setattr(envi, "_run_body", lambda *a, **k: {"error": "no debe ejecutarse"})
    monkeypatch.setattr(envi, "_q", lambda v: (_ for _ in ()).throw(ValueError("hostil")))
    res = envi._display_impl([str(hostil)])
    assert "no valida" in res["error"]
