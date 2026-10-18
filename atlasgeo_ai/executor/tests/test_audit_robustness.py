# ==============================================================================
# SCRIPT_ID: executor_audit_robustness_tests
# DESCRIPTION: Auditoria de seguridad/robustez del executor: sql_guard (funciones
#   de archivos de SpatiaLite, catalogos con credenciales, entradas enormes, DoS
#   cuadratico), ast_inspector (codigo enorme/anidado/no-str) y Sandbox (args no
#   str, script_id gigante, surrogates, cancelacion).
# INPUTS: {}
# OUTPUTS: {"asserts": "regresiones de la auditoria"}
# DEPENDENCIES: [pytest, executor.sql_guard, executor.ast_inspector, executor.sandbox]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai.executor.ast_inspector import inspect  # noqa: E402
from atlasgeo_ai.executor.sandbox import Sandbox  # noqa: E402
from atlasgeo_ai.executor.sql_guard import SQLGuardError, validate_read, validate_write  # noqa: E402


# ------------------------------------------------------------------ sql_guard

@pytest.mark.parametrize("sql", [
    "SELECT BlobToFile(x'00', 'c:/tmp/x.bin')",
    "SELECT BlobFromFile('c:/windows/win.ini')",
    "SELECT DumpShapefile('t', 'geom', 'c:/tmp/x', 'utf-8')",
    "SELECT DumpGeoJSON('t', 'geom', 'c:/tmp/x.json')",
    "SELECT XB_StoreXML(x'00', 'c:/tmp/x.xml')",
    'SELECT "BlobToFile"(x\'00\', \'c:/tmp/x\')',
    "SELECT/**/blobtofile/**/(x'00','x')",
])
def test_sqlite_funciones_de_archivo_bloqueadas_en_lectura_y_escritura(sql):
    with pytest.raises(SQLGuardError):
        validate_read(sql, "sqlite")
    with pytest.raises(SQLGuardError):
        validate_write("INSERT INTO t SELECT " + sql[len("SELECT "):] if sql.startswith("SELECT ") else sql, "sqlite",
                       confirm_destructive=True)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM pg_authid",
    "SELECT rolname, rolpassword FROM pg_catalog.pg_authid",
    "SELECT * FROM pg_shadow",
    'SELECT * FROM "pg_shadow"',
    "SELECT * FROM pg_user_mappings",
])
def test_pg_catalogos_con_credenciales_bloqueados(sql):
    with pytest.raises(SQLGuardError):
        validate_read(sql, "postgres")


def test_pg_tablas_normales_siguen_pasando():
    assert validate_read("SELECT * FROM pg_catalog.pg_tables", "postgres")
    assert validate_read("SELECT * FROM authors", "postgres")


@pytest.mark.parametrize("dialect", ["sqlite", "postgres"])
def test_sql_gigante_o_vacio_se_rechaza_sin_colgarse(dialect):
    t0 = time.monotonic()
    with pytest.raises(SQLGuardError):
        validate_read("SELECT " + "1," * 150_000 + "1", dialect)      # > MAX_SQL_CHARS
    with pytest.raises(SQLGuardError):
        validate_read("   \n\t ", dialect)
    with pytest.raises(SQLGuardError):
        validate_read("SELECT 1\x00; DROP TABLE t", dialect)
    assert time.monotonic() - t0 < 5


def test_anidamiento_profundo_no_usa_recursion():
    sql = "SELECT " + "(" * 5000 + "1" + ")" * 5000
    assert validate_read(sql, "sqlite")      # tokenizador iterativo: no hay RecursionError
    with pytest.raises(SQLGuardError):
        validate_read("SELECT " + "(" * 5000 + "1", "sqlite")


def test_truncate_repetidos_no_es_cuadratico():
    # 15k "(TRUNCATE" sin CASCADE: antes recorria la cola por cada uno (O(n^2)).
    sql = "WITH a AS " + "(TRUNCATE t) " * 15_000
    t0 = time.monotonic()
    with pytest.raises(SQLGuardError):                       # pide confirmacion destructiva
        validate_write(sql, "postgres")
    assert time.monotonic() - t0 < 5


def test_truncate_cascade_sigue_bloqueado_incluso_con_confirmacion():
    with pytest.raises(SQLGuardError):
        validate_write("TRUNCATE t CASCADE", "postgres", confirm_destructive=True)


@pytest.mark.parametrize("sql", [
    "SELECT 1; SELECT 2",
    "SELECT 1 /* ; */ ; DROP TABLE t",
    "SELECT 1\u200b; DROP TABLE t",
    "SELECT 'a'; DROP TABLE t",
    "ATTACH DATABASE 'x.db' AS x",
    "PRAGMA writable_schema = 1",
    "PRAGMA table_info(t) ; PRAGMA journal_mode=off",
    "SELECT 1 UNION SELECT load_extension('evil.dll')",
])
def test_bypass_clasicos_sqlite(sql):
    with pytest.raises(SQLGuardError):
        validate_read(sql, "sqlite")


# --------------------------------------------------------------- ast_inspector

def test_ast_codigo_enorme_o_invalido_no_lanza_excepcion():
    casos = [
        "x=" + "+".join(["1"] * 20_000),            # RecursionError en ast.parse
        "x=a" + ".b" * 20_000,
        "x='\ud800'",                                # surrogate suelto
        "print(1)\x00",
        None,
        b"print(1)",
    ]
    for code in casos:
        res = inspect(code)                          # type: ignore[arg-type]
        assert res, f"un codigo que no se pudo analizar no debe darse por seguro: {str(code)[:20]!r}"


def test_ast_sigue_detectando_lo_obvio():
    assert inspect("import os\nos.system('x')")
    assert not inspect("import math\nprint(math.pi)")


# --------------------------------------------------------------------- sandbox

@pytest.fixture()
def sb(tmp_path):
    return Sandbox(logger=logging.getLogger("t_audit_sbx"), base_dir=tmp_path / "sbx")


def _run(sb, code, **kw):
    return asyncio.run(sb.run_python(code, script_id=kw.pop("script_id", "t_audit"), **kw))


def test_args_no_str_se_convierten(sb):
    r = _run(sb, "import sys\nprint(sys.argv[1:])", args=[1, 2.5, None])
    assert r.success, r.error
    assert "'1'" in r.stdout and "'2.5'" in r.stdout


def test_args_que_no_es_lista_se_ignora(sb):
    r = _run(sb, "import sys\nprint(len(sys.argv))", args="abc")     # type: ignore[arg-type]
    assert r.success and r.stdout.strip() == "1"


def test_script_id_enorme_no_revienta_mkdir(sb):
    r = _run(sb, "print('ok')", script_id="a" * 500)
    assert r.success, r.error


def test_script_id_con_traversal_queda_dentro_de_base(sb):
    r = _run(sb, "print('ok')", script_id="../../../etc/passwd")
    assert r.success, r.error
    assert Path(r.workdir).resolve().is_relative_to(sb.base_dir.resolve())


def test_codigo_con_surrogate_devuelve_fallo_controlado(sb):
    r = _run(sb, "x = '\ud800'\n")
    assert r.success is False and r.error
    assert r.workdir          # el llamador puede limpiar el directorio


def test_codigo_con_nul_falla_sin_excepcion(sb):
    r = _run(sb, "print(1)\x00")
    assert r.success is False


def test_timeout_invalido_cae_al_default(sb):
    for bad in ("abc", float("nan"), -5, [1]):
        r = _run(sb, "print('x')", timeout=bad)      # type: ignore[arg-type]
        assert r.success, (bad, r.error)


def test_cancelacion_no_deja_el_script_vivo(sb):
    marker = sb.base_dir.parent / "vivo.txt"
    code = f"import time\ntime.sleep(4)\nopen(r'{marker}', 'w').write('x')\n"

    async def main():
        task = asyncio.ensure_future(sb.run_python(code, script_id="cancel"))
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(5)       # si siguiera vivo escribiria el marcador

    asyncio.run(main())
    assert not marker.exists()
