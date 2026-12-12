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

from atlasgeo_ai.builtin_mcps.envi.core import catalog, install  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.idl import codegen  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.ops import display, tasks  # noqa: E402
from atlasgeo_ai.builtin_mcps.envi.session import bridge, manager  # noqa: E402


# ----------------------------- literales IDL -----------------------------

@pytest.mark.parametrize("valor", ["a\nspawn,'calc'", "a\rb", "x\x00y"])
def test_literales_rechazan_saltos_de_linea_y_nul(valor):
    with pytest.raises(ValueError):
        codegen.q(valor)
    with pytest.raises(ValueError):
        codegen.idl_input("String", valor)
    with pytest.raises(ValueError):
        codegen.idl_input("ENVIRaster", valor)


def test_apostrofe_se_duplica_y_no_cierra_el_literal():
    assert codegen.q("O'Brien'; spawn, 'x") == "'O''Brien''; spawn, ''x'"


@pytest.mark.parametrize("valor,esperado", [
    (float("nan"), "!values.d_nan"),
    (float("inf"), "!values.d_infinity"),
    (float("-inf"), "-!values.d_infinity"),
])
def test_float_no_finito_no_genera_identificadores_idl(valor, esperado):
    assert codegen.idl_input("Double", valor) == esperado


def test_ruta_con_apostrofe_en_perfil_de_usuario():
    """C:/Users/O'Brien/... rompia '!path=!path+...' y el .pro del puente."""
    assert codegen.path_lit(r"C:\Users\O'Brien\Temp") == "'C:/Users/O''Brien/Temp'"


def test_lanzar_envi_como_el_acceso_directo_sin_workbench(tmp_path, monkeypatch):
    """La ruta del buzon (aunque tenga apostrofes) viaja por variable de entorno, nunca dentro de codigo IDL."""
    d = tmp_path / "O'Brien" / "envi_bridge"
    monkeypatch.setenv("ATLASGEO_ENVI_BRIDGE_DIR", str(d))
    monkeypatch.setenv("ENVI_USER_EXTENSIONS_DIR", str(tmp_path / "ext"))
    exe = tmp_path / "ENVI56" / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    rt = install.envi_rt_sav(exe)
    rt.parent.mkdir(parents=True)
    rt.write_bytes(b"sav")
    monkeypatch.delenv("ENVI_HOME", raising=False)
    capturado = {}

    class P:
        pid = 1

        def poll(self):
            return None

    def fake_popen(cmd, **kw):
        capturado["cmd"], capturado["env"] = cmd, kw["env"]
        return P()

    monkeypatch.setattr(manager.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(manager.bridge, "state", lambda: {"state": "alive"})
    registrados = []
    monkeypatch.setattr(manager, "register_pid", lambda sw, pid, exe=None: registrados.append((sw, pid)))
    s = manager.Session()
    assert s._launch(exe, 5.0) is None
    assert capturado["cmd"] == [str(exe), "-novm", str(rt)]
    assert capturado["env"]["ATLASGEO_ENVI_BRIDGE_DIR"] == str(d) and capturado["env"]["ATLASGEO_ENVI_OWNER"] == "atlasgeo"
    assert (tmp_path / "ext" / bridge.EXTENSION_FILE).is_file() and s.notice   # la extension se instalo sola
    assert registrados == [("envi", 1)]          # 'Matar programa' puede cerrar solo este, nunca tu ENVI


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
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    cat = catalog.catalog.__wrapped__(str(exe))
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
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    monkeypatch.setenv("ENVI_HOME", str(home))
    monkeypatch.setattr(install, "find_exe", lambda: exe)
    catalog.catalog.cache_clear()
    llamadas = []
    monkeypatch.setattr(manager, "run_body", lambda *a, **k: llamadas.append(a) or {"error": "no debe ejecutarse"})
    yield llamadas
    catalog.catalog.cache_clear()


def test_salida_igual_a_entrada_se_rechaza_incluso_con_overwrite(tarea_falsa, tmp_path):
    original = tmp_path / "original.dat"
    original.write_bytes(b"datos")
    res = tasks.run_task_impl(
        "Copiar", {"input_raster": str(original), "output_raster_uri": str(original)}, overwrite=True, timeout=10
    )
    assert "entrada" in res["error"] and tarea_falsa == []
    assert original.read_bytes() == b"datos"


def test_parametro_con_salto_de_linea_se_rechaza_antes_de_ejecutar(tarea_falsa, tmp_path):
    original = tmp_path / "a.dat"
    original.write_bytes(b"x")
    res = tasks.run_task_impl(
        "Copiar", {"input_raster": str(original), "output_raster_uri": str(tmp_path / "o\nspawn,'calc'.dat")},
        timeout=10,
    )
    assert "no valido" in res["error"] and tarea_falsa == []


def test_tarea_valida_genera_el_codigo_esperado(tarea_falsa, tmp_path):
    original = tmp_path / "a.dat"
    original.write_bytes(b"x")
    tasks.run_task_impl("Copiar", {"input_raster": str(original)}, output_dir=str(tmp_path / "out"), timeout=10)
    assert len(tarea_falsa) == 1
    body = tarea_falsa[0][1]
    assert body[0] == "t = ENVITask('Copiar')" and "t.Execute" in body
    assert any(line.startswith("t.OUTPUT_RASTER_URI = ") and "Copiar_raster" in line for line in body)


def test_no_autoasigna_la_uri_de_una_salida_opcional(tmp_path, monkeypatch):
    """Regresion (Prueba10): SetRasterMetadata fallaba con 'OUTPUT_RASTER_URI property can not be manually set'."""
    home = _home_con_tareas(tmp_path, {"t": {
        "name": "SetMeta",
        "parameters": [
            {"name": "input_raster", "type": "ENVIRaster", "direction": "INPUT", "required": True},
            {"name": "output_raster_URI", "type": "ENVIURI", "direction": "INPUT"},
            {"name": "output_raster", "type": "ENVIRaster", "direction": "OUTPUT", "required": False,
             "uri_param": "output_raster_URI"},
        ],
    }})
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    monkeypatch.setenv("ENVI_HOME", str(home))
    monkeypatch.setattr(install, "find_exe", lambda: exe)
    catalog.catalog.cache_clear()
    llamadas = []
    monkeypatch.setattr(manager, "run_body", lambda *a, **k: llamadas.append(a) or {"error": "x"})
    original = tmp_path / "a.dat"
    original.write_bytes(b"x")
    try:
        tasks.run_task_impl("SetMeta", {"input_raster": str(original)}, timeout=10)
    finally:
        catalog.catalog.cache_clear()
    assert llamadas and not any("output_raster_URI" in line for line in llamadas[0][1])


def test_la_salida_se_detecta_por_uri_param_y_no_por_el_nombre(tmp_path, monkeypatch):
    """Si el .task enlaza la salida con su URI (`uri_param`), se usa ese enlace aunque el nombre no diga OUTPUT."""
    home = _home_con_tareas(tmp_path, {"t": {
        "name": "Clasificar",
        "parameters": [
            {"name": "INPUT_RASTER", "type": "ENVIRaster", "direction": "INPUT", "required": True},
            {"name": "RESULT_URI", "type": "ENVIURI", "direction": "INPUT"},
            {"name": "LOOKUP_URI", "type": "ENVIURI", "direction": "INPUT"},
            {"name": "RESULT", "type": "ENVIRaster", "direction": "OUTPUT", "required": True, "uri_param": "RESULT_URI"},
        ],
    }})
    exe = home / "IDL88" / "bin" / "bin.x86_64" / "idlrt.exe"
    monkeypatch.setenv("ENVI_HOME", str(home))
    monkeypatch.setattr(install, "find_exe", lambda: exe)
    catalog.catalog.cache_clear()
    llamadas = []
    monkeypatch.setattr(manager, "run_body", lambda *a, **k: llamadas.append(a) or {"error": "x"})
    entrada = tmp_path / "a.dat"
    entrada.write_bytes(b"x")
    try:
        tasks.run_task_impl("Clasificar", {"input_raster": str(entrada)}, output_dir=str(tmp_path / "out"), timeout=10)
    finally:
        catalog.catalog.cache_clear()
    body = llamadas[0][1]
    assert any(line.startswith("t.RESULT_URI = ") and "Clasificar_result" in line for line in body)
    assert not any(line.startswith("t.LOOKUP_URI") for line in body)       # URI de entrada: no se inventa


def test_find_idl_tool_busca_en_envi_home(tmp_path, monkeypatch):
    bindir = tmp_path / "ENVI61" / "IDL90" / "bin" / "bin.x86_64"
    bindir.mkdir(parents=True)
    (bindir / "envi_idl.exe").write_bytes(b"")
    monkeypatch.delenv("ENVI_IDL_EXE", raising=False)
    monkeypatch.setenv("ENVI_HOME", str(tmp_path / "ENVI61"))
    assert install.find_idl_tool("envi_idl.exe") == bindir / "envi_idl.exe"
    assert install.find_idl_tool("no_existe.exe") is None


def test_display_con_ruta_hostil_devuelve_error(tmp_path, monkeypatch):
    hostil = tmp_path / "x.dat"
    hostil.write_bytes(b"x")
    monkeypatch.setattr(install, "need_exe", lambda: (Path("idlrt.exe"), None))
    monkeypatch.setattr(manager, "run_body", lambda *a, **k: {"error": "no debe ejecutarse"})
    monkeypatch.setattr(codegen, "q", lambda v: (_ for _ in ()).throw(ValueError("hostil")))
    res = display.display_impl([str(hostil)])
    assert "no valida" in res["error"]


def test_salidas_sin_entradas_van_al_workspace_y_no_a_temp(monkeypatch, tmp_path):
    """Sin entradas de archivo ni output_dir, los productos van a <workspace>/outputs/envi (antes a %TEMP%)."""
    import pytest

    from atlasgeo_ai.builtin_mcps.envi.ops import tasks
    from atlasgeo_ai.gateway import workspace

    monkeypatch.setattr(workspace, "focus_workspace", lambda: "ws")
    monkeypatch.setattr(workspace, "_workspace_root", lambda name: tmp_path / name)
    assert tasks.default_out_root(None) == tmp_path / "ws" / "outputs" / "envi"
    assert tasks.default_out_root(tmp_path / "datos") == tmp_path / "datos" / tasks.OUTPUTS_SUBDIR
    monkeypatch.setattr(workspace, "focus_workspace", lambda: "")
    with pytest.raises(tasks._Rejected, match="output_dir"):
        tasks.default_out_root(None)
