# ==============================================================================
# SCRIPT_ID: executor_ast_inspector
# DESCRIPTION: Inspector estático (AST) que analiza código Python ANTES de su
#   ejecución en el Sandbox (Fase 5.2) y detecta llamadas a funciones/módulos
#   potencialmente peligrosos (os.system, subprocess, sockets, eval/exec,
#   ctypes, importación dinámica). No ejecuta el código, solo lo parsea.
# INPUTS: {"code": "str (código Python a inspeccionar)"}
# OUTPUTS: {"violations": "list[SecurityViolation] (vacía = sin hallazgos)"}
# DEPENDENCIES: [ast (stdlib)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
from dataclasses import dataclass

# Llamadas consideradas peligrosas. Formato "modulo.atributo" para llamadas
# tipo `os.system(...)`, o solo "nombre" para builtins/funciones globales
# tipo `eval(...)`. Configurable: se puede pasar un set propio a inspect().
DEFAULT_BLOCKED_CALLS: frozenset[str] = frozenset(
    {
        "os.system",
        "os.popen",
        "subprocess.Popen",
        "subprocess.run",
        "subprocess.call",
        "socket.socket",
        "eval",
        "exec",
        "ctypes.cdll",
        "ctypes.windll",
        "__import__",
        "importlib.import_module",
    }
)


@dataclass
class SecurityViolation:
    """Un hallazgo del AST Inspector."""

    call: str
    line: int
    col: int
    message: str

    def to_dict(self) -> dict[str, object]:
        return {
            "call": self.call,
            "line": self.line,
            "col": self.col,
            "message": self.message,
        }


class _CallVisitor(ast.NodeVisitor):
    """Recorre el AST y registra llamadas cuyo nombre resuelto está bloqueado."""

    def __init__(self, blocked: frozenset[str]) -> None:
        self.blocked = blocked
        self.violations: list[SecurityViolation] = []

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802 (nombre exigido por ast.NodeVisitor)
        dotted = self._resolve_dotted_name(node.func)
        if dotted and dotted in self.blocked:
            self.violations.append(
                SecurityViolation(
                    call=dotted,
                    line=getattr(node, "lineno", 0),
                    col=getattr(node, "col_offset", 0),
                    message=f"Llamada bloqueada detectada: '{dotted}'",
                )
            )
        self.generic_visit(node)

    @staticmethod
    def _resolve_dotted_name(func: ast.expr) -> str | None:
        """Reconstruye 'modulo.atributo' (ast.Attribute) o 'nombre' (ast.Name)."""
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            parts: list[str] = [func.attr]
            value: ast.expr = func.value
            while isinstance(value, ast.Attribute):
                parts.append(value.attr)
                value = value.value
            if isinstance(value, ast.Name):
                parts.append(value.id)
                return ".".join(reversed(parts))
            # Base no resoluble estáticamente (ej. resultado de otra llamada):
            # no se puede formar un dotted-name confiable, se ignora.
            return None
        return None


def inspect(code: str, blocked_calls: frozenset[str] | set[str] | None = None) -> list[SecurityViolation]:
    """Analiza ``code`` en busca de llamadas peligrosas. Lista vacía = seguro.

    No ejecuta el código: usa ``ast.parse`` únicamente. Si el código tiene un
    error de sintaxis, se reporta como un hallazgo (comportamiento fail-safe:
    un script que ni siquiera parsea no debe considerarse "seguro" solo por
    no poder analizarse).
    """
    blocked = frozenset(blocked_calls) if blocked_calls is not None else DEFAULT_BLOCKED_CALLS
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [
            SecurityViolation(
                call="<syntax-error>",
                line=exc.lineno or 0,
                col=exc.offset or 0,
                message=f"No se pudo analizar el código (SyntaxError): {exc.msg}",
            )
        ]

    visitor = _CallVisitor(blocked)
    visitor.visit(tree)
    return visitor.violations


def inspect_as_strings(code: str, blocked_calls: frozenset[str] | set[str] | None = None) -> list[str]:
    """Variante de conveniencia: retorna mensajes de texto en vez de dataclasses."""
    return [v.message for v in inspect(code, blocked_calls)]
