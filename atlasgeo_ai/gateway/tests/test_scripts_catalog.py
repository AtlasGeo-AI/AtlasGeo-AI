# ==============================================================================
# SCRIPT_ID: gateway_scripts_catalog_tests
# DESCRIPTION: Tests del ciclo de aprendizaje (F0/F5): parseo del contrato de
#   scripts, catalogo check-first (list_generated_scripts con query), persistencia
#   de scripts PyQGIS validados y programacion de graphify update. Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de parse_contract_header/_handle_list_scripts"}
# DEPENDENCIES: [pytest, gateway.local_tools, executor.sandbox]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.executor.sandbox import parse_contract_header  # noqa: E402
from atlasgeo_ai.gateway import local_tools  # noqa: E402

SCRIPT = '''# ==============================================================================
# SCRIPT_ID: ndvi_sentinel
# DESCRIPTION: Calcula NDVI a partir de bandas rojo e infrarrojo cercano
#   de Sentinel-2 y guarda un GeoTIFF.
# INPUTS: {"red": "str ruta", "nir": "str ruta"}
# OUTPUTS: {"ndvi": "str ruta_tif"}
# DEPENDENCIES: [rasterio, numpy]
# EPSG_TARGET: dynamic
# ==============================================================================
print("hola")
'''


def test_parse_contract_header_extrae_campos_y_continuaciones():
    c = parse_contract_header(SCRIPT)
    assert c["SCRIPT_ID"] == "ndvi_sentinel"
    assert "Sentinel-2" in c["DESCRIPTION"] and "GeoTIFF" in c["DESCRIPTION"]
    assert json.loads(c["INPUTS"]) == {"red": "str ruta", "nir": "str ruta"}
    assert c["DEPENDENCIES"] == "[rasterio, numpy]"
    assert c["EPSG_TARGET"] == "dynamic"


def test_parse_contract_header_sin_cabecera():
    assert parse_contract_header("print('x')\n") == {}


def _seed(base: Path) -> None:
    (base / "executor").mkdir(parents=True)
    (base / "executor" / "ndvi_sentinel.py").write_text(SCRIPT, encoding="utf-8")
    (base / "executor" / "buffer_simple.py").write_text(
        SCRIPT.replace("ndvi_sentinel", "buffer_simple")
        .replace("NDVI", "buffer")
        .replace('"ndvi"', '"buf"')
        .replace("Sentinel-2", "vectorial"),
        encoding="utf-8",
    )


def _solo_runtime(monkeypatch, tmp_path):
    """Aísla el catálogo: solo el runtime de la prueba (sin cerebros reales)."""
    from atlasgeo_ai.tools import script_registry

    monkeypatch.setattr(local_tools, "SCRIPTS_PATH", str(tmp_path))
    monkeypatch.setattr(script_registry, "brain_script_dirs", lambda: [])


def test_list_scripts_devuelve_contrato(tmp_path, monkeypatch):
    _solo_runtime(monkeypatch, tmp_path)
    _seed(tmp_path)
    res = asyncio.run(local_tools._handle_list_scripts({}))
    data = json.loads(res["content"][0]["text"])
    ids = {e["script_id"] for e in data["executor"]}
    assert ids == {"ndvi_sentinel", "buffer_simple"}
    assert all(e["description"] for e in data["executor"])


def test_list_scripts_query_filtra_y_ordena(tmp_path, monkeypatch):
    _solo_runtime(monkeypatch, tmp_path)
    _seed(tmp_path)
    res = asyncio.run(local_tools._handle_list_scripts({"query": "ndvi sentinel"}))
    data = json.loads(res["content"][0]["text"])
    assert [e["script_id"] for e in data["executor"]] == ["ndvi_sentinel"]

    res = asyncio.run(local_tools._handle_list_scripts({"query": "inexistente_xyz"}))
    assert json.loads(res["content"][0]["text"]) == {}


def test_schedule_update_sin_graphify_no_falla(monkeypatch):
    import atlasgeo_ai.tools.graphify_mgr as gm

    monkeypatch.setattr(gm, "_graphify_bin", lambda: None)
    assert gm.schedule_update()["estado"] == "omitido"
