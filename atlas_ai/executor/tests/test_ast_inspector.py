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

from atlas_ai.executor.ast_inspector import inspect  # noqa: E402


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
