# ==============================================================================
# SCRIPT_ID: webui_static_js_tests
# DESCRIPTION: Pruebas del front sin navegador (requieren `node`): sintaxis de
#   todos los .js propios y logica pura de navegacion/workflow ejecutada en un
#   contexto vm (js_harness.js).
# INPUTS: {}
# OUTPUTS: {"asserts": "JS valido y logica de grupos/flujo correcta"}
# DEPENDENCIES: [pytest, node]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
JS_DIR = HERE.parent / "static" / "js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node no instalado")

OWN_JS = [p for p in sorted(JS_DIR.glob("*.js"))]


@pytest.mark.parametrize("path", OWN_JS, ids=lambda p: p.name)
def test_js_sintaxis_valida(path):
    r = subprocess.run([NODE, "--check", str(path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_logica_de_navegacion_y_workflow():
    r = subprocess.run([NODE, str(HERE / "js_harness.js")], capture_output=True, text=True, timeout=60)
    out = (r.stdout.strip().splitlines() or ["{}"])[-1]
    data = json.loads(out) if out.startswith("{") else {"failed": [r.stderr]}
    assert r.returncode == 0, data.get("failed") or r.stderr
    assert data["total"] >= 8
