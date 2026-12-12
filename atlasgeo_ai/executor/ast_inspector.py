# ==============================================================================
# SCRIPT_ID: executor_ast_inspector
# DESCRIPTION: Inspector estático (AST) que analiza código Python ANTES de su
#   ejecución en el Sandbox (Fase 5.2) y detecta llamadas a funciones/módulos
#   potencialmente peligrosos (os.system, subprocess, sockets, eval/exec,
#   ctypes, importación dinámica). No ejecuta el código, solo lo parsea.
#   Resuelve alias de import (``import os as o``, ``from os import system``,
#   ``x = os.system``, ``getattr(os, "system")``) contra una tabla alias->nombre
#   real. ES UNA BARRERA DE MEJOR ESFUERZO (higiene contra errores o un LLM
#   descuidado), NO un aislamiento de seguridad: el código ofuscado
#   (concatenación de strings, decodificación, etc.) puede eludirla.
# INPUTS: {"code": "str (código Python a inspeccionar)"}
# OUTPUTS: {"violations": "list[SecurityViolation] (vacía = sin hallazgos)"}
# DEPENDENCIES: [ast (stdlib)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

# --- Fuente única de listas de llamadas peligrosas (usada también por tools.vetting).
# Formato "modulo.atributo" o nombre simple de builtin. Un sufijo ``*`` es prefijo
# ("os.exec*" = os.execv, os.execl...) y "modulo.*" bloquea el módulo entero (su
# ``import`` también se reporta).

# Alto riesgo: ejecución de código arbitrario / escape del intérprete.
HIGH_CALLS: frozenset[str] = frozenset(
    {
        "eval", "exec", "compile", "__import__",
        "os.system", "os.popen", "os.exec*", "os.spawn*", "os.posix_spawn*",
        "os.startfile", "os.fork", "os.forkpty",
        "importlib.import_module", "importlib.__import__",
        "importlib.util.spec_from_file_location", "importlib.util.spec_from_loader",
        "ctypes.*", "_ctypes.*", "pty.*", "builtins.*",
        # Otras puertas a ejecutar codigo o procesos sin pasar por los nombres de arriba.
        "_winapi.*", "runpy.*", "webbrowser.*", "pydoc.pipepager", "code.interact", "code.InteractiveInterpreter",
        "code.InteractiveConsole", "asyncio.subprocess.*", "concurrent.futures.ProcessPoolExecutor",
        "sys.modules",
    }
)

# Lanzamiento de procesos hijos (riesgo medio en revisión de terceros, bloqueado en el sandbox).
PROCESS_CALLS: frozenset[str] = frozenset(
    {
        "subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
        "subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput",
        "asyncio.create_subprocess_exec", "asyncio.create_subprocess_shell",
        "multiprocessing.Process",
    }
)

# Red a bajo nivel: se permite solo si el script la declara (``# NETWORK: yes``) o
# se pasa ``allow_network=True``.
NETWORK_CALLS: frozenset[str] = frozenset(
    {
        "socket.socket", "socket.create_connection", "socket.create_server",
        "socket.socketpair", "socket.fromfd",
    }
)

# Borrado/movimiento de archivos: en la política por defecto solo se bloquea
# cuando la ruta LITERAL es absoluta, con ``..`` o ``~`` (fuera del workdir).
# Rutas calculadas no se pueden evaluar estáticamente (limitación documentada).
PATH_GUARDED_CALLS: frozenset[str] = frozenset(
    {
        "shutil.rmtree", "shutil.move", "os.remove", "os.unlink", "os.rmdir",
        "os.removedirs", "os.rename", "os.replace",
    }
)

# Riesgo medio para la revisión de terceros (vetting).
MEDIUM_CALLS: frozenset[str] = (
    PROCESS_CALLS
    | NETWORK_CALLS
    | PATH_GUARDED_CALLS
    | frozenset(
        {
            "urllib.request.urlopen", "requests.get", "requests.post", "requests.put",
            "requests.delete", "httpx.get", "httpx.post", "pickle.load", "pickle.loads",
            "marshal.load", "marshal.loads",
        }
    )
)

# Solo se AVISA (no se bloquea): los usan scripts legitimos, pero ejecutan codigo al deserializar (pickle, marshal) o
# lanzan procesos (multiprocessing). El aviso acompaña al resultado de validate_script.
WARN_CALLS: frozenset[str] = frozenset(
    {"multiprocessing.*", "pickle.load", "pickle.loads", "marshal.load", "marshal.loads"}
)

# Política por defecto del sandbox (código del LLM). La red depende del script.
DEFAULT_BLOCKED_CALLS: frozenset[str] = HIGH_CALLS | PROCESS_CALLS | NETWORK_CALLS

# Nombres/atributos que delatan un escape vía getattr o gadgets de introspección.
_DANGEROUS_GETATTR_NAMES: frozenset[str] = frozenset(
    {
        "system", "popen", "eval", "exec", "compile", "__import__", "startfile",
        "Popen", "check_output", "getoutput", "getstatusoutput", "import_module",
        "execv", "execve", "execl", "execlp", "execvp", "spawnl", "spawnv", "fork",
    }
)
_DANGEROUS_ATTRS: frozenset[str] = frozenset(
    {"__subclasses__", "__globals__", "__builtins__", "__loader__"}
)
_NETWORK_DECL_RE = re.compile(r"^\s*(?:#|//)\s*NETWORK\s*:\s*(yes|true|required|si|sí)\b", re.I | re.M)


def declares_network(code: str) -> bool:
    """True si la cabecera del script declara ``# NETWORK: yes`` (primeras 60 líneas)."""
    return bool(_NETWORK_DECL_RE.search("\n".join(code.splitlines()[:60])))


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


def _is_absolute_or_escaping(path: str) -> bool:
    p = path.replace("\\", "/")
    return (
        p.startswith(("/", "~"))
        or bool(re.match(r"^[A-Za-z]:", p))
        or ".." in p.split("/")
    )


class _CallVisitor(ast.NodeVisitor):
    """Recorre el AST resolviendo alias y registra nombres/llamadas bloqueados."""

    def __init__(self, blocked: frozenset[str], guard_paths: bool = False) -> None:
        self.blocked = blocked
        self.guard_paths = guard_paths
        self.violations: list[SecurityViolation] = []
        self.aliases: dict[str, str] = {}
        self.modules: set[str] = set()     # nombres locales que son modulos importados (os, sys...)
        self._exact = {b for b in blocked if not b.endswith("*")}
        self._prefixes = tuple(b[:-1] for b in blocked if b.endswith("*"))
        # módulos bloqueados enteros: patrones "modulo.*"
        self._whole_modules = {b[:-2] for b in blocked if b.endswith(".*")}

    # ------------------------------------------------------------ helpers

    def _flag(self, call: str, node: ast.AST, message: str) -> None:
        self.violations.append(
            SecurityViolation(
                call=call,
                line=getattr(node, "lineno", 0),
                col=getattr(node, "col_offset", 0),
                message=message,
            )
        )

    def _is_blocked(self, name: str) -> bool:
        parts = name.split(".")
        for i in range(1, len(parts) + 1):
            cand = ".".join(parts[:i])
            if cand in self._exact or (self._prefixes and cand.startswith(self._prefixes)):
                return True
        return False

    def _module_blocked(self, module: str) -> bool:
        parts = module.split(".")
        return any(".".join(parts[:i]) in self._whole_modules for i in range(1, len(parts) + 1))

    def _module_has_blocked(self, module: str) -> bool:
        """True si algún patrón bloqueado cuelga de ``module`` (para ``from m import *``)."""
        pref = module + "."
        return any(b.startswith(pref) for b in self.blocked)

    def _resolve(self, node: ast.expr) -> str | None:
        """Nombre punteado con el primer segmento sustituido por su alias real."""
        parts: list[str] = []
        cur: ast.expr = node
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(self.aliases.get(cur.id, cur.id))
            return ".".join(reversed(parts))
        return None

    # ------------------------------------------------------------- imports

    def visit_Import(self, node: ast.Import) -> None:  # noqa: N802 (nombre exigido por NodeVisitor)
        for a in node.names:
            if a.asname:
                self.aliases[a.asname] = a.name
                self.modules.add(a.asname)
            else:
                top = a.name.split(".")[0]
                self.aliases[top] = top
                self.modules.add(top)
            if self._module_blocked(a.name) or self._is_blocked(a.name):
                self._flag(a.name, node, f"Importación de módulo bloqueado: '{a.name}'")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:  # noqa: N802
        mod = node.module or ""
        if node.level or not mod:
            return
        if self._module_blocked(mod):
            self._flag(mod, node, f"Importación de módulo bloqueado: '{mod}'")
        for a in node.names:
            if a.name == "*":
                if self._module_has_blocked(mod):
                    self._flag(f"{mod}.*", node, f"'from {mod} import *' expone nombres bloqueados")
                continue
            full = f"{mod}.{a.name}"
            self.aliases[a.asname or a.name] = full
            if self._is_blocked(full):
                self._flag(full, node, f"Importación de nombre bloqueado: '{full}'")

    # ------------------------------------------------------ nombres y llamadas

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: N802
        self.generic_visit(node)
        if isinstance(node.value, (ast.Name, ast.Attribute)):
            resolved = self._resolve(node.value)
            if resolved:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        self.aliases[t.id] = resolved

    def visit_Subscript(self, node: ast.Subscript) -> None:  # noqa: N802
        key = node.slice
        if isinstance(key, ast.Constant) and key.value in _DANGEROUS_ATTRS:    # globals()['__builtins__']
            self._flag(str(key.value), node, f"Acceso a atributo peligroso: '{key.value}'")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:  # noqa: N802
        if isinstance(node.ctx, ast.Load) and node.id in _DANGEROUS_ATTRS:   # lambda m=__builtins__: ...
            self._flag(node.id, node, f"Acceso a atributo peligroso: '{node.id}'")
        if isinstance(node.ctx, ast.Load):
            resolved = self.aliases.get(node.id, node.id)
            if self._is_blocked(resolved):
                self._flag(resolved, node, f"Llamada bloqueada detectada: '{resolved}'")

    def _is_module(self, node: ast.expr) -> bool:
        return isinstance(node, ast.Name) and node.id in self.modules

    def visit_Attribute(self, node: ast.Attribute) -> None:  # noqa: N802
        if node.attr in _DANGEROUS_ATTRS:
            self._flag(node.attr, node, f"Acceso a atributo peligroso: '{node.attr}'")
        if node.attr == "__dict__" and self._is_module(node.value):    # os.__dict__['system']: escape por diccionario
            self._flag(f"{node.value.id}.__dict__", node, "Acceso al diccionario de un modulo: no permitido")
        resolved = self._resolve(node)
        if resolved and self._is_blocked(resolved):
            self._flag(resolved, node, f"Llamada bloqueada detectada: '{resolved}'")
            return  # no descender: evita reportar también el prefijo
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:  # noqa: N802
        func_name = self._resolve(node.func)
        if func_name in ("getattr", "builtins.getattr") and len(node.args) >= 2:
            self._check_getattr(node)
        if func_name == "vars" and node.args and self._is_module(node.args[0]):   # vars(os)['system']
            self._flag(f"vars({node.args[0].id})", node, "vars() sobre un modulo: no permitido")
        if self.guard_paths and func_name in PATH_GUARDED_CALLS:
            for arg in node.args[:2]:
                if (
                    isinstance(arg, ast.Constant)
                    and isinstance(arg.value, str)
                    and _is_absolute_or_escaping(arg.value)
                ):
                    self._flag(
                        func_name, node,
                        f"'{func_name}' sobre una ruta fuera del directorio de trabajo: '{arg.value}'",
                    )
                    break
        self.generic_visit(node)

    def _check_getattr(self, node: ast.Call) -> None:
        target, attr = node.args[0], node.args[1]
        if not (isinstance(attr, ast.Constant) and isinstance(attr.value, str)):
            if self._is_module(target):     # getattr(os, 'sys' + 'tem'): el nombre calculado esconde la llamada
                self._flag(f"getattr({target.id}, ...)", node,
                           "getattr con un nombre calculado sobre un modulo: no permitido")
            return
        name = attr.value
        base = self._resolve(target)
        hit = False
        if base:
            hit = self._is_blocked(f"{base}.{name}") or (
                base in ("builtins", "__builtins__") and self._is_blocked(name)
            )
        if not hit and name in _DANGEROUS_GETATTR_NAMES:
            hit = True
        if hit:
            shown = f"getattr({base or '?'}, '{name}')"
            self._flag(shown, node, f"Acceso dinámico bloqueado: {shown}")


def _resolve_policy(
    code: str, blocked_calls: frozenset[str] | set[str] | None, allow_network: bool
) -> tuple[frozenset[str], bool]:
    """(lista bloqueada, guardar_rutas). Con lista propia no se aplica la guarda de rutas."""
    if blocked_calls is not None:
        return frozenset(blocked_calls), False
    blocked = DEFAULT_BLOCKED_CALLS
    if allow_network or declares_network(code):
        blocked = blocked - NETWORK_CALLS
    return blocked, True


def inspect_tree(
    tree: ast.AST,
    blocked_calls: frozenset[str] | set[str],
    guard_paths: bool = False,
) -> list[SecurityViolation]:
    """Variante para un AST ya parseado (permite parsear cada archivo una sola vez)."""
    visitor = _CallVisitor(frozenset(blocked_calls), guard_paths)
    visitor.visit(tree)
    return visitor.violations


def inspect(
    code: str,
    blocked_calls: frozenset[str] | set[str] | None = None,
    allow_network: bool = False,
) -> list[SecurityViolation]:
    """Analiza ``code`` en busca de llamadas peligrosas. Lista vacía = sin hallazgos.

    No ejecuta el código: usa ``ast.parse`` únicamente. Si el código tiene un
    error de sintaxis, se reporta como un hallazgo (fail-safe: un script que ni
    parsea no debe considerarse "seguro" solo por no poder analizarse). Con
    ``blocked_calls=None`` se aplica la política por defecto del sandbox
    (``DEFAULT_BLOCKED_CALLS``; la red solo se bloquea si el script no la
    declara con ``# NETWORK: yes`` ni ``allow_network``).
    """
    if not isinstance(code, str):
        return [SecurityViolation("<invalid-input>", 0, 0, "El código a inspeccionar debe ser texto (str).")]
    blocked, guard = _resolve_policy(code, blocked_calls, allow_network)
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
    except (RecursionError, MemoryError, ValueError, UnicodeError) as exc:
        # Expresiones anidadas/encadenadas enormes o surrogates sueltos: fail-safe (no se considera seguro).
        return [
            SecurityViolation(
                call="<unparseable>", line=0, col=0,
                message=f"No se pudo analizar el código ({type(exc).__name__}): demasiado anidado o con caracteres invalidos",
            )
        ]
    try:
        return inspect_tree(tree, blocked, guard)
    except RecursionError:
        return [
            SecurityViolation(
                call="<too-deep>", line=0, col=0,
                message="El código esta demasiado anidado para inspeccionarse con seguridad.",
            )
        ]


def warnings_for(code: str) -> list[str]:
    """Avisos (no bloqueos) del codigo: llamadas de `WARN_CALLS`. Lista vacia si no hay o si no se puede analizar."""
    if not isinstance(code, str):
        return []
    try:
        found = inspect_tree(ast.parse(code), WARN_CALLS)
    except (SyntaxError, RecursionError, MemoryError, ValueError, UnicodeError):
        return []
    return sorted({f"linea {v.line}: '{v.call}' (deserializa o lanza procesos: revisa que el origen sea de confianza)"
                   for v in found})
