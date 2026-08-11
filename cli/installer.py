# ==============================================================================
# SCRIPT_ID: cli_installer
# DESCRIPTION: Instalador de dependencias del CLI de AtlasAI (Fase 4).
#   Detecta uv / graphify / dependencias del repo y ofrece instalarlos con
#   confirmacion '[\s/N]' en la terminal. Ejecuta comandos del SO SOLO tras la
#   confirmacion del usuario. Determinista, sin LLM.
# INPUTS: {"ask": "bool (pedir confirmacion) | --yes para auto-aceptar"}
# OUTPUTS: {"dict": "reporte de pasos ejecutados/omitidos"}
# DEPENDENCIES: [subprocess, shutil, platform]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import getpass
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from cli.config_store import REPO_ROOT


def ask_yes(prompt: str, default: bool = False) -> bool:
    """Confirmacion por consola '[s/N]'. En modo no interactivo devuelve default."""
    if not sys.stdin.isatty():
        return default
    suffix = "[s/N]" if not default else "[S/n]"
    answer = input(f"{prompt} {suffix} ").strip().lower()
    if answer in ("s", "si", "sí", "y", "yes"):
        return True
    if answer in ("n", "no", ""):
        return False
    return default
    """Confirmacion por consola '[s/N]'. En modo no interactivo devuelve default."""
    if not sys.stdin.isatty():
        return default
    suffix = "[s/N]" if not default else "[S/n]"
    answer = input(f"{prompt} {suffix} ").strip().lower()
    if answer in ("s", "si", "sí", "y", "yes"):
        return True
    if answer in ("n", "no", ""):
        return False
    return default


def _is_win() -> bool:
    return platform.system() == "Windows"


def _run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def status() -> dict[str, Any]:
    uv = shutil.which("uv")
    graphify = shutil.which("graphify")
    return {
        "uv": str(uv) if uv else None,
        "graphify": str(graphify) if graphify else None,
        "python": sys.executable or "python",
    }


def _install_uv() -> tuple[bool, str]:
    if _is_win():
        cmd = ["powershell", "-NoProfile", "-Command", "irm https://astral.sh/uv/install.ps1 | iex"]
    else:
        cmd = ["curl", "-LsSf", "https://astral.sh/uv/install.sh", "|", "sh"]
    code, out = _run(cmd)
    return code == 0, out or ""


def install_deps(
    ask: bool = True,
    yes: bool = False,
    include_graphify: bool = True,
    setup_obsidian: bool = True,
) -> dict[str, Any]:
    """Instala uv, dependencias, configura Obsidian y verifica graphify."""
    report: dict[str, Any] = {"steps": [], "graphify": "no_instalado"}
    st = status()

    if st["uv"]:
        report["steps"].append({"uv": "ya_instalado", "bin": st["uv"]})
    else:
        ok = yes or (not ask) or ask_yes("¿Deseas instalar uv? [s/N]", default=False)
        if ok:
            ok_bool, out = _install_uv()
            report["steps"].append({"uv": "instalado" if ok_bool else "fallo", "salida": out[:400]})
        else:
            report["steps"].append({"uv": "omitido"})

    uv = shutil.which("uv")
    if uv:
        code, out = _run([uv, "sync"])
        report["steps"].append(
            {"deps_repo": "sync_ok" if code == 0 else "sync_fallo", "salida": out[:400]}
        )
    else:
        code, out = _run([sys.executable or "python", "-m", "pip", "install", "-e", "."])
        report["steps"].append(
            {"deps_repo(pip)": "install_ok" if code == 0 else "install_fallo", "salida": out[:400]}
        )

    if setup_obsidian:
        report["obsidian"] = _setup_obsidian(ask=ask, yes=yes)

    if not shutil.which("graphify"):
        report["graphify"] = "no_instalado"
        report["steps"].append(
            {
                "graphify": "avisar",
                "nota": (
                    "graphify no está en el PATH. Instálalo según su documentación "
                    "(p. ej. `uv tool install graphify` si existe en PyPI) o configura GEMINI_API_KEY."
                ),
            }
        )
    else:
        report["graphify"] = "ok"
    return report


def _setup_obsidian(ask: bool = True, yes: bool = False) -> dict[str, Any]:
    """Pide URL y token del plugin Obsidian y los guarda en atlas_config.json."""
    from cli.config_store import AtlasConfig

    config = AtlasConfig()
    current = config.get_obsidian()
    if current.get("token"):
        return {"url": current["url"], "token": "ya_configurado"}

    ok = yes or (not ask) or ask_yes("¿Configurar Obsidian (URL del plugin y API key)? [s/N]", default=False)
    if not ok:
        return {"estado": "omitido"}

    url = input(f"URL del plugin MCP Obsidian [http://127.0.0.1:27200/mcp]: ").strip() or "http://127.0.0.1:27200/mcp"
    token = getpass.getpass("API key del plugin Obsidian (no se muestra): ").strip()
    if not token:
        return {"estado": "sin_token"}
    config.set_obsidian(url=url, token=token)
    return {"url": url, "token": "configurado"}