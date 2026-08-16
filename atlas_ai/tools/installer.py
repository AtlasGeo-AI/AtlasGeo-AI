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

from atlas_ai.paths import ensure_user_environment, user_home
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
        code, out = _run(cmd)
    else:
        # Unix: el pipe requiere shell (sh -c); no se puede pasar '|' como arg suelto.
        proc = subprocess.run(
            ["sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"],
            capture_output=True, text=True,
        )
        code, out = proc.returncode, (proc.stdout + proc.stderr).strip()
    return code == 0, out or ""


def _install_graphify_tool(uv: str | None) -> tuple[bool, str]:
    """Instala el binario de graphify via uv tool install (o pipx como fallback).

    El paquete en PyPI se llama `graphifyy` (doble y); `graphify` devuelve 404.
    """
    if uv:
        code, out = _run([uv, "tool", "install", "graphifyy"])
        return code == 0, out
    pipx = shutil.which("pipx")
    if pipx:
        code, out = _run([pipx, "install", "graphifyy"])
        return code == 0, out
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


def _find_spatialite_lib() -> str | None:
    """Busca mod_spatialite en las rutas típicas del SO (sin descargar nada)."""
    if _is_win():
        candidates = [
            Path("C:/OSGeo4W/bin/mod_spatialite.dll"),
            Path("C:/Program Files/OSGeo4W/bin/mod_spatialite.dll"),
        ]
        lib_exts = (".dll",)
    elif sys.platform == "darwin":
        candidates = [
            Path("/opt/homebrew/lib/mod_spatialite.dylib"),
            Path("/usr/local/lib/mod_spatialite.dylib"),
            Path("/opt/homebrew/opt/libspatialite/lib/mod_spatialite.dylib"),
        ]
        lib_exts = (".dylib", ".so")
    else:  # Linux / *BSD
        candidates = [
            Path("/usr/lib/mod_spatialite.so"),
            Path("/usr/lib/x86_64-linux-gnu/mod_spatialite.so"),
            Path("/usr/lib/aarch64-linux-gnu/mod_spatialite.so"),
            Path("/usr/local/lib/mod_spatialite.so"),
            Path("/usr/lib64/mod_spatialite.so"),
        ]
        lib_exts = (".so",)
    for p in candidates:
        if p.is_file():
            return str(p)
    # Búsqueda amplia por nombre en librerías del sistema (evita hardcodear distro).
    root = Path("/usr/lib") if not _is_win() and sys.platform != "darwin" else None
    if root and root.exists():
        for p in root.glob("**/mod_spatialite.*"):
            if p.is_file() and p.suffix.lower() in lib_exts:
                return str(p)
    return None


def _install_spatialite_ext(yes: bool = False) -> dict[str, Any]:
    """Instala la extensión mod_spatialite (SpatiaLite para SQLite) en el perfil.

    Multiplataforma:
      - Windows : descarga el binario oficial de Gaia-SINS (win-amd64) a
                  ~/.atlasai/binarios/ y lo extrae con py7zr.
      - Linux   : instala el paquete del sistema (libsqlite3-mod-spatialite en
                  Debian/Ubuntu, libspatialite en RedHat, mod-spatialite en
                  Arch, sqlite-spatialite en Alpine) vía sudo.
      - macOS   : instala con Homebrew (libspatialite) vía brew.
    Si el binario ya está en rutas del sistema o en atlas_config.json, no hace
    nada y reporta 'ya_instalado'.
    """
    from atlas_ai.tools.config_store import AtlasConfig

    # 1) Ya registrado en config -> no hacer nada.
    if AtlasConfig().get_mod_spatialite():
        return {"estado": "ya_instalado", "ruta": AtlasConfig().get_mod_spatialite()}

    # 2) Binario ya presente en rutas típicas del SO -> registrar sin descargar.
    found = _find_spatialite_lib()
    if found:
        saved = AtlasConfig().set_mod_spatialite(found)
        return {"estado": "detectado", "ruta": found, "config": saved}

    if _is_win():
        return _download_spatialite_windows()

    # 3) Linux / macOS: instalar con el gestor de paquetes (pide confirmación).
    manager = _package_manager()
    if not manager:
        return {
            "estado": "sin_gestor",
            "detalle": "No se reconoció un gestor de paquetes. Instala "
            "libspatialite manualmente y define MOD_SPATIALITE o ejecuta de nuevo.",
        }
    if not (yes or ask_yes(f"  ¿Instalar {manager['paquete']} con {manager['cmd']}? "
                            "(requiere permisos)", default=False)):
        return {"estado": "omitido", "detalle": f"paquete {manager['paquete']} no instalado"}
    code, out = _run([manager["cmd"], *manager["args"]])
    if code != 0:
        return {
            "estado": "fallo_instalacion",
            "detalle": out[:400],
            "gestor": manager["cmd"],
        }
    found = _find_spatialite_lib()
    if not found:
        return {
            "estado": "no_encontrado",
            "detalle": "El paquete se instaló pero no se localizó mod_spatialite. "
            "Define MOD_SPATIALITE en .env con la ruta exacta.",
        }
    saved = AtlasConfig().set_mod_spatialite(found)
    return {"estado": "instalado", "ruta": found, "config": saved, "gestor": manager["cmd"]}


def _package_manager() -> dict[str, str] | None:
    """Devuelve el gestor de paquetes del sistema (Linux/macOS)."""
    if sys.platform == "darwin":
        if shutil.which("brew"):
            return {"cmd": "brew", "args": ["install", "libspatialite"], "paquete": "libspatialite"}
        return None
    # Linux: detectar gestor y paquete de mod_spatialite por distro.
    managers = [
        ("apt-get", ["install", "-y", "libsqlite3-mod-spatialite"], "libsqlite3-mod-spatialite"),
        ("dnf", ["install", "-y", "libspatialite"], "libspatialite"),
        ("yum", ["install", "-y", "libspatialite"], "libspatialite"),
        ("zypper", ["install", "-y", "libspatialite"], "libspatialite"),
        ("pacman", ["-S", "--noconfirm", "mod-spatialite"], "mod-spatialite"),
        ("apk", ["add", "--no-cache", "sqlite-spatialite"], "sqlite-spatialite"),
    ]
    for cmd, args, pkg in managers:
        if shutil.which(cmd):
            return {"cmd": cmd, "args": args, "paquete": pkg}
    return None


def _download_spatialite_windows() -> dict[str, Any]:
    """Descarga el binario oficial de Gaia-SINS (solo Windows) a ~/.atlasai/binarios/."""
    import urllib.request

    from atlas_ai.paths import binarios_dir
    from atlas_ai.tools.config_store import AtlasConfig

    url = (
        "https://www.gaia-gis.it/gaia-sins/windows-bin-amd64/"
        "mod_spatialite-5.1.0-win-amd64.7z"
    )
    dest_dir = binarios_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)

    zip_path = dest_dir / "mod_spatialite.7z"
    try:
        urllib.request.urlretrieve(url, zip_path)  # noqa: S310
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_descarga", "detalle": str(exc), "url": url}

    try:
        import py7zr

        with py7zr.SevenZipFile(str(zip_path), mode="r") as z:
            z.extractall(path=str(dest_dir))
    except Exception as exc:  # noqa: BLE001
        zip_path.unlink(missing_ok=True)
        return {"estado": "fallo_extraccion", "detalle": str(exc), "url": url}
    finally:
        zip_path.unlink(missing_ok=True)  # ahorrar espacio

    # Localizar el binario (mod_spatialite.dll en Windows).
    dll = next(
        (p for p in dest_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".dll"
         and p.name.lower().startswith("mod_spatialite")),
        None,
    )
    if dll is None:
        return {"estado": "sin_binario", "dir": str(dest_dir)}

    saved = AtlasConfig().set_mod_spatialite(str(dll))
    return {"estado": "instalado", "ruta": str(dll), "config": saved}


def _detect_postgres() -> dict[str, Any]:
    """Detecta una instalación local de PostgreSQL (binario psql).

    Multiplataforma: primero psql en el PATH, luego las rutas típicas de cada SO
    (Windows: C:/Program Files/PostgreSQL/*; Linux: /usr/lib/postgresql/*/bin,
    /usr/pgsql-*; macOS: /Library/PostgreSQL/*/bin y Homebrew).
    """
    psql = shutil.which("psql")
    if psql:
        return {"instalado": True, "psql": str(psql), "origen": "PATH"}

    bases: list[Path] = []
    if _is_win():
        pf = os.environ.get("ProgramFiles", "C:/Program Files")
        pfx = os.environ.get("ProgramW6432", "")
        for base in (pf, pfx, "C:/PostgreSQL"):
            if base:
                bases.append(Path(base) / "PostgreSQL")
    elif sys.platform == "darwin":
        bases = [
            Path("/Library/PostgreSQL"),
            Path("/opt/homebrew/opt/postgresql@15/bin"),
            Path("/opt/homebrew/opt/postgresql@16/bin"),
            Path("/opt/homebrew/opt/postgresql@17/bin"),
            Path("/usr/local/opt/postgresql/bin"),
        ]
    else:  # Linux / *BSD
        bases = [
            Path("/usr/lib/postgresql"),
            Path("/usr/pgsql"),
        ]

    for base in bases:
        if not base.exists():
            continue
        # /usr/lib/postgresql/15/bin/psql  |  /Library/PostgreSQL/17/bin/psql
        for p in base.glob("*/bin/psql*"):
            if p.is_file():
                return {"instalado": True, "psql": str(p), "origen": str(base)}
        # /usr/lib/postgresql/bin/psql (sin versión) o base/bin/psql directo
        directo = base / "bin" / "psql"
        if directo.is_file():
            return {"instalado": True, "psql": str(directo), "origen": str(base)}
    return {"instalado": False, "psql": None}


def _setup_postgis_local(yes: bool = False) -> dict[str, Any]:
    """Activa PostGIS en un PostgreSQL local: detecta el servidor, pide
    credenciales y ejecuta la activación con autocommit=True:

        CREATE EXTENSION IF NOT EXISTS postgis;
        CREATE EXTENSION IF NOT EXISTS postgis_topology;

    Si la conexión es exitosa, registra la conexión en atlas_config.json
    (postgis_conns) para que el LLM pueda consultarla por nombre.
    """
    import asyncio
    import getpass

    det = _detect_postgres()
    if not det["instalado"]:
        return {
            "estado": "sin_postgres",
            "detalle": (
                "PostgreSQL no está instalado en este equipo. Descárgalo desde "
                "https://www.postgresql.org/download/ e instálalo; luego repite "
                "este paso o registra la conexión con 'atlas-ai postgis add'."
            ),
        }

    print(f"  PostgreSQL detectado: {det['psql']} ({det['origen']})")
    host = input("  Host [localhost]: ").strip() or "localhost"
    port = input("  Puerto [5432]: ").strip() or "5432"
    user = input("  Usuario [postgres]: ").strip() or "postgres"
    dbname = input("  Base de datos [postgres]: ").strip() or "postgres"
    password = getpass.getpass("  Contraseña (no se muestra): ").strip()

    async def _activar() -> str:
        import asyncpg

        dsn = f"postgresql://{user}:{password}@{host}:{port}/{dbname}"
        conn = await asyncpg.connect(dsn, timeout=20)
        try:
            # asyncpg ejecuta fuera de transacción (autocommit por defecto);
            # CREATE EXTENSION exige autocommit en la sesión.
            await conn.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
            await conn.execute("CREATE EXTENSION IF NOT EXISTS postgis_topology;")
            return await conn.fetchval("SELECT postgis_version();") or ""
        finally:
            await conn.close()

    try:
        version = asyncio.run(_activar())
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_conexion", "detalle": str(exc)}

    alias = "postgis_local"
    from atlas_ai.tools.config_store import AtlasConfig

    AtlasConfig().add_postgis_conn(
        alias,
        host=host,
        port=int(port or 5432),
        user=user,
        password=password,
        dbname=dbname,
    )
    return {
        "estado": "activado",
        "conn": alias,
        "version": version,
        "host": host,
        "port": int(port or 5432),
        "dbname": dbname,
    }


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

    if component == "spatialite":
        report["spatialite"] = _install_spatialite_ext(yes=yes)
        return report

    if component == "postgis":
        report["postgis"] = _setup_postgis_local(yes=yes)
        return report

    report["steps"].append(
        {"componente": f"desconocido: {component} (usa uv | deps | graphify | obsidian | spatialite | postgis | all)"}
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

    url = input("URL del plugin MCP Obsidian [http://127.0.0.1:27200/mcp]: ").strip() or "http://127.0.0.1:27200/mcp"
    token = getpass.getpass("API key del plugin Obsidian (no se muestra): ").strip()
    if not token:
        return {"estado": "sin_token"}
    config.set_obsidian(url=url, token=token)
    return {"url": url, "token": "configurado"}


def install_obsidian_app() -> dict[str, Any]:
    """Descarga e inicia el instalador de Obsidian Desktop desde GitHub releases.

    Multiplataforma: baja el asset adecuado de la última release de
    obsidianmd/obsidian-releases (`.exe` Windows, `.dmg` macOS, `.AppImage`
    Linux) y lo lanza con el comando del SO (os.startfile / open / xdg-open).
    Devuelve un reporte con estado: instalador_lanzado | descargado |
    no_soportado | fallo_api | sin_instalador | fallo_descarga.
    """
    import json
    import urllib.request

    if _is_win():
        ext, launcher = ".exe", "startfile"
    elif sys.platform == "darwin":
        ext, launcher = ".dmg", "open"
    elif sys.platform.startswith("linux"):
        ext, launcher = ".AppImage", "xdg-open"
    else:
        return {"estado": "no_soportado", "detalle": f"SO no soportado: {sys.platform}"}

    api = "https://api.github.com/repos/obsidianmd/obsidian-releases/releases/latest"
    try:
        with urllib.request.urlopen(api, timeout=30) as resp:
            release = json.load(resp)
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_api", "detalle": str(exc)}

    tag = release.get("tag_name", "")
    assets = release.get("assets", [])
    instalador = next((a for a in assets if a["name"].lower().endswith(ext)), None)
    if not instalador:
        return {"estado": "sin_instalador", "release": tag, "ext": ext}

    url = instalador.get("browser_download_url", "")
    dest = user_home() / "cache" / instalador["name"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        urllib.request.urlretrieve(url, dest)  # noqa: S310
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_descarga", "detalle": str(exc), "url": url}

    if launcher == "startfile":
        try:
            os.startfile(str(dest))  # type: ignore[attr-defined]  # Windows only
        except OSError:
            return {"estado": "descargado", "archivo": str(dest), "release": tag}
        return {"estado": "instalador_lanzado", "archivo": str(dest), "release": tag}

    # Unix: abrir con el launcher del SO (open / xdg-open). En headless solo se descarga.
    if not shutil.which(launcher):
        return {"estado": "descargado", "archivo": str(dest), "release": tag}
    code, _ = _run([launcher, str(dest)])
    if code != 0:
        return {"estado": "descargado", "archivo": str(dest), "release": tag}
    return {"estado": "instalador_lanzado", "archivo": str(dest), "release": tag}


def save_obsidian_note(estado: str, release: str = "", exe: str = "") -> dict[str, Any]:
    """Guarda una nota de instalación de Obsidian en el cerebro BASE y de APRENDIZAJE.

    Escribe `obsidian_instalado.md` en `memoria/` de ambos cerebros
    (atlas_ai/builtin_knowledge/memoria y ~/.atlasai/brain_learning/memoria).
    """
    from datetime import datetime

    from atlas_ai.paths import brain_learning_dir, builtin_knowledge_dir
    from atlas_ai.tools import knowledge

    knowledge.ensure_brains()
    note = (
        "# Obsidian instalado\n\n"
        f"- Fecha: {datetime.now().isoformat(timespec='seconds')}\n"
        f"- Estado: {estado}\n"
        f"- Release: {release or 'n/a'}\n"
        f"- Instalador: {exe or 'n/a'}\n\n"
        "Los plugins de Obsidian (markitdown y MCP Connector) deben instalarse "
        "manualmente desde Community Plugins dentro de Obsidian.\n"
    )
    guardados: list[str] = []
    for memoria in (builtin_knowledge_dir() / "memoria", brain_learning_dir() / "memoria"):
        memoria.mkdir(parents=True, exist_ok=True)
        destino = memoria / "obsidian_instalado.md"
        destino.write_text(note, encoding="utf-8")
        guardados.append(str(destino))
    return {"estado": "nota_guardada", "archivos": guardados}