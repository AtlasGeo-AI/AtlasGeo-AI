# ==============================================================================
# SCRIPT_ID: executor_sql_guard
# DESCRIPTION: Guarda heurística ADICIONAL de defensa en profundidad contra
#   inyección SQL para las consultas dirigidas a PostGIS y SpatiaLite (Fase
#   5.3). Detecta patrones de texto típicos de inyección (statements
#   apilados destructivos, comentarios usados para truncar la consulta,
#   funciones peligrosas específicas de motor). NO reemplaza el uso de
#   consultas parametrizadas (placeholders / bind params): esta guarda es
#   solo una última línea de defensa basada en regex, no un parser SQL
#   completo, por lo que puede tener falsos positivos (aceptable, fail-safe)
#   y en teoría falsos negativos frente a ofuscación sofisticada.
# INPUTS: {"sql": "str (consulta SQL a validar antes de ejecutar)"}
# OUTPUTS: {"raises": "SQLInjectionError si detecta un patron peligroso"}
# DEPENDENCIES: [re (stdlib)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re

# Patrones peligrosos. re.IGNORECASE aplicado al compilar.
# - Statement apilado destructivo tras un ';' (DROP/DELETE/TRUNCATE/ALTER/CREATE).
# - Comentarios de línea "-- " y de bloque "/* ... */" usados para truncar/ocultar
#   el resto de la consulta original (clásico de inyección).
# - Funciones/cláusulas peligrosas específicas de motor (SQL Server, MySQL).
_BLOCKED_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r";\s*(DROP|DELETE|TRUNCATE|ALTER|CREATE)\s", re.IGNORECASE),
    re.compile(r"--\s", re.IGNORECASE),
    re.compile(r"/\*.*\*/", re.IGNORECASE | re.DOTALL),
    re.compile(r"xp_cmdshell", re.IGNORECASE),
    re.compile(r"LOAD_FILE\s*\(", re.IGNORECASE),
    re.compile(r"INTO\s+OUTFILE", re.IGNORECASE),
)


class SQLInjectionError(ValueError):
    """Se lanza cuando ``validate_query`` detecta un patrón SQL peligroso."""

    def __init__(self, pattern: str, sql: str) -> None:
        self.pattern = pattern
        snippet = sql.strip().replace("\n", " ")[:200]
        super().__init__(
            f"Consulta SQL rechazada por sql_guard (patrón sospechoso '{pattern}'): {snippet!r}"
        )


def validate_query(sql: str) -> None:
    """Lanza ``SQLInjectionError`` si ``sql`` contiene un patrón peligroso conocido.

    Guarda heurística ADICIONAL (defensa en profundidad) — NO reemplaza el uso
    de consultas parametrizadas (placeholders `?`/`$1`/bind params), que sigue
    siendo obligatorio para cualquier valor proveniente del usuario o del LLM.
    Es deliberadamente conservadora (fail-safe): un caso límite razonable,
    como un `SELECT` legítimo que contenga literalmente `--` dentro de un
    string, puede rechazarse como falso positivo; no se intenta un parser SQL
    completo para evitar ese caso porque el costo de un falso negativo es
    mucho mayor que el de un falso positivo aquí.
    """
    if not sql or not sql.strip():
        return
    for pattern in _BLOCKED_PATTERNS:
        if pattern.search(sql):
            raise SQLInjectionError(pattern.pattern, sql)
