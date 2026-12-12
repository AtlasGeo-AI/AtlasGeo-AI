# ==============================================================================
# SCRIPT_ID: executor_sql_guard
# DESCRIPTION: Guarda de SQL para el SQL que escribe el LLM contra SpatiaLite/
#   GeoPackage (sqlite) y PostGIS (postgres). Tokeniza la sentencia ignorando
#   literales ('..'), identificadores (".."), comentarios (-- y /* */) y
#   cadenas con $tag$ de PostgreSQL, y valida SOBRE LOS TOKENS (no con regex
#   sobre el texto crudo): una sola sentencia, solo SELECT/WITH (o PRAGMA de
#   introspeccion en sqlite) para lectura, y una lista de operaciones/funciones
#   de efecto o de acceso a archivos/red/sistema bloqueadas. Devuelve la
#   sentencia NORMALIZADA (sin comentarios ni ';' final) que es la UNICA que
#   debe llegar al motor. Es defensa en profundidad: la barrera dura sigue
#   siendo la conexion de solo lectura / transaccion readonly del llamador.
# INPUTS: {"sql": "str", "dialect": "sqlite|postgres", "confirm_destructive": "bool"}
# OUTPUTS: {"normalized_sql": "str", "raises": "SQLGuardError (SQLConfirmationRequired)"}
# DEPENDENCIES: [re, unicodedata (stdlib)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MAX_SQL_CHARS = 200_000
# pg_sleep permitido solo con literal numerico <= este valor (segundos).
MAX_SLEEP_SECONDS = 5.0


class SQLGuardError(ValueError):
    """La sentencia fue rechazada; ``reason`` explica que cambiar."""

    def __init__(self, reason: str, sql: str = "") -> None:
        self.reason = reason
        self.pattern = reason          # compat con el antiguo SQLInjectionError
        snippet = " ".join((sql or "").split())[:200]
        super().__init__(f"Consulta SQL rechazada por sql_guard: {reason}" + (f" | SQL: {snippet!r}" if snippet else ""))


# Compat: nombre antiguo.
SQLInjectionError = SQLGuardError


class SQLConfirmationRequired(SQLGuardError):
    """Operacion destructiva legitima que exige ``confirm_destructive=True`` (y confirmacion del usuario)."""

    def __init__(self, operation: str, sql: str = "") -> None:
        self.operation = operation
        super().__init__(
            f"operacion destructiva ({operation}). Pide confirmacion explicita al usuario y repite la llamada "
            "con confirm_destructive=true.",
            sql,
        )


# ------------------------------------------------------------------ tokenizador

@dataclass(frozen=True)
class _Tok:
    kind: str    # word | ident | str | punct
    value: str   # word: MAYUSCULAS NFKC; ident: contenido NFKC en minusculas; str: contenido; punct: el caracter
    start: int   # offset en el texto "limpio" (sin comentarios)
    end: int


def _dialect(dialect: str) -> str:
    d = (dialect or "").strip().lower()
    if d in ("sqlite", "spatialite", "gpkg", "geopackage", "sqlite3"):
        return "sqlite"
    if d in ("postgres", "postgresql", "postgis", "pg"):
        return "postgres"
    raise SQLGuardError(f"dialecto no soportado: {dialect!r} (usa 'sqlite' o 'postgres').")


_DOLLAR_TAG = re.compile(r"\$([^\W\d]\w*)?\$")
_ALLOWED_WS = "\t\n\r\f\v "


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _tokenize(sql: str, dialect: str) -> tuple[list[_Tok], str]:
    pg = dialect == "postgres"
    n = len(sql)
    toks: list[_Tok] = []
    clean: list[str] = []
    pos = 0  # longitud acumulada de "clean"
    i = 0

    def emit(text: str) -> None:
        nonlocal pos
        clean.append(text)
        pos += len(text)

    while i < n:
        c = sql[i]
        if c == "\x00":
            raise SQLGuardError("la consulta contiene un caracter NUL.", sql)
        if c in _ALLOWED_WS:
            emit(c)
            i += 1
            continue
        if unicodedata.category(c) in ("Cc", "Cf") or (c.isspace() and c not in _ALLOWED_WS):
            raise SQLGuardError(
                f"caracter invisible/de control U+{ord(c):04X} fuera de un literal: eliminalo.", sql
            )
        # --- comentario de linea
        if c == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            emit(" ")
            continue
        # --- comentario de bloque (anidado en PostgreSQL)
        if c == "/" and sql.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if pg and sql.startswith("/*", j):
                    depth += 1
                    j += 2
                elif sql.startswith("*/", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth and pg:
                raise SQLGuardError("comentario /* ... */ sin cerrar.", sql)
            i = j  # sqlite: sin cerrar = hasta el final (igual que el motor)
            emit(" ")
            continue
        # --- literal de cadena
        if c == "'":
            escapes = False
            if pg and toks and toks[-1].kind == "word" and toks[-1].value == "E" and toks[-1].end == pos:
                escapes = True
            j, buf = i + 1, []
            while True:
                if j >= n:
                    raise SQLGuardError("literal de texto ('...') sin cerrar.", sql)
                ch = sql[j]
                if escapes and ch == "\\" and j + 1 < n:
                    buf.append(sql[j + 1])
                    j += 2
                elif ch == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        buf.append("'")
                        j += 2
                    else:
                        j += 1
                        break
                else:
                    buf.append(ch)
                    j += 1
            text = sql[i:j]
            toks.append(_Tok("str", "".join(buf), pos, pos + len(text)))
            emit(text)
            i = j
            continue
        # --- identificador entre comillas ("..", `..` y [..] en sqlite)
        if c == '"' or (not pg and c == "`") or (not pg and c == "["):
            close = "]" if c == "[" else c
            j, buf = i + 1, []
            while True:
                if j >= n:
                    raise SQLGuardError("identificador entre comillas sin cerrar.", sql)
                ch = sql[j]
                if ch == close:
                    if close != "]" and j + 1 < n and sql[j + 1] == close:
                        buf.append(close)
                        j += 2
                        continue
                    j += 1
                    break
                buf.append(ch)
                j += 1
            text = sql[i:j]
            toks.append(_Tok("ident", _norm("".join(buf)).casefold(), pos, pos + len(text)))
            emit(text)
            i = j
            continue
        # --- $tag$ ... $tag$ (solo PostgreSQL) o parametro $1
        if pg and c == "$":
            m = _DOLLAR_TAG.match(sql, i)
            if m:
                tag = m.group(0)
                j = sql.find(tag, m.end())
                if j < 0:
                    raise SQLGuardError(f"literal {tag}...{tag} sin cerrar.", sql)
                j += len(tag)
                text = sql[i:j]
                toks.append(_Tok("str", sql[m.end():j - len(tag)], pos, pos + len(text)))
                emit(text)
                i = j
                continue
            j = i + 1
            while j < n and sql[j].isdigit():
                j += 1
            text = sql[i:j]
            toks.append(_Tok("word", text, pos, pos + len(text)))
            emit(text)
            i = j
            continue
        # --- palabra / numero
        if c.isalnum() or c == "_" or c == "$" or ord(c) > 127:
            j = i + 1
            while j < n and (sql[j].isalnum() or sql[j] in "_$" or ord(sql[j]) > 127):
                if unicodedata.category(sql[j]) in ("Cc", "Cf"):
                    break
                j += 1
            text = sql[i:j]
            toks.append(_Tok("word", _norm(text).upper(), pos, pos + len(text)))
            emit(text)
            i = j
            continue
        # --- puntuacion
        toks.append(_Tok("punct", c, pos, pos + 1))
        emit(c)
        i += 1
    return toks, "".join(clean)


def _reject_unicode_escapes(toks: list[_Tok], sql: str) -> None:
    """Rechaza U&"..." / U&'...' de PostgreSQL: sus escapes (\\XXXX, UESCAPE) esconden nombres de funciones y
    catalogos que las listas de bloqueo no verian (p. ej. U&"pg\\005Fread\\005Ffile")."""
    for a, b, c in zip(toks, toks[1:], toks[2:]):
        if (a.kind == "word" and a.value == "U" and b.kind == "punct" and b.value == "&"
                and a.end == b.start and b.end == c.start and c.kind in ("ident", "str")):
            raise SQLGuardError(
                "la sintaxis U&\"...\" / U&'...' (escapes Unicode) no esta permitida: escribe el nombre tal cual.", sql
            )
    if any(t.kind == "word" and t.value == "UESCAPE" for t in toks):
        raise SQLGuardError("UESCAPE no esta permitido.", sql)


def _split_single(sql: str, dialect: str) -> tuple[list[_Tok], str]:
    """Tokeniza y exige UNA sentencia; devuelve tokens (sin ';' final) y el SQL normalizado."""
    if not isinstance(sql, str) or not sql.strip():
        raise SQLGuardError("consulta vacia.")
    if len(sql) > MAX_SQL_CHARS:
        raise SQLGuardError(f"consulta demasiado larga (> {MAX_SQL_CHARS} caracteres).")
    toks, clean = _tokenize(sql, dialect)
    if dialect == "postgres":
        _reject_unicode_escapes(toks, sql)
    while toks and toks[-1].kind == "punct" and toks[-1].value == ";":
        toks.pop()
    if not toks:
        raise SQLGuardError("consulta vacia (solo comentarios o ';').", sql)
    if any(t.kind == "punct" and t.value == ";" for t in toks):
        raise SQLGuardError(
            "se detecto mas de una sentencia (';' fuera de un literal). Envia UNA sola sentencia por llamada.", sql
        )
    depth = 0
    for t in toks:
        if t.kind == "punct" and t.value == "(":
            depth += 1
        elif t.kind == "punct" and t.value == ")":
            depth -= 1
            if depth < 0:
                raise SQLGuardError("parentesis desbalanceados: sobra un ')'.", sql)
    if depth:
        raise SQLGuardError("parentesis desbalanceados: falta cerrar '('.", sql)
    return toks, clean[: toks[-1].end].strip()


# ------------------------------------------------------------ listas de bloqueo

_SQLITE_FUNCS = {"load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "zipfile", "sqlar_compress"}
_SQLITE_FUNC_PREFIXES = (
    "fts3_tokenizer",
    # SpatiaLite que leen/escriben archivos del disco (BlobFromFile/BlobToFile, DumpShapefile/DumpKML/...,
    # XB_LoadXML/XB_StoreXML): bloqueadas en lectura Y escritura (la libreria las restringe por defecto,
    # pero no se depende de eso).
    "blobfromfile", "blobtofile", "dump", "xb_load", "xb_store",
    # ExportSHP/ImportSHP/ImportGeoJSON...: leen o escriben archivos (SPATIALITE_SECURITY=relaxed las habilita).
    "export", "import",
)
# SpatiaLite/GeoPackage con efectos (DDL, escritura de archivos, ejecucion de SQL guardado).
_SPATIALITE_EFFECT_PREFIXES = (
    "create", "drop", "addgeometry", "addfdo", "addraster", "addvirtual", "addvector", "recover", "disable", "enable", "init", "import", "export", "rebuild",
    "updatelayer", "updategeometry", "updategeometrysrid", "cloneinto", "clonetable", "sqlproc_", "topogeo_",
    "topo_", "gpkgadd", "gpkgcreate", "gpkgdrop", "gpkginsert", "gpkgcopy", "gpkgremove", "gpkgupdate",
    "gpkgenable", "gpkgdisable", "dxf", "convertlayer", "sanitizegeometrycolumn", "removetemporary",
    "autofdo", "autogpkg", "insertepsgsrid", "deleteepsg",
)

# PostgreSQL: acceso a archivos / red / sistema / sesion -> bloqueado en lectura Y escritura.
_PG_SYSTEM_EXACT = {
    "set_config", "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile",
    "pg_sleep_for", "pg_sleep_until", "pg_promote", "pg_import_system_collations", "pg_stat_file",
    "pg_logdir_ls", "pg_file_write", "pg_file_rename", "pg_file_unlink", "pg_notify",
    "st_fromgdalraster", "postgis_enable_outdb_rasters", "postgis_disable_outdb_rasters",
    "postgis_gdal_enabled_drivers", "pg_log_backend_memory_contexts", "pg_wal_replay_pause",
    "pg_wal_replay_resume", "pg_backup_start", "pg_backup_stop", "pg_start_backup", "pg_stop_backup",
    # ejecutan SQL recibido como texto (que la revision no inspecciona)
    "ts_stat", "ts_rewrite",
}
_PG_SYSTEM_PREFIXES = (
    "pg_read_", "pg_ls_", "lo_", "dblink", "pg_advisory_", "pg_replication_", "pg_logical_", "pg_create_",
    "pg_drop_", "pg_switch_", "pg_copy_", "query_to_xml", "table_to_xml", "schema_to_xml", "database_to_xml",
    "cursor_to_xml", "pg_file_", "lowrite", "loread", "pg_extension_config", "pg_stat_reset", "pg_wal_",
)
# Relaciones del catalogo con credenciales (hashes de roles, mapeos de usuario de FDW).
_PG_SECRET_RELATIONS = {"pg_authid", "pg_shadow", "pg_user_mapping", "pg_user_mappings", "pg_largeobject"}
# PostGIS/PostgreSQL con efecto sobre datos: solo se bloquean en LECTURA.
_PG_EFFECT_EXACT = {
    "addgeometrycolumn", "dropgeometrycolumn", "dropgeometrytable", "updategeometrysrid",
    "populate_geometry_columns", "nextval", "setval", "postgis_extensions_upgrade", "txid_current",
}

# Palabras que no pueden aparecer (sin comillas) en una sentencia de LECTURA.
_READ_FORBIDDEN_WORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "CREATE", "ALTER", "TRUNCATE", "GRANT", "REVOKE", "COPY",
    "ATTACH", "DETACH", "VACUUM", "REINDEX", "CALL", "EXECUTE", "REFRESH", "COMMENT",
}

# PRAGMA de introspeccion permitidos (solo lectura).
_PRAGMA_WITH_ARG = {
    "table_info", "table_xinfo", "table_list", "index_list", "index_info", "index_xinfo", "foreign_key_list",
}
_PRAGMA_NO_ARG = {"database_list", "compile_options", "function_list", "collation_list"}


def _is_call(toks: list[_Tok], i: int) -> bool:
    return i + 1 < len(toks) and toks[i + 1].kind == "punct" and toks[i + 1].value == "("


_SQL_TEXT_FUNC_PREFIXES = ("pgr_",)            # pgRouting: reciben el SQL de las aristas/puntos como texto
_SQL_TEXT_START = re.compile(r"^\s*\(?\s*(SELECT|WITH|VALUES)\b", re.IGNORECASE)


def _call_args(toks: list[_Tok], i: int) -> list[_Tok]:
    """Tokens entre los parentesis de la llamada que empieza en `i` (nombre seguido de '(')."""
    depth, out = 0, []
    for t in toks[i + 1:]:
        if t.kind == "punct" and t.value == "(":
            depth += 1
            if depth == 1:
                continue
        elif t.kind == "punct" and t.value == ")":
            depth -= 1
            if depth == 0:
                break
        out.append(t)
    return out


def _check_sql_text_args(toks: list[_Tok], i: int, name: str, sql: str) -> None:
    """El SQL que pgRouting recibe como texto tambien pasa la revision de lectura (si no, `pg_read_file` o `dblink`
    entraban escondidos en un literal)."""
    for arg in _call_args(toks, i):
        if arg.kind == "str" and _SQL_TEXT_START.match(arg.value):
            try:
                validate_read(arg.value, "postgres")
            except SQLGuardError as exc:
                raise SQLGuardError(f"el SQL que recibe {name}() no pasa la revision: {exc.reason}", sql) from None


def _check_functions(toks: list[_Tok], dialect: str, *, read: bool, sql: str) -> None:
    slept = 0.0
    for t in toks:
        # Catalogos con hashes de contrasenas / secretos: no son datos geograficos (PostgreSQL).
        if dialect != "sqlite" and t.kind in ("word", "ident") and t.value.casefold() in _PG_SECRET_RELATIONS:
            raise SQLGuardError(f"el catalogo '{t.value.casefold()}' contiene credenciales y no esta permitido.", sql)
    for i, t in enumerate(toks):
        if t.kind not in ("word", "ident", "str") or not _is_call(toks, i):
            continue
        name = _norm(t.value).casefold() if t.kind != "word" else t.value.casefold()
        bad = None
        if dialect == "sqlite":
            if name in _SQLITE_FUNCS or name.startswith(_SQLITE_FUNC_PREFIXES):
                bad = f"funcion '{name}' (carga de extensiones / acceso a archivos)"
            elif read and name.startswith(_SPATIALITE_EFFECT_PREFIXES):
                bad = f"funcion SpatiaLite con efectos '{name}' (modifica la BD o escribe archivos)"
        else:
            if name == "pg_sleep":
                arg = toks[i + 2 : i + 4]
                ok = False
                if len(arg) == 2 and arg[0].kind == "word" and arg[1].value == ")":
                    try:
                        slept += float(arg[0].value)
                        ok = slept <= MAX_SLEEP_SECONDS
                    except ValueError:
                        ok = False
                if not ok:
                    bad = f"pg_sleep solo admite literales numericos que sumen <= {MAX_SLEEP_SECONDS:g} s por consulta"
            elif name in _PG_SYSTEM_EXACT or name.startswith(_PG_SYSTEM_PREFIXES):
                bad = f"funcion '{name}' (acceso a archivos/red/sistema o cambio de sesion)"
            elif read and name in _PG_EFFECT_EXACT:
                bad = f"funcion '{name}' (tiene efectos; usa execute_write_query)"
            elif name.startswith(_SQL_TEXT_FUNC_PREFIXES):
                _check_sql_text_args(toks, i, name, sql)
        if bad:
            raise SQLGuardError(f"{bad} no esta permitido.", sql)


def _word(toks: list[_Tok], i: int) -> str:
    return toks[i].value if 0 <= i < len(toks) and toks[i].kind == "word" else ""


def _check_pragma(toks: list[_Tok], sql: str) -> None:
    # PRAGMA [schema.]name [ '(' arg ')' ]   -- sin asignacion
    j = 1
    if j + 1 < len(toks) and toks[j + 1].kind == "punct" and toks[j + 1].value == ".":
        j += 2
    if j >= len(toks) or toks[j].kind != "word":
        raise SQLGuardError("PRAGMA mal formado.", sql)
    name = toks[j].value.lower()
    rest = toks[j + 1 :]
    if name not in _PRAGMA_WITH_ARG and name not in _PRAGMA_NO_ARG:
        raise SQLGuardError(
            f"PRAGMA '{name}' no permitido en lectura. Permitidos: "
            f"{', '.join(sorted(_PRAGMA_WITH_ARG | _PRAGMA_NO_ARG))}.",
            sql,
        )
    if any(t.kind == "punct" and t.value == "=" for t in rest):
        raise SQLGuardError("PRAGMA con asignacion ('=') no permitido en lectura.", sql)
    if not rest:
        return
    if name in _PRAGMA_NO_ARG:
        raise SQLGuardError(f"PRAGMA {name} no admite argumentos.", sql)
    # '(' arg ')'  con arg = nombre | schema.nombre
    inner = rest[1:-1] if len(rest) >= 3 and rest[0].value == "(" and rest[-1].value == ")" else None
    if inner is None or not inner:
        raise SQLGuardError("PRAGMA: sintaxis no permitida (usa PRAGMA nombre(tabla)).", sql)
    ok = (len(inner) == 1 and inner[0].kind in ("word", "ident", "str")) or (
        len(inner) == 3 and inner[1].value == "." and inner[0].kind in ("word", "ident")
        and inner[2].kind in ("word", "ident")
    )
    if not ok:
        raise SQLGuardError("PRAGMA: el argumento debe ser un nombre de tabla/indice.", sql)


# --------------------------------------------------------------------- API

def validate_read(sql: str, dialect: str = "postgres") -> str:
    """Valida una consulta de SOLO LECTURA y devuelve la sentencia normalizada.

    Permite SELECT / WITH (sin DML dentro) / VALUES y, en sqlite, PRAGMA de introspeccion.
    Lanza ``SQLGuardError`` con el motivo accionable si no cumple.
    """
    d = _dialect(dialect)
    toks, normalized = _split_single(sql, d)
    first = _word(toks, 0)
    if first == "PRAGMA":
        if d != "sqlite":
            raise SQLGuardError("PRAGMA solo existe en SQLite/SpatiaLite.", sql)
        _check_pragma(toks, sql)
        return normalized
    if first not in ("SELECT", "WITH", "VALUES"):
        raise SQLGuardError(
            f"solo se admiten consultas de lectura (SELECT / WITH); la sentencia empieza por "
            f"{(toks[0].value if toks else '')!r}. Para modificar datos usa la herramienta de escritura.",
            sql,
        )
    for i, t in enumerate(toks):
        if t.kind != "word":
            continue
        w = t.value
        if w == "REPLACE" and _is_call(toks, i):
            continue  # replace(texto, a, b) es una funcion
        if w in _READ_FORBIDDEN_WORDS or w == "REPLACE":
            raise SQLGuardError(
                f"la palabra {w} no esta permitida dentro de una consulta de lectura "
                "(si es un nombre de columna/tabla, ponlo entre comillas dobles).",
                sql,
            )
        if d == "postgres" and w == "INTO":
            raise SQLGuardError("SELECT ... INTO crea tablas; usa CREATE TABLE ... AS en escritura.", sql)
        if w == "FOR" and _word(toks, i + 1) in ("UPDATE", "SHARE", "NO", "KEY"):
            raise SQLGuardError("FOR UPDATE/SHARE (bloqueos de fila) no esta permitido en lectura.", sql)
    _check_functions(toks, d, read=True, sql=sql)
    return normalized


_UNTRUSTED_LANGUAGES = {"C", "INTERNAL", "PLPYTHONU", "PLPYTHON3U", "PLPERLU", "PLTCLU", "PLSH", "PLJAVAU"}
# Objetivos de SET/RESET que cambian el rol o sacan la sesion del modo de solo lectura.
_BLOCKED_SET_TARGETS = {
    "ROLE", "SESSION", "LOCAL", "AUTHORIZATION", "SESSION_AUTHORIZATION",
    "DEFAULT_TRANSACTION_READ_ONLY", "TRANSACTION_READ_ONLY",
}


# Operaciones que se RECHAZAN siempre (no hay flag que las habilite).
def _hard_reject(toks: list[_Tok], dialect: str, sql: str) -> None:
    n = len(toks)
    words = [t.value if t.kind == "word" else None for t in toks]

    def at(i: int) -> str:
        return words[i] or "" if 0 <= i < n else ""

    def name_at(i: int) -> str:
        """Palabra o nombre entre comillas ('c', "role"), en MAYUSCULAS: las comillas no deben esquivar un bloqueo."""
        if not 0 <= i < n or toks[i].kind not in ("word", "ident", "str"):
            return ""
        return toks[i].value if toks[i].kind == "word" else _norm(toks[i].value).upper()

    first = at(0)
    if first == "COPY":
        raise SQLGuardError(
            "COPY (incluye COPY ... PROGRAM / FROM|TO archivo) esta bloqueado: lee/escribe archivos o ejecuta "
            "comandos en el servidor. Carga datos con INSERT o con las herramientas de ingesta.",
            sql,
        )
    if first == "DO":
        raise SQLGuardError("los bloques anonimos DO (incluye DO $$ ... $$) estan bloqueados.", sql)
    if first in ("GRANT", "REVOKE"):
        raise SQLGuardError(f"{first} esta bloqueado: los permisos los administra una persona, no el agente.", sql)
    if first in ("LOAD",):
        raise SQLGuardError("LOAD esta bloqueado (carga de librerias).", sql)
    if first in ("ATTACH", "DETACH"):
        raise SQLGuardError(f"{first} esta bloqueado (use el parametro 'attach' de la herramienta de consulta).", sql)
    if first == "PRAGMA":
        raise SQLGuardError("PRAGMA no esta permitido en escritura.", sql)
    if first == "VACUUM" and any(w == "INTO" for w in words):
        raise SQLGuardError("VACUUM INTO escribe un archivo arbitrario: bloqueado.", sql)
    if first in ("SET", "RESET") and name_at(1) in _BLOCKED_SET_TARGETS:
        raise SQLGuardError(f"{first} {name_at(1)} esta bloqueado (cambia el rol o el modo de solo lectura).", sql)
    for i in range(n):
        w = at(i)
        nxt = at(i + 1)
        if w == "ALTER" and nxt in ("SYSTEM", "ROLE", "USER", "GROUP", "EXTENSION", "DEFAULT", "LANGUAGE", "DATABASE"):
            raise SQLGuardError(f"ALTER {nxt} esta bloqueado.", sql)
        if w == "CREATE":
            k = i + 1
            while at(k) in ("OR", "REPLACE", "TEMP", "TEMPORARY", "UNLOGGED", "GLOBAL", "LOCAL", "TRUSTED", "PROCEDURAL"):
                k += 1
            kind = at(k)
            if kind in ("EXTENSION", "ROLE", "USER", "GROUP", "LANGUAGE", "SERVER", "TABLESPACE", "SUBSCRIPTION"):
                raise SQLGuardError(f"CREATE {kind} esta bloqueado.", sql)
            if kind == "FOREIGN" or kind == "EVENT" or (kind == "USER" and at(k + 1) == "MAPPING"):
                raise SQLGuardError(f"CREATE {kind} {at(k + 1)} esta bloqueado.".replace("  ", " "), sql)
            if kind == "VIRTUAL" and any(x in ("FTS3_TOKENIZER",) for x in words if x):
                raise SQLGuardError("fts3_tokenizer esta bloqueado.", sql)
        if w == "DROP" and nxt in ("DATABASE", "SCHEMA", "ROLE", "USER", "GROUP", "EXTENSION", "OWNED", "TABLESPACE",
                                   "LANGUAGE", "SERVER", "SUBSCRIPTION"):
            raise SQLGuardError(
                f"DROP {nxt} esta bloqueado (destruye objetos fuera de una tabla). Hazlo manualmente con un administrador.",
                sql,
            )
        if w == "LANGUAGE" and name_at(i + 1) in _UNTRUSTED_LANGUAGES:
            raise SQLGuardError(f"funciones en lenguaje no confiable ({name_at(i + 1)}) estan bloqueadas.", sql)
    # TRUNCATE ... CASCADE (cualquier posicion posterior)
    # (indice del ultimo CASCADE calculado una vez: antes era O(n^2) con miles de "(TRUNCATE")
    last_cascade = max((j for j in range(n) if at(j) == "CASCADE"), default=-1)
    for i in range(n):
        if at(i) == "TRUNCATE" and (i == 0 or toks[i - 1].value in ("(", ";")) and last_cascade > i:
            raise SQLGuardError("TRUNCATE ... CASCADE esta bloqueado (borra tablas dependientes).", sql)
    if any(t.kind in ("word", "ident") and t.value.casefold() in ("sqlite_master", "sqlite_schema",
                                                                   "sqlite_temp_master", "sqlite_temp_schema")
           for t in toks) and first != "SELECT":
        raise SQLGuardError("no se puede escribir en las tablas internas de SQLite (sqlite_master).", sql)


def _trivial_where(rest: list[_Tok]) -> bool:
    """WHERE que no filtra nada: 1=1, (1=1), 'a'='a', TRUE, (1)..."""
    cond: list[_Tok] = []
    for t in rest:
        if t.kind == "word" and t.value == "RETURNING":
            break
        if not (t.kind == "punct" and t.value in "()"):
            cond.append(t)
    literal = ("word", "str")
    if len(cond) == 3 and cond[1].value == "=" and cond[0].kind in literal and cond[2].kind in literal:
        a, b = cond[0], cond[2]
        return a.kind == b.kind and a.value == b.value and (a.kind == "str" or a.value[:1].isdigit()
                                                           or a.value in ("TRUE", "FALSE"))
    return len(cond) == 1 and (cond[0].value == "TRUE" or (cond[0].kind == "word" and cond[0].value.isdigit()
                                                         and cond[0].value != "0"))


def _dml_without_where(toks: list[_Tok]) -> str | None:
    """Devuelve 'DELETE'/'UPDATE' si hay un DELETE/UPDATE (DML, no ON DELETE/FOR UPDATE) sin WHERE."""
    n = len(toks)
    depth_at: list[int] = []
    depth = 0
    for t in toks:
        if t.kind == "punct" and t.value == "(":
            depth += 1
        depth_at.append(depth)
        if t.kind == "punct" and t.value == ")":
            depth -= 1
    for i, t in enumerate(toks):
        if t.kind != "word" or t.value not in ("DELETE", "UPDATE"):
            continue
        prev = toks[i - 1] if i else None
        is_dml = prev is None or (prev.kind == "punct" and prev.value in ("(", ";")) or (
            prev.kind == "word" and prev.value in ("AS", "MATERIALIZED")
        )
        # UPDATE OR REPLACE / DELETE FROM en sqlite siguen siendo DML (prev ya cubierto)
        if not is_dml:
            continue
        d0 = depth_at[i]
        has_where = False
        for j in range(i + 1, n):
            if depth_at[j] < d0:
                break
            if depth_at[j] != d0 or toks[j].kind != "word":
                continue
            if toks[j].value == "WHERE":
                has_where = not _trivial_where(toks[j + 1 :])
                break
            if toks[j].value == "RETURNING":
                break
        if not has_where:
            return t.value
    return None


def validate_write(sql: str, dialect: str = "postgres", *, confirm_destructive: bool = False) -> str:
    """Valida una sentencia de ESCRITURA/DDL y devuelve la sentencia normalizada.

    Rechaza siempre: COPY, DO, CREATE/ALTER/DROP EXTENSION, ALTER SYSTEM, ALTER/CREATE ROLE|USER,
    GRANT/REVOKE, DROP DATABASE/SCHEMA, TRUNCATE ... CASCADE, funciones de archivos/red/sistema.
    Exige ``confirm_destructive=True`` para CUALQUIER operacion que borra o sobrescribe datos: DROP (de lo que sea),
    TRUNCATE, DELETE (con o sin WHERE), REPLACE, ALTER ... DROP y UPDATE sin WHERE (``SQLConfirmationRequired`` si falta):
    el LLM debe preguntar al usuario antes.
    """
    d = _dialect(dialect)
    toks, normalized = _split_single(sql, d)
    first = _word(toks, 0)
    if not first:
        raise SQLGuardError("la sentencia debe empezar por una palabra clave SQL.", sql)
    _hard_reject(toks, d, sql)
    _check_functions(toks, d, read=False, sql=sql)
    has_dml = any(
        t.kind == "word" and t.value in ("INSERT", "UPDATE", "DELETE", "MERGE") for t in toks
    )
    if first in ("SELECT", "VALUES", "TABLE") and d == "postgres":
        raise SQLGuardError("las sentencias SELECT son de lectura: usa execute_read_query.", sql)
    if first == "WITH" and not has_dml and d == "postgres":
        raise SQLGuardError("WITH sin INSERT/UPDATE/DELETE es de lectura: usa execute_read_query.", sql)
    if not confirm_destructive:
        ops = destructive_operations(toks)
        if ops:
            raise SQLConfirmationRequired(ops[0], sql)
    return normalized


# Objetos con codigo que se ejecuta dentro de la base (su cuerpo puede leer archivos o escalar): siempre se confirman.
_SERVER_CODE_OBJECTS = ("FUNCTION", "PROCEDURE", "TRIGGER", "RULE")

# Palabras tras las que un DELETE sigue siendo DML: CTE (AS/MATERIALIZED), MERGE ... THEN y EXPLAIN ANALYZE/VERBOSE
# (EXPLAIN ANALYZE ejecuta la sentencia de verdad).
_DELETE_LEADS = ("AS", "MATERIALIZED", "THEN", "ANALYZE", "ANALYSE", "VERBOSE")


def destructive_operations(toks: list[_Tok]) -> list[str]:
    """Operaciones de la sentencia que borran o sobrescriben datos (vacia si no hay ninguna)."""
    ops: list[str] = []
    first = _word(toks, 0)
    for i, t in enumerate(toks):
        if t.kind != "word":
            continue
        nxt = _word(toks, i + 1)
        stmt_start = i == 0 or (toks[i - 1].kind == "punct" and toks[i - 1].value in ("(", ";"))
        if t.value == "DROP" and (stmt_start or first == "ALTER"):
            ops.append(f"ALTER ... DROP {nxt}".strip() if first == "ALTER" and not stmt_start else f"DROP {nxt}".strip())
        elif t.value == "TRUNCATE" and stmt_start:
            ops.append("TRUNCATE")
        prev = _word(toks, i - 1) if i else ""
        after_explain = first == "EXPLAIN" and i and toks[i - 1].kind == "punct" and toks[i - 1].value == ")"
        if t.value == "REPLACE" and (stmt_start or prev == "OR"):
            ops.append("REPLACE (sobrescribe filas)")
        elif t.value == "DELETE" and (stmt_start or prev in _DELETE_LEADS or after_explain):
            ops.append("DELETE (borra filas)")
        elif t.value in ("DISABLE", "NO") and nxt in ("ROW", "FORCE") and first == "ALTER":
            ops.append("desactivar ROW LEVEL SECURITY (expone todas las filas)")
        elif t.value == "CREATE" and stmt_start:
            k = i + 1
            while _word(toks, k) in ("OR", "REPLACE", "CONSTRAINT", "TEMP", "TEMPORARY"):
                k += 1
            if _word(toks, k) in _SERVER_CODE_OBJECTS:
                ops.append(f"CREATE {_word(toks, k)} (codigo que corre en el servidor con los permisos de la base)")
    if _dml_without_where(toks) == "UPDATE":
        ops.append("UPDATE sin WHERE (afecta a todas las filas)")
    return list(dict.fromkeys(ops))


def split_statements(sql: str, dialect: str = "postgres") -> list[str]:
    """Separa un texto con varias sentencias por los ';' reales (no los de literales ni comentarios)."""
    if not isinstance(sql, str) or not sql.strip():
        return []
    if len(sql) > MAX_SQL_CHARS:
        raise SQLGuardError(f"consulta demasiado larga (> {MAX_SQL_CHARS} caracteres).")
    toks, clean = _tokenize(sql, _dialect(dialect))
    groups: list[list[_Tok]] = [[]]
    for t in toks:
        if t.kind == "punct" and t.value == ";":
            groups.append([])
        else:
            groups[-1].append(t)
    return [clean[g[0].start : g[-1].end].strip() for g in groups if g]


def validate_query(sql: str, dialect: str = "postgres") -> None:
    """Compat con la API antigua: valida como LECTURA o como ESCRITURA segun la sentencia.

    Lanza ``SQLGuardError`` (alias ``SQLInjectionError``). Preferir ``validate_read`` / ``validate_write``.
    """
    if not sql or not sql.strip():
        return
    d = _dialect(dialect)
    toks, _ = _split_single(sql, d)
    if _word(toks, 0) in ("SELECT", "WITH", "VALUES", "PRAGMA"):
        validate_read(sql, d)
    else:
        validate_write(sql, d, confirm_destructive=True)
