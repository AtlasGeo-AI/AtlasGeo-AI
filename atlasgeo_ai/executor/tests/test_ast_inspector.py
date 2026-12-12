# ==============================================================================
# SCRIPT_ID: executor_ast_inspector_tests
# DESCRIPTION: Tests unitarios del AST Inspector (Fase 5.2): código con
#   llamadas peligrosas debe reportar violaciones, código limpio debe
#   devolver lista vacía, y código con error de sintaxis debe reportarse
#   como hallazgo en vez de lanzar una excepción no controlada.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de inspect() / SecurityViolation"}
# DEPENDENCIES: [pytest, executor.ast_inspector]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.executor.ast_inspector import inspect  # noqa: E402


def test_eval_is_detected():
    violations = inspect("x = eval('1 + 1')")
    assert len(violations) == 1
    assert violations[0].call == "eval"


def test_exec_direct_call_is_detected():
    violations = inspect("exec('print(1)')")
    assert any(v.call == "exec" for v in violations)


def test_os_system_dotted_call_is_detected():
    code = "import os\nos.system('rm -rf /')\n"
    violations = inspect(code)
    assert any(v.call == "os.system" for v in violations)


def test_subprocess_run_is_detected():
    code = "import subprocess\nsubprocess.run(['ls'])\n"
    violations = inspect(code)
    assert any(v.call == "subprocess.run" for v in violations)


def test_clean_code_returns_empty_list():
    code = "import math\n\ndef area(r):\n    return math.pi * r ** 2\n\nprint(area(2))\n"
    assert inspect(code) == []


def test_syntax_error_reported_as_finding_not_raised():
    violations = inspect("def broken(:\n    pass")
    assert len(violations) == 1
    assert "SyntaxError" in violations[0].message or "syntax" in violations[0].message.lower()


def test_unrelated_attribute_call_not_flagged():
    code = "import math\nmath.sqrt(4)\n"
    assert inspect(code) == []


# ------------------------------------------------------------ bypasses por alias

import pytest  # noqa: E402

from atlasgeo_ai.executor.ast_inspector import (  # noqa: E402
    DEFAULT_BLOCKED_CALLS,
    HIGH_CALLS,
    declares_network,
)


@pytest.mark.parametrize(
    "code",
    [
        "from os import system\nsystem('ls')",
        "from os import system as s\ns('ls')",
        "import subprocess as sp\nsp.run(['ls'])",
        "import os as o\no.system('ls')",
        "import os\nf = os.system\nf('ls')",
        "import os\ng = os\ng.system('ls')",
        "import os\ngetattr(os, 'system')('ls')",
        "import os\ngetattr(os, 'popen')('ls')",
        "import os\nos.execv('/bin/sh', ['sh'])",
        "import os\nos.spawnl(os.P_WAIT, 'x')",
        "import os\nos.startfile('x.exe')",
        "import subprocess\nsubprocess.check_output(['ls'])",
        "import subprocess\nsubprocess.getoutput('ls')",
        "from subprocess import Popen\nPopen(['ls'])",
        "import ctypes\nctypes.CDLL('x')",
        "from ctypes import windll",
        "from ctypes import *",
        "import pty\npty.spawn('sh')",
        "import builtins\nbuiltins.eval('1')",
        "import importlib\nimportlib.import_module('os')",
        "from importlib import import_module\nimport_module('os')",
        "__import__('os').system('ls')",
        "compile('1', 'f', 'eval')",
        "import socket\nsocket.socket()",
        "from socket import create_connection\ncreate_connection(('a', 1))",
        "import shutil\nshutil.rmtree('/etc')",
        "import shutil\nshutil.move('a', '../b')",
        "x = ().__class__.__base__.__subclasses__()",
        "getattr(__builtins__, 'eval')('1')",
    ],
)
def test_alias_and_dynamic_bypasses_are_blocked(code):
    assert inspect(code), code


@pytest.mark.parametrize(
    "code",
    [
        "import math\nmath.sqrt(4)",
        "import re\nre.compile('a')",
        "import shutil\nshutil.rmtree('tmp_out')",
        "import os\nos.path.join('a', 'b')",
        "from pathlib import Path\nPath('x').write_text('y')",
    ],
)
def test_benign_code_not_flagged(code):
    assert inspect(code) == []


def test_network_allowed_only_when_declared():
    code = "import socket\nsocket.socket()"
    assert inspect(code)
    assert inspect("# NETWORK: yes\n" + code) == []
    assert inspect(code, allow_network=True) == []
    assert declares_network("# NETWORK: yes\nx=1")


def test_custom_blocked_set_still_resolves_aliases():
    v = inspect("import requests as r\nr.get('http://x')", {"requests.get"})
    assert [x.call for x in v] == ["requests.get"]


def test_high_calls_are_blocked_by_default():
    assert HIGH_CALLS <= DEFAULT_BLOCKED_CALLS


@pytest.mark.parametrize("code", [
    "import os\nvars(os)['system']('calc')",
    "import os\nos.__dict__['system']('calc')",
    "import os\ngetattr(os, 'sys' + 'tem')('calc')",
    "import sys\nsys.modules['os'].system('calc')",
    "import runpy\nrunpy.run_path('x.py')",
    "import _winapi\n_winapi.CreateProcess(None, 'calc', None, None, 0, 0, None, None, None)",
    "import webbrowser\nwebbrowser.open('file:///C:/Windows/System32/calc.exe')",
    "import asyncio.subprocess as sp\nsp.create_subprocess_shell('calc')",
    "globals()['__builtins__']",
    "f = lambda m=__builtins__: m",
])
def test_escapes_de_la_auditoria_bloqueados(code):
    assert inspect(code)


def test_multiprocessing_y_pickle_solo_avisan():
    from atlasgeo_ai.executor.ast_inspector import warnings_for

    code = "import multiprocessing, pickle\nmultiprocessing.Pool(2)\npickle.loads(b'')"
    assert not inspect(code)
    avisos = warnings_for(code)
    assert any("pickle.loads" in a for a in avisos) and any("multiprocessing" in a for a in avisos)


def test_variables_comunes_no_son_falsos_positivos():
    assert not inspect("code = 'x'\nprint(code.strip())\nobj = object()\nd = obj.__class__.__name__")
