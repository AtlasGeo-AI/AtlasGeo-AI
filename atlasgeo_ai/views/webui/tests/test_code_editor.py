"""Colores del editor de codigo (static/js/code_editor.js): cada parte del script lleva su clase y el texto queda
igual, escapado para HTML."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from html import unescape
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="requiere Node.js")

MODULE = Path(__file__).resolve().parents[1] / "static" / "js" / "code_editor.js"


def _highlight(code: str, lang: str) -> str:
    script = (f"globalThis.window = globalThis; require({json.dumps(str(MODULE))});"
              f"process.stdout.write(window.AtlasCode.highlight({json.dumps(code)}, {json.dumps(lang)}));")
    return subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True,
                          encoding="utf-8").stdout


def _tokens(html: str) -> list[tuple[str, str]]:
    return [(cls, unescape(text)) for cls, text in re.findall(r'<span class="ce-(\w+)">(.*?)</span>', html, re.S)]


def test_javascript_como_en_el_code_editor():
    code = "// NDVI\nvar ndvi = img.normalizedDifference(['nir', 'red']); /* a<b */\nMap.addLayer(ndvi, {min: -0.2});"
    html = _highlight(code, "js")
    assert unescape(re.sub(r"<[^>]+>", "", html)) == code                   # el texto no cambia
    tokens = _tokens(html)
    assert ("comment", "// NDVI") in tokens and ("comment", "/* a<b */") in tokens
    assert ("keyword", "var") in tokens and ("builtin", "Map") in tokens
    assert ("string", "'nir'") in tokens and ("number", "0.2") in tokens
    assert ("builtin", "addLayer") not in tokens                            # una propiedad no se colorea


def test_python_y_textos_sin_cerrar():
    tokens = _tokens(_highlight("def f(x):  # nota\n    return PARAMS.get('scale', 10)\ns = 'sin cerrar", "py"))
    assert ("keyword", "def") in tokens and ("comment", "# nota") in tokens and ("builtin", "PARAMS") in tokens
    assert ("number", "10") in tokens and ("string", "'sin cerrar") in tokens
