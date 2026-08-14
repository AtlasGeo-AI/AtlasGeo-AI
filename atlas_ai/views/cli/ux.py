# ==============================================================================
# SCRIPT_ID: views_cli_ux
# DESCRIPTION: UX de la vista CLI de AtlasAI: colores ANSI (multiplataforma),
#   banner, cajas y etiquetas de estado para una salida profesional. Sin
#   dependencias.
# INPUTS: {"text": "str", "color": "str"}
# OUTPUTS: {"str": "texto ansi o plano"}
# DEPENDENCIES: [os, sys, ctypes]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import ctypes
import os
import sys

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
    return g(f"[OK] {text}")


def err(text: str) -> str:
    return r(f"[ERROR] {text}")


def warn(text: str) -> str:
    return y(f"[!] {text}")


BANNER = r"""
               ▄▄        ▄▄       
               ▀███▄    ▄███▀            ATLAS AI - MCP Core Orchestrator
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
    version = "Fases 4-5: CLI determinista"
    line = c(BANNER)
    return f"{line}\n{c(bold('ATLAS AI'))} {dim('v0.2.0 - ' + version)}\n{c('─' * 52)}\n"


def rule(title: str = "", width: int = 52) -> str:
    if title:
        side = max(0, width - len(title) - 4)
        return c("═" * (side // 2)) + c(bold(f" {title} ")) + c("═" * (side - side // 2))
    return c("═" * width)


def box(title: str, lines: list[str]) -> str:
    out = [rule(title)]
    out.extend(lines)
    out.append(c("═" * 52))
    return "\n".join(out)


def label(text: str, status: str) -> str:
    color = {"ok": g, "err": r, "warn": y, "info": c}.get(status, dim)
    return f"{dim(text)} {color('•')}"


__all__ = [
    "enable_ansi", "c", "g", "y", "r", "bold", "dim", "ok", "err", "warn",
    "banner", "rule", "box", "label",
]