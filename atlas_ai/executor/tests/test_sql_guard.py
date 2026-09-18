# ==============================================================================
# SCRIPT_ID: executor_sql_guard_tests
# DESCRIPTION: Tests unitarios del SQL Guard (Fase 5.3): consultas con
#   patrones de inyección conocidos deben lanzar SQLInjectionError; consultas
#   legítimas parametrizadas no deben ser rechazadas.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de validate_query() / SQLInjectionError"}
# DEPENDENCIES: [pytest, executor.sql_guard]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.executor.sql_guard import SQLInjectionError, validate_query  # noqa: E402


def test_stacked_drop_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("SELECT * FROM x; DROP TABLE x--")


def test_parameterized_select_is_allowed():
    validate_query("SELECT * FROM x WHERE id=$1")  # no debe lanzar


def test_qmark_parameterized_select_is_allowed():
    validate_query("SELECT nombre, geom FROM parcelas WHERE codigo = ?")  # no debe lanzar


def test_line_comment_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("SELECT * FROM x WHERE id=1 -- AND password='x'")


def test_block_comment_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("SELECT * FROM x /* bypass */ WHERE id=1")


def test_xp_cmdshell_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("EXEC xp_cmdshell 'dir'")


def test_load_file_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("SELECT LOAD_FILE('/etc/passwd')")


def test_into_outfile_is_rejected():
    with pytest.raises(SQLInjectionError):
        validate_query("SELECT * FROM x INTO OUTFILE '/tmp/dump.csv'")


def test_empty_query_is_allowed():
    validate_query("")
    validate_query("   ")
