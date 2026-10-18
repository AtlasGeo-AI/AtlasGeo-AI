# ==============================================================================
# SCRIPT_ID: views_cli_ux
# DESCRIPTION: UX de la vista CLI de AtlasGeo AI: colores ANSI (multiplataforma),
#   banner, cajas, spinners dinámicos y pasos fluidos para una salida moderna.
# INPUTS: {"text": "str", "color": "str"}
# OUTPUTS: {"str": "texto ansi o plano"}
# DEPENDENCIES: [os, sys, ctypes, time, threading, itertools]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import ctypes
import itertools
import os
import sys
import threading
import time

_ANSI = False


def enable_ansi() -> None:
    """Activa VT100 en Windows y fuerza salida UTF-8 (multiplataforma)."""
    global _ANSI
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                pass
    if sys.platform == "win32":
        try:
            os.system("")  # activa procesamiento ANSI en la consola actual
            handle = ctypes.windll.kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004)
                _ANSI = True
        except Exception:  # noqa: BLE001
            _ANSI = False
    else:
        _ANSI = os.environ.get("TERM") != "dumb"


def _wrap(code: str, text: str) -> str:
    if not _ANSI:
        return text
    return f"\033[{code}m{text}\033[0m"


def _clear_line() -> None:
    """Borra la línea actual del cursor."""
    if _ANSI:
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()


def c(text: str) -> str:
    return _wrap("36", text)


def g(text: str) -> str:
    return _wrap("32", text)


def y(text: str) -> str:
    return _wrap("33", text)


def r(text: str) -> str:
    return _wrap("31", text)


def bold(text: str) -> str:
    return _wrap("1", text)


def dim(text: str) -> str:
    return _wrap("2", text)


def ok(text: str) -> str:
    return g(f"  \u2713  {text}")


def err(text: str) -> str:
    return r(f"  \u2717  {text}")


def warn(text: str) -> str:
    return y(f"  \u26a0  {text}")


def info(text: str) -> str:
    return c(f"  \u203a  {text}")


# ---------------------------------------------------------------------------
# Spinners y pasos dinámicos
# ---------------------------------------------------------------------------

_SPINNER_FRAMES_BRAILLE = ["\u280b", "\u2819", "\u2839", "\u2838", "\u283c",
                            "\u2834", "\u2826", "\u2827", "\u2807", "\u280f"]
_SPINNER_FALLBACK = ["|", "/", "-", "\\"]


def _get_spinner() -> list[str]:
    """Devuelve frames de spinner según soporte del terminal."""
    try:
        "\u280b".encode(sys.stdout.encoding or "utf-8")
        return _SPINNER_FRAMES_BRAILLE
    except (UnicodeEncodeError, TypeError):
        return _SPINNER_FALLBACK


class Spinner:
    """Spinner de terminal no bloqueante. Uso: with Spinner('Mensaje'): ..."""

    def __init__(self, message: str, delay: float = 0.08) -> None:
        self.message = message
        self.delay = delay
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._frames = _get_spinner()

    def _spin(self) -> None:
        for frame in itertools.cycle(self._frames):
            if self._stop_event.is_set():
                break
            if _ANSI:
                sys.stdout.write(f"\r  {c(frame)}  {self.message}  ")
            else:
                sys.stdout.write(f"\r  {frame}  {self.message}  ")
            sys.stdout.flush()
            time.sleep(self.delay)

    def start(self) -> "Spinner":
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()
        return self

    def stop(self, success: bool = True, msg: str = "") -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join()
        _clear_line()
        label_text = msg or self.message
        if success:
            print(ok(label_text))
        else:
            print(err(label_text))

    def __enter__(self) -> "Spinner":
        return self.start()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop(success=exc_type is None)


def step(message: str, detail: str = "", pause: float = 0.20) -> None:
    """
    Imprime un paso con micro-spinner breve y pausa para que la salida
    no sea instantánea. No bloquea el hilo principal más que 'pause' segundos.
    """
    frames = _get_spinner()
    steps_count = max(1, int(pause / 0.07))
    if _ANSI:
        for i, frame in enumerate(itertools.cycle(frames)):
            sys.stdout.write(f"\r  {c(frame)}  {message}  ")
            sys.stdout.flush()
            time.sleep(0.07)
            if i >= steps_count:
                break
        _clear_line()
    else:
        time.sleep(pause)
    if detail:
        print(ok(message))
        print(dim(f"       {detail}"))
    else:
        print(ok(message))


def step_run(message: str, fn, pause: float = 0.12):
    """
    Ejecuta fn() mostrando un spinner mientras corre.
    Devuelve el resultado de fn(). Imprime ok/err según éxito/excepción.
    """
    result_holder: list = []
    exc_holder: list = []
    frames = _get_spinner()
    stop_event = threading.Event()

    def _spin() -> None:
        for frame in itertools.cycle(frames):
            if stop_event.is_set():
                break
            if _ANSI:
                sys.stdout.write(f"\r  {c(frame)}  {message}   ")
            else:
                sys.stdout.write(f"\r  ...  {message}   ")
            sys.stdout.flush()
            time.sleep(0.08)

    t = threading.Thread(target=_spin, daemon=True)
    t.start()
    try:
        result_holder.append(fn())
    except Exception as e:  # noqa: BLE001
        exc_holder.append(e)
    finally:
        stop_event.set()
        t.join()
        _clear_line()

    if exc_holder:
        print(err(message))
        raise exc_holder[0]

    print(ok(message))
    time.sleep(pause)
    return result_holder[0] if result_holder else None


def phase(title: str, icon: str = "\u25c8") -> None:
    """Imprime una cabecera de fase visual moderna sin numeración rígida."""
    width = 54
    line = c("\u2500" * width)
    print()
    print(line)
    print(f"  {c(bold(icon))}  {bold(title)}")
    print(line)


def sub(text: str) -> None:
    """Línea secundaria de detalle bajo un paso."""
    print(dim(f"       {text}"))


def blank() -> None:
    print()


def summary_box(title: str, rows: list[tuple[str, str, str]]) -> None:
    """
    Imprime una caja de resumen final.
    rows: list de (label, value, status) donde status in ok|warn|err|dim|info
    """
    color_map: dict = {"ok": g, "warn": y, "err": r, "dim": dim, "info": c}
    icon_map: dict = {"ok": "\u2713", "warn": "\u26a0", "err": "\u2717",
                      "dim": "\u00b7", "info": "\u203a"}
    width = 56
    print()
    print(c("\u2554" + "\u2550" * (width - 2) + "\u2557"))
    pad_left = (width - 2 - len(title)) // 2
    pad_right = width - 2 - pad_left - len(title)
    print(c("\u2551") + " " * pad_left + bold(title) + " " * pad_right + c("\u2551"))
    print(c("\u2560" + "\u2550" * (width - 2) + "\u2563"))
    for label_text, value, status in rows:
        col = color_map.get(status, dim)
        icon = icon_map.get(status, "\u00b7")
        inner = f"  {col(icon)}  {label_text:<20} {col(value)}"
        # Aproximar padding (ANSI no suma a len)
        visible_len = 2 + 3 + 20 + 1 + len(value)
        padding = max(1, width - 2 - visible_len)
        print(c("\u2551") + inner + " " * padding + c("\u2551"))
    print(c("\u255a" + "\u2550" * (width - 2) + "\u255d"))
    print()


BANNER = r"""
               ▄▄        ▄▄       
               ▀███▄    ▄███▀            ATLASGEO AI - MCP Core Orchestrator
                 ▀███▄▄▄███▀       
              ▄▄██████████████▄▄         Version:  v0.1.0
            ▄████████████████████▄       Creator:  LeoDev2p
           █████  ▀████████▀  █████ 
          ███████▄▄  ▀▀▀▀  ▄▄███████     Capabilities:
         ▄██████████████████████████▄      • Hot-Reloading MCP Discovery
         ███████████▀  ▀█████████████      • Automatic Security Manifests
         ██████████      ████████████      • Isolated GitHub Repository Venv
          ▀██████▀        ▀████████▀ 
"""


def banner() -> str:
    line = c(BANNER)
    return f"{line}\n{c(bold('ATLASGEO AI'))} {dim('v0.1.0')}\n{c('\u2500' * 54)}\n"


def rule(title: str = "", width: int = 54) -> str:
    if title:
        side = max(0, width - len(title) - 4)
        return c("\u2500" * (side // 2)) + c(bold(f" {title} ")) + c("\u2500" * (side - side // 2))
    return c("\u2500" * width)


def box(title: str, lines: list[str]) -> str:
    out = [rule(title)]
    out.extend(lines)
    out.append(c("\u2500" * 54))
    return "\n".join(out)


def label(text: str, status: str) -> str:
    color = {"ok": g, "err": r, "warn": y, "info": c}.get(status, dim)
    return f"{dim(text)} {color('\u2022')}"


# ---------------------------------------------------------------------------
# Entrada del usuario (asistente): todo es opcional y tolera stdin cerrado
# ---------------------------------------------------------------------------

def ask(prompt: str, default: str = "") -> str:
    """Pregunta de texto; Enter (o stdin cerrado) devuelve `default`."""
    hint = f" [{default}]" if default else ""
    try:
        ans = input(c(f"  {prompt}{hint}: ")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    return ans or default


def ask_secret(prompt: str) -> str:
    """Secreto: no se muestra ni se repite. Enter vacio = omitir."""
    import getpass

    try:
        return getpass.getpass(c(f"  {prompt} (no se muestra): ")).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def confirm(prompt: str, default: bool = False) -> bool:
    hint = "[S/n]" if default else "[s/N]"
    try:
        ans = input(c(f"  {prompt} {hint} ")).strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return default
    if not ans:
        return default
    return ans in ("s", "si", "sí", "y", "yes")


def checklist(title: str, items: list[tuple[str, str, str, bool]]) -> list[str]:
    """Lista marcable. items: (clave, nombre, descripcion, marcado). Devuelve las claves marcadas.

    Enter acepta; escribe numeros para alternar (ej. `2 4`), `todo` o `nada`."""
    marks = {k: on for k, _n, _d, on in items}
    while True:
        print()
        print(f"  {bold(title)}")
        for i, (k, name, desc, _on) in enumerate(items, 1):
            box_ = g("[x]") if marks[k] else dim("[ ]")
            print(f"   {box_} {c(str(i)):>3}  {bold(name):<26} {dim(desc)}")
        try:
            ans = input(c("  Enter = continuar · números para cambiar · todo · nada: ")).strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return [k for k, on in marks.items() if on]
        if not ans:
            return [k for k, on in marks.items() if on]
        if ans in ("todo", "all", "todos"):
            marks = {k: True for k in marks}
        elif ans in ("nada", "none", "ninguno"):
            marks = {k: False for k in marks}
        else:
            for tok in ans.replace(",", " ").split():
                if tok.isdigit() and 1 <= int(tok) <= len(items):
                    key = items[int(tok) - 1][0]
                    marks[key] = not marks[key]


def table(rows: list[tuple[str, str, str]], title: str = "") -> None:
    """Tabla de dos columnas con estado: (etiqueta, valor, ok|warn|err|dim)."""
    cmap = {"ok": g, "warn": y, "err": r, "dim": dim, "info": c}
    icon = {"ok": "✓", "warn": "⚠", "err": "✗", "dim": "·", "info": "›"}
    if title:
        print(f"  {bold(title)}")
    for label_, value, status in rows:
        col = cmap.get(status, dim)
        print(f"   {col(icon.get(status, '·'))}  {label_:<24} {col(value)}")


__all__ = [
    "ask", "ask_secret", "confirm", "checklist", "table",
    "enable_ansi", "c", "g", "y", "r", "bold", "dim",
    "ok", "err", "warn", "info",
    "Spinner", "step", "step_run", "phase", "sub", "blank",
    "banner", "rule", "box", "summary_box", "label",
]