# ==============================================================================
# SCRIPT_ID: rustgis_toolbox_tests
# DESCRIPTION: Plugin AtlasGeo-AI de RustGIS: regla de carga de una tool, parametros, protocolo de un plugin de
#   proceso (pedido -> log/progreso -> resultado), plugin.json generado y main.py ejecutado como lo lanza RustGIS.
# INPUTS: {}
# OUTPUTS: {"asserts": "builtin_mcps.rustgis.toolbox"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

from atlasgeo_ai.builtin_mcps.rustgis.toolbox import host, plugin
from atlasgeo_ai.builtin_mcps.rustgis.toolbox import tools as toolbox

CONTAR = '''
class contar_por_clase:
    label = "Contar por clase"
    description = "Cuenta las entidades de una capa por el valor de un campo."
    parameters = [
        {"name": "capa", "kind": "vectorLayer", "label": "Capa"},
        {"name": "campo", "kind": "field", "label": "Campo"},
        {"name": "minimo", "kind": "number", "default": 1},
        {"name": "orden", "kind": "choice", "choices": ["asc", "desc"], "default": "desc"},
    ]

    def execute(self, ctx, params):
        print("esto no debe ensuciar el protocolo")
        ctx.progress("contando")
        conteo = {}
        for f in ctx.features(params["capa"]):
            clave = f["properties"][params["campo"]]
            conteo[clave] = conteo.get(clave, 0) + 1
        filas = sorted((k, n) for k, n in conteo.items() if n >= params["minimo"])
        return {"messages": [f"{k}: {n}" for k, n in filas], "total": len(filas)}
'''

FALLA = '''
class falla:
    parameters = [{"name": "capa", "kind": "layer"}]

    def execute(self, ctx, params):
        raise RuntimeError("sin datos")
'''

CAPA = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"uso": "bosque"}, "geometry": {"type": "Point", "coordinates": [-75.4, -10.6]}},
    {"type": "Feature", "properties": {"uso": "bosque"}, "geometry": {"type": "Point", "coordinates": [-75.5, -10.6]}},
    {"type": "Feature", "properties": {"uso": "pasto"}, "geometry": {"type": "Point", "coordinates": [-75.6, -10.7]}},
]}


@pytest.fixture
def carpeta(tmp_path):
    (tmp_path / "contar_por_clase.py").write_text(CONTAR, encoding="utf-8")
    (tmp_path / "falla.py").write_text(FALLA, encoding="utf-8")
    return tmp_path


def _pedido(tool_id, params):
    return {"abi": 1, "kind": "tool", "id": tool_id, "params": params, "layers": {"usos": CAPA}, "lang": "es"}


def test_regla_de_carga(tmp_path, carpeta):
    tools, errors = toolbox.load_tools(carpeta)
    assert [t.__name__ for t in tools] == ["contar_por_clase", "falla"] and errors == {}
    (tmp_path / "otro_nombre.py").write_text(CONTAR, encoding="utf-8")
    (tmp_path / "tipo_malo.py").write_text(CONTAR.replace("contar_por_clase", "tipo_malo")
                                           .replace('"kind": "number"', '"kind": "entero"'), encoding="utf-8")
    (tmp_path / "sin_opciones.py").write_text(CONTAR.replace("contar_por_clase", "sin_opciones")
                                              .replace('"choices": ["asc", "desc"], ', ""), encoding="utf-8")
    _, errors = toolbox.load_tools(tmp_path)
    assert "clase llamada como el archivo" in errors["otro_nombre.py"]
    assert "entero" in errors["tipo_malo.py"]
    assert "choices" in errors["sin_opciones.py"]


def test_parametros_por_defecto_tipos_y_opciones(carpeta):
    tool, _ = toolbox.load_tool(carpeta / "contar_por_clase.py")
    params, problem = toolbox.resolve_params(tool, {"capa": "usos", "campo": "uso", "minimo": "2"})
    assert problem is None and params == {"capa": "usos", "campo": "uso", "minimo": 2.0, "orden": "desc"}
    assert "faltan ['campo']" in toolbox.resolve_params(tool, {"capa": "usos"})[1]
    assert "debe ser una de" in toolbox.resolve_params(tool, {"capa": "usos", "campo": "uso", "orden": "x"})[1]
    assert "debe ser number" in toolbox.resolve_params(tool, {"capa": "u", "campo": "c", "minimo": "dos"})[1]


def test_protocolo_resultado_progreso_y_salida_limpia(carpeta):
    salida = io.StringIO()
    pedido = _pedido("contar-por-clase", {"capa": "usos", "campo": "uso"})
    host.main(carpeta, stdin=io.StringIO(json.dumps(pedido) + "\n"), stdout=salida)
    lineas = [json.loads(line) for line in salida.getvalue().splitlines()]   # todo lo escrito es protocolo
    assert lineas[0] == {"progress": "contando"}
    assert lineas[-1] == {"ok": {"messages": ["bosque: 2", "pasto: 1", '{"total": 2}'], "layers": []}}


def test_errores_de_la_tool_y_pedidos_invalidos(carpeta):
    vistos = []
    res = host.run_request(_pedido("falla", {"capa": "usos"}), carpeta, vistos.append)
    assert res == {"error": "RuntimeError: sin datos"} and any("Traceback" in v["log"] for v in vistos)
    assert "no existe la tool" in host.run_request(_pedido("nada", {}), carpeta, vistos.append)["error"]
    assert "solo tiene tools" in host.run_request({"kind": "command", "id": "x"}, carpeta, vistos.append)["error"]
    res = host.run_request(_pedido("contar-por-clase", {"capa": "otra", "campo": "uso"}), carpeta, vistos.append)
    assert "no envio la capa 'otra'" in res["error"]


def test_manifest_del_plugin(carpeta):
    data = plugin.manifest(toolbox.load_tools(carpeta)[0])
    assert data["id"] == "atlasgeoai" and data["runtime"] == "process" and data["run"] == [sys.executable, "main.py"]
    contar = data["tools"][0]
    assert contar["id"] == "contar-por-clase" and contar["toolbox"] == "AtlasGeo-AI"
    assert contar["summary"] == "Cuenta las entidades de una capa por el valor de un campo."
    por_nombre = {p["name"]: p for p in contar["params"]}
    assert por_nombre["capa"]["required"] is True and por_nombre["minimo"]["required"] is False
    assert por_nombre["orden"]["choices"] == ["asc", "desc"]
    assert data["permissions"] == []
    assert plugin.run_id("contar_por_clase") == "plugin:atlasgeoai/contar-por-clase"


def test_archivo_pide_permiso_files(tmp_path):
    (tmp_path / "leer_csv.py").write_text(
        "class leer_csv:\n    parameters = [{'name': 'tabla', 'kind': 'file', 'extensions': ['csv']}]\n"
        "    def execute(self, ctx, params):\n        return params['tabla']\n", encoding="utf-8")
    assert plugin.manifest(toolbox.load_tools(tmp_path)[0])["permissions"] == ["files"]


def test_main_py_como_lo_lanza_rustgis(carpeta):
    (carpeta / "rota.py").write_text("class rota(:\n", encoding="utf-8")
    written = plugin.write_plugin(carpeta)
    assert written["tools"] == ["contar_por_clase", "falla"] and "rota.py" in written["errors"]
    manifest = json.loads((carpeta / "plugin.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in manifest["tools"]] == ["contar-por-clase", "falla"]
    pedido = _pedido("contar-por-clase", {"capa": "usos", "campo": "uso", "minimo": 2})
    proc = subprocess.run(manifest["run"], cwd=carpeta, input=json.dumps(pedido) + "\n", capture_output=True,
                          text=True, encoding="utf-8", timeout=60)
    ultima = json.loads(proc.stdout.splitlines()[-1])
    assert ultima["ok"]["messages"][0] == "bosque: 2", proc.stderr
    assert "no debe ensuciar" in proc.stderr


def test_estado_sin_rustgis_cli_dice_el_motivo(monkeypatch):
    monkeypatch.setattr(plugin, "_cli", lambda *a: {"error": "No se encontro rustgis-cli"})
    assert plugin.status() == {"ok": False, "error": "No se encontro rustgis-cli"}
    assert plugin.install(None)["ok"] is False


def test_rustgis_no_anida_grupos_y_el_grupo_queda_en_la_ficha(tmp_path):
    (tmp_path / "agrupada.py").write_text(CONTAR.replace("contar_por_clase", "agrupada").replace(
        'label = "Contar por clase"', 'label = "Contar por clase"\n    group = "Conteos"'), encoding="utf-8")
    tool = toolbox.load_tools(tmp_path)[0][0]
    assert plugin.manifest([tool])["tools"][0]["toolbox"] == "AtlasGeo-AI"
    assert toolbox.describe(tool)["group"] == "Conteos"
