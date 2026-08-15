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

from atlas_ai.paths import ensure_user_environment
from atlas_ai.tools.config_store import REPO_ROOT


def ask_yes(prompt: str, default: bool = False) -> bool:
    """Confirmacion por consola '[s/N]'. En modo no interactivo devuelve default."""
    if not sys.stdin.isatty():
        return default
    suffix = "[s/N]" if not default else "[S/n]"
    try:
        answer = input(f"{prompt} {suffix} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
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


def _install_graphify_tool(uv: str | None) -> tuple[bool, str]:
    """Instala el binario de graphify via uv tool install (o pipx como fallback)."""
    if uv:
        return _run([uv, "tool", "install", "graphify"])
    pipx = shutil.which("pipx")
    if pipx:
        return _run([pipx, "install", "graphify"])
    return False, "sin uv ni pipx para instalar graphify"


def _install_graphify_skill(yes: bool = False) -> dict[str, Any]:
    """Instala el skill de graphify en los clientes LLM por defecto (claude, antigravity, opencode)."""
    from atlas_ai.tools import graphify_mgr

    if not shutil.which("graphify"):
        return {"estado": "sin_binario"}
    if yes:
        return graphify_mgr.install(graphify_mgr.DEFAULT_PLATFORMS)
    ok = ask_yes(
        f"¿Instalar el skill de graphify en los clientes LLM "
        f"({', '.join(graphify_mgr.DEFAULT_PLATFORMS)})? [s/N]",
        default=False,
    )
    if not ok:
        return {"estado": "omitido"}
    return graphify_mgr.install(graphify_mgr.DEFAULT_PLATFORMS)


def ensure_graphify(ask: bool = True, yes: bool = False) -> dict[str, Any]:
    """Verifica/inicializa las dependencias de graphify: binario + skill en
    clientes LLM por defecto. No ejecuta `graphify update .`."""
    result: dict[str, Any] = {"graphify": "no_instalado", "steps": []}
    if shutil.which("graphify"):
        result["graphify"] = "ok"
        result["steps"].append({"graphify": "ya_instalado", "bin": shutil.which("graphify")})
    else:
        uv = shutil.which("uv")
        ok = yes or (not ask) or ask_yes("¿Instalar graphify (uv tool install)? [s/N]", default=False)
        if ok:
            ok_bool, out = _install_graphify_tool(uv)
            result["graphify"] = "instalado" if ok_bool else "fallo"
            result["steps"].append({"graphify": result["graphify"], "salida": out[:400]})
        else:
            result["graphify"] = "omitido"
            result["steps"].append({"graphify": "omitido"})
    if result["graphify"] in ("ok", "instalado"):
        skill = _install_graphify_skill(yes=yes)
        if skill.get("estado") == "omitido":
            result["steps"].append({"graphify_skill": "omitido"})
        elif skill.get("estado") == "sin_binario":
            result["steps"].append({"graphify_skill": "sin_binario"})
        else:
            code_all = all(r.get("code") == 0 for r in skill.get("results", []))
            result["steps"].append({"graphify_skill": "instalado" if code_all else "parcial_fallo"})
    return result


def install_deps(
    ask: bool = True,
    yes: bool = False,
    include_graphify: bool = True,
    setup_obsidian: bool = True,
) -> dict[str, Any]:
    """Inicializa AtlasAI por primera vez: crea el perfil ~/.atlasai/ con sus
    subcarpetas y archivos, instala uv, dependencias del repo, graphify
    (binario + skill en clientes LLM) y configura Obsidian."""
    report: dict[str, Any] = {"steps": [], "perfil": None, "graphify": "no_instalado"}

    # 0. Perfil de usuario (~/.atlasai/) + subcarpetas + archivos (idempotente).
    env = ensure_user_environment()
    report["perfil"] = env
    report["steps"].append(
        {
            "perfil": (
                f"{env['profile_dir']}  "
                f"(creados {len(env['created_dirs'])} dirs, {len(env['created_files'])} files)"
            )
        }
    )

    st = status()

    # 1. uv
    if st["uv"]:
        report["steps"].append({"uv": "ya_instalado", "bin": st["uv"]})
    else:
        ok = yes or (not ask) or ask_yes("¿Deseas instalar uv? [s/N]", default=False)
        if ok:
            ok_bool, out = _install_uv()
            report["steps"].append({"uv": "instalado" if ok_bool else "fallo", "salida": out[:400]})
        else:
            report["steps"].append({"uv": "omitido"})

    # 2. Dependencias del repo (uv sync o pip install -e .)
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

    # 3. graphify (binario + skill en clientes LLM)
    if include_graphify:
        gres = ensure_graphify(ask=ask, yes=yes)
        report["graphify"] = gres["graphify"]
        report["steps"].extend(gres["steps"])
    else:
        report["steps"].append({"graphify": "omitido_por_flag"})

    # 4. Obsidian
    if setup_obsidian:
        report["obsidian"] = _setup_obsidian(ask=ask, yes=yes)
    else:
        report["obsidian"] = {"estado": "omitido"}

    return report


def install_component(
    component: str,
    yes: bool = False,
    no_obsidian: bool = False,
) -> dict[str, Any]:
    """Instala un componente suelto sin repetir el asistente completo de init.

    Sirve para completar lo que se omitió al inicializar: `uv`, `deps`,
    `graphify`, `obsidian` o `all` (todo, equivalente al install clásico).
    """
    component = (component or "all").strip().lower()
    if component == "all":
        return install_deps(ask=True, yes=yes, setup_obsidian=not no_obsidian)

    report: dict[str, Any] = {"steps": []}

    if component == "uv":
        st = status()
        if st["uv"]:
            report["steps"].append({"uv": "ya_instalado", "bin": st["uv"]})
        else:
            ok = yes or ask_yes("¿Deseas instalar uv? [s/N]", default=False)
            if ok:
                ok_bool, out = _install_uv()
                report["steps"].append(
                    {"uv": "instalado" if ok_bool else "fallo", "salida": out[:400]}
                )
            else:
                report["steps"].append({"uv": "omitido"})
        return report

    if component == "deps":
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
        return report

    if component == "graphify":
        gres = ensure_graphify(ask=True, yes=yes)
        report["graphify"] = gres["graphify"]
        report["steps"].extend(gres["steps"])
        return report

    if component == "obsidian":
        report["obsidian"] = _setup_obsidian(ask=True, yes=yes)
        return report

    report["steps"].append(
        {"componente": f"desconocido: {component} (usa uv | deps | graphify | obsidian | all)"}
    )
    return report


def _setup_obsidian(ask: bool = True, yes: bool = False) -> dict[str, Any]:
    """Pide URL y token del plugin Obsidian y los guarda en atlas_config.json."""
    from atlas_ai.tools.config_store import AtlasConfig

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