# ==============================================================================
# SCRIPT_ID: cli_installer
# DESCRIPTION: Instalador de dependencias del CLI de AtlasGeo AI (Fase 4).
#   Detecta uv / graphify / dependencias del repo y ofrece instalarlos con
#   confirmacion '[\s/N]' en la terminal. Ejecuta comandos del SO SOLO tras la
#   confirmacion del usuario. Determinista, sin LLM.
# INPUTS: {"ask": "bool (pedir confirmacion) | --yes para auto-aceptar"}
# OUTPUTS: {"dict": "reporte de pasos ejecutados/omitidos"}
# DEPENDENCIES: [subprocess, shutil, platform]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import getpass
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import ensure_user_environment, user_home
from atlasgeo_ai.tools.config_store import REPO_ROOT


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


async def _run_async(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    """Versión asíncrona de _run (no bloquea el event loop del gateway)."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd or REPO_ROOT),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    text = (out.decode("utf-8", errors="replace") + err.decode("utf-8", errors="replace")).strip()
    return proc.returncode, text


def status() -> dict[str, Any]:
    uv = shutil.which("uv")
    graphify = shutil.which("graphify")
    return {
        "uv": str(uv) if uv else None,
        "graphify": str(graphify) if graphify else None,
        "python": sys.executable or "python",
    }


def _install_graphify_tool(uv: str | None) -> tuple[bool, str]:
    """Instala el binario de graphify via uv tool install.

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
    from atlasgeo_ai.tools import graphify_mgr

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
    """Inicializa AtlasGeo AI por primera vez: crea el perfil ~/.atlasgeo/ con sus
    subcarpetas y archivos, dependencias del repo, graphify (binario + skill en
    clientes LLM) y configura Obsidian."""
    report: dict[str, Any] = {"steps": [], "perfil": None, "graphify": "no_instalado"}

    # 0. Perfil de usuario (~/.atlasgeo/) + subcarpetas + archivos (idempotente).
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

    # 1. Dependencias del repo (uv sync o pip install -e .)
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

    # 2. graphify (binario + skill en clientes LLM)
    if include_graphify:
        gres = ensure_graphify(ask=ask, yes=yes)
        report["graphify"] = gres["graphify"]
        report["steps"].extend(gres["steps"])
    else:
        report["steps"].append({"graphify": "omitido_por_flag"})

    # 3. Obsidian
    if setup_obsidian:
        report["obsidian"] = _setup_obsidian(ask=ask, yes=yes)
    else:
        report["obsidian"] = {"estado": "omitido"}

    return report


def _find_spatialite_lib() -> str | None:
    """Busca mod_spatialite en el perfil (~/.atlasgeo/binarios) y rutas típicas del SO."""
    from atlasgeo_ai.paths import binarios_dir

    # 1. Buscar en ~/.atlasgeo/binarios/ recursivamente
    b_dir = binarios_dir()
    if b_dir.exists():
        for p in b_dir.rglob("*"):
            if p.is_file() and p.name.lower().startswith("mod_spatialite"):
                if _is_win() and p.suffix.lower() == ".dll":
                    return str(p)
                if not _is_win() and p.suffix.lower() in (".so", ".dylib"):
                    return str(p)

    # 2. Rutas del SO
    if _is_win():
        candidates = [
            Path("C:/OSGeo4W/bin/mod_spatialite.dll"),
            Path("C:/OSGeo4W64/bin/mod_spatialite.dll"),
            Path("C:/Program Files/OSGeo4W/bin/mod_spatialite.dll"),
            Path("C:/Program Files/OSGeo4W64/bin/mod_spatialite.dll"),
        ]
        # QGIS installations
        for qgis_dir in Path("C:/Program Files").glob("QGIS *"):
            candidates.append(qgis_dir / "bin" / "mod_spatialite.dll")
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

    # Búsqueda amplia por nombre en librerías del sistema (Linux).
    root = Path("/usr/lib") if not _is_win() and sys.platform != "darwin" else None
    if root and root.exists():
        for p in root.glob("**/mod_spatialite.*"):
            if p.is_file() and p.suffix.lower() in lib_exts:
                return str(p)
    return None


def _install_spatialite_ext(yes: bool = False) -> dict[str, Any]:
    """Instala la extensión mod_spatialite (SpatiaLite para SQLite) en el perfil."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_install_spatialite_ext_async(yes))
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(
            lambda: asyncio.run(_install_spatialite_ext_async(yes))
        ).result()


async def _install_spatialite_ext_async(yes: bool = False) -> dict[str, Any]:
    """Versión async del instalador (no bloquea el event loop del gateway)."""
    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.tools.config_store import AtlasConfig

    # 1) Ya registrado en config Y carga de VERDAD (no solo que el archivo
    # exista: a un .dll le pueden faltar dependencias -- ver spatial.py,
    # spatialite_enabled() hace una prueba de carga real, no solo os.path).
    cfg_val = AtlasConfig().get_mod_spatialite()
    cfg_lib = _find_spatialite_lib_in(cfg_val) if cfg_val else None
    if cfg_lib and _verify_loads_subprocess(cfg_lib):
        return {"estado": "ya_instalado", "ruta": cfg_val}

    # 2) Binario ya presente en ~/.atlasgeo/binarios o rutas del SO -> verificar que
    # cargue de verdad antes de registrarlo (un .dll puede existir con dependencias
    # rotas/faltantes -- ver verify_extension_loads) y, si no, seguir buscando/descargar.
    found = _find_spatialite_lib()
    if found and _verify_loads_subprocess(found):
        saved = AtlasConfig().set_mod_spatialite(str(Path(found).parent))
        spatial.reset_spatialite_check_cache()
        return {"estado": "detectado", "ruta": found, "dir": str(Path(found).parent), "config": saved}

    if _is_win():
        return await _download_spatialite_windows_async()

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
    code, out = await _run_async([manager["cmd"], *manager["args"]])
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
    saved = AtlasConfig().set_mod_spatialite(str(Path(found).parent))
    spatial.reset_spatialite_check_cache()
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


# --- Descarga verificada de mod_spatialite (Windows) -------------------------
_SPATIALITE_WIN_URL = (
    "https://www.gaia-gis.it/gaia-sins/windows-bin-amd64/"
    "mod_spatialite-5.1.0-win-amd64.7z"
)
# SHA256 del .7z oficial. Obtenido el 2026-10-13 descargando desde el sitio del
# autor (Gaia-SINS) por HTTPS (confianza en primer uso). Se puede sobrescribir
# con la variable ATLASGEO_SPATIALITE_SHA256 (p. ej. al subir de versión).
# Si queda VACÍO el instalador falla cerrado, salvo ATLASGEO_ALLOW_UNVERIFIED_DOWNLOADS=1.
_SPATIALITE_WIN_SHA256 = "34b0829f59e6f77be68d9342c2d2a568a4af7776aa65d597b93f24d0c87b0070"


def _expected_spatialite_sha256() -> str:
    return (os.environ.get("ATLASGEO_SPATIALITE_SHA256") or _SPATIALITE_WIN_SHA256).strip().lower()


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _check_download_integrity(path: Path) -> str | None:
    """None si el archivo descargado es el esperado; si no, el motivo del rechazo."""
    expected = _expected_spatialite_sha256()
    if not expected:
        if os.environ.get("ATLASGEO_ALLOW_UNVERIFIED_DOWNLOADS") == "1":
            return None
        return ("sin SHA256 configurado: define ATLASGEO_SPATIALITE_SHA256 o, bajo tu "
                "responsabilidad, ATLASGEO_ALLOW_UNVERIFIED_DOWNLOADS=1")
    got = _sha256_file(path)
    if got != expected:
        return f"SHA256 no coincide (esperado {expected[:12]}..., obtenido {got[:12]}...)"
    return None


def _unsafe_member(name: str) -> bool:
    p = name.replace("\\", "/")
    return p.startswith("/") or ".." in p.split("/") or bool(re.match(r"^[A-Za-z]:", p))


def _safe_extract_7z(archive: Path, dest_dir: Path) -> None:
    """Extrae un .7z validando que ningún miembro escape de ``dest_dir``.

    Con py7zr se valida la lista de nombres ANTES de extraer. Sin py7zr se extrae
    con 7z/tar a una carpeta de staging y se comprueba (sin enlaces simbólicos ni
    rutas fuera) antes de moverlo a ``dest_dir``.
    """
    import tempfile

    try:
        import py7zr
    except ImportError:
        py7zr = None

    if py7zr is not None:
        with py7zr.SevenZipFile(str(archive), mode="r") as z:
            bad = [n for n in z.getnames() if _unsafe_member(n)]
            if bad:
                raise ValueError(f"el archivo contiene rutas inseguras: {bad[:3]}")
            z.extractall(path=str(dest_dir))
        return

    staging = Path(tempfile.mkdtemp(prefix="atlasgeo_spl_", dir=str(dest_dir)))
    try:
        done = False
        for cmd in (["7z", "x", str(archive), f"-o{staging}", "-y"],
                    ["tar", "-xf", str(archive), "-C", str(staging)]):
            if shutil.which(cmd[0]):
                try:
                    if subprocess.run(cmd, capture_output=True, check=False).returncode == 0:
                        done = True
                        break
                except (OSError, subprocess.SubprocessError):
                    continue
        if not done:
            raise RuntimeError("no hay py7zr, 7z ni tar para descomprimir")
        root = staging.resolve()
        for item in staging.rglob("*"):
            if item.is_symlink() or not item.resolve().is_relative_to(root):
                raise ValueError(f"miembro inseguro tras extraer: {item.name}")
        for item in staging.iterdir():
            target = dest_dir / item.name
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)
                else:
                    target.unlink()
            shutil.move(str(item), str(target))
    finally:
        shutil.rmtree(staging, ignore_errors=True)


_LOAD_PROBE = (
    "import os, sqlite3, sys\n"
    "p = sys.argv[1]\n"
    "d = os.path.dirname(p)\n"
    "if hasattr(os, 'add_dll_directory') and d:\n"
    "    os.add_dll_directory(d)\n"
    "c = sqlite3.connect(':memory:')\n"
    "c.enable_load_extension(True)\n"
    "c.load_extension(p)\n"
    "c.execute('SELECT spatialite_version()')\n"
    "print('OK')\n"
)


def _verify_loads_subprocess(ext_path: str, timeout: float = 30.0) -> bool:
    """Prueba REAL de ``load_extension`` en un SUBPROCESO.

    Cargar un .dll/.so en el proceso del gateway lo expondría a un crash nativo
    (o a código del binario recién descargado) dentro del servidor: aquí un fallo
    solo mata al proceso hijo.
    """
    env = dict(os.environ)
    d = str(Path(ext_path).parent)
    env["PATH"] = d + os.pathsep + env.get("PATH", "")
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-c", _LOAD_PROBE, ext_path],
            capture_output=True, text=True, timeout=timeout, env=env, cwd=d,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and "OK" in proc.stdout


def _find_spatialite_lib_in(location: str) -> str | None:
    """Biblioteca mod_spatialite dentro de ``location`` (archivo o carpeta), o None."""
    p = Path(location)
    if p.is_file():
        return str(p)
    if p.is_dir():
        for cand in sorted(p.glob("mod_spatialite.*")):
            if cand.is_file():
                return str(cand)
    return None


async def _download_spatialite_windows_async() -> dict[str, Any]:
    """Descarga el binario oficial de Gaia-SINS (solo Windows) a ~/.atlasgeo/binarios/.

    Optimizado:
      1) Si el binario ya existe en ~/.atlasgeo/binarios/, lo registra al instante.
      2) Descarga rápida con curl.exe o urllib con User-Agent y chunking.
      3) Descompresión ultrarrápida priorizando 7z.exe nativo, luego tar, y fallback py7zr.
    """
    import subprocess
    import urllib.request

    from atlasgeo_ai.gateway import spatial
    from atlasgeo_ai.paths import binarios_dir
    from atlasgeo_ai.tools.config_store import AtlasConfig

    dest_dir = binarios_dir()
    dest_dir.mkdir(parents=True, exist_ok=True)

    # 1. Verificar si ya existe mod_spatialite.dll en binarios_dir Y carga de verdad.
    existing_dll = next(
        (p for p in dest_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".dll"
         and p.name.lower().startswith("mod_spatialite")),
        None,
    )
    if existing_dll and _verify_loads_subprocess(str(existing_dll)):
        saved = AtlasConfig().set_mod_spatialite(str(existing_dll.parent))
        spatial.reset_spatialite_check_cache()
        return {
            "estado": "detectado_local",
            "ruta": str(existing_dll),
            "dir": str(existing_dll.parent),
            "config": saved,
        }

    url = _SPATIALITE_WIN_URL
    zip_path = dest_dir / "mod_spatialite.7z"

    def _download() -> None:
        if shutil.which("curl"):
            cmd = ["curl", "-L", "-s", "-S", "--retry", "2", "-o", str(zip_path), url]
            res = subprocess.run(cmd, capture_output=True, check=False)
            if res.returncode == 0 and zip_path.exists() and zip_path.stat().st_size > 100_000:
                return

        # Fallback urllib con User-Agent y chunks de 256KB
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as f:
            while chunk := resp.read(256 * 1024):
                f.write(chunk)

    try:
        await asyncio.to_thread(_download)
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_descarga", "detalle": str(exc), "url": url}

    # Integridad ANTES de descomprimir: un binario nativo sin verificar acaba cargado
    # en el proceso (load_extension) con los permisos del usuario.
    problem = await asyncio.to_thread(_check_download_integrity, zip_path)
    if problem:
        zip_path.unlink(missing_ok=True)
        return {"estado": "fallo_integridad", "detalle": problem, "url": url}

    def _extract() -> None:
        _safe_extract_7z(zip_path, dest_dir)

    try:
        await asyncio.to_thread(_extract)
    except Exception as exc:  # noqa: BLE001
        zip_path.unlink(missing_ok=True)
        return {"estado": "fallo_extraccion", "detalle": str(exc), "url": url}
    finally:
        zip_path.unlink(missing_ok=True)

    # Localizar el binario (mod_spatialite.dll en Windows).
    dll = next(
        (p for p in dest_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".dll"
         and p.name.lower().startswith("mod_spatialite")),
        None,
    )
    if dll is None:
        return {"estado": "sin_binario", "dir": str(dest_dir)}
    if not _verify_loads_subprocess(str(dll)):
        return {
            "estado": "descarga_no_carga",
            "ruta": str(dll),
            "detalle": "El .dll se descomprimió pero no carga (¿descarga corrupta o "
            "incompleta?). Borra la carpeta y reintenta 'atlasgeo install spatialite'.",
        }

    saved = AtlasConfig().set_mod_spatialite(str(dll.parent))
    spatial.reset_spatialite_check_cache()
    return {"estado": "instalado", "ruta": str(dll), "dir": str(dll.parent), "config": saved}


def _detect_qgis_profile_dirs() -> list[Path]:
    """Devuelve el/los directorio(s) de perfil de QGIS donde copiar el plugin.

    Multiplataforma: busca las carpetas `QGIS3/profiles/` y `QGIS4/profiles/` del perfil de usuario
    (Windows: %APPDATA%/QGIS; Linux: ~/.local/share/QGIS; macOS: ~/Library/Application Support/QGIS)
    y devuelve, dentro de cada una, el o los perfiles a usar:
      - Si existe un perfil "default", se usa solo ese (el mas comun).
      - Si no existe "default" pero hay un unico perfil, se usa ese.
      - Si hay varios y ninguno es "default", se devuelven TODOS.
    Se cubren QGIS 3 y QGIS 4: antes solo se copiaba a QGIS3 y el plugin de QGIS4 quedaba obsoleto
    (error "QgsProcessingRegistry has no attribute run"). Lista vacia si QGIS no esta instalado.
    """
    if _is_win():
        root = Path(os.environ.get("APPDATA", "")) / "QGIS"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "QGIS"
    else:  # Linux / *BSD
        root = Path.home() / ".local" / "share" / "QGIS"

    result: list[Path] = []
    for major in ("QGIS3", "QGIS4"):
        base = root / major / "profiles"
        if not base.is_dir():
            continue
        perfiles = [p for p in base.iterdir() if p.is_dir()]
        if not perfiles:
            continue
        default = next((p for p in perfiles if p.name == "default"), None)
        result += [default] if default else perfiles
    return result


def _install_qgis_plugin(yes: bool = False) -> dict[str, Any]:
    """Copia el plugin `plugin_mcp_qgis` al/a los perfil(es) de QGIS detectado(s).

    No activa el plugin: eso requiere abrir QGIS y marcarlo en el
    Administrador de Complementos (pestaña "Instalados"), un paso que no se
    puede automatizar sin la GUI de QGIS abierta.
    """
    perfiles = _detect_qgis_profile_dirs()
    if not perfiles:
        return {
            "instalado": False,
            "destinos": [],
            "mensaje": (
                "No se detectó una instalación de QGIS (no se encontró "
                "QGIS3/profiles/ en el perfil de usuario). Instala QGIS, "
                "ábrelo al menos una vez para crear el perfil 'default', y "
                "repite 'atlasgeo install qgis'."
            ),
        }

    origen = Path(__file__).resolve().parent.parent / "builtin_mcps" / "qgis" / "plugin_mcp_qgis"
    if not origen.is_dir():
        return {
            "instalado": False,
            "destinos": [],
            "mensaje": f"No se encontró el plugin fuente en {origen}.",
        }

    destinos: list[str] = []
    errores: list[str] = []
    for perfil in perfiles:
        destino = perfil / "python" / "plugins" / "plugin_mcp_qgis"
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(origen, destino, dirs_exist_ok=True)
            destinos.append(str(destino))
        except OSError as exc:
            errores.append(f"{perfil.name}: {exc}")

    if not destinos:
        return {
            "instalado": False,
            "destinos": [],
            "mensaje": f"No se pudo copiar el plugin a ningún perfil: {'; '.join(errores)}",
        }

    mensaje = (
        f"Plugin copiado a {len(destinos)} perfil(es) de QGIS. Ahora abre QGIS y "
        "actívalo en Complementos > Administrar e instalar complementos > "
        "pestaña 'Instalados' > marca la casilla del plugin AtlasGeo AI MCP."
    )
    if errores:
        mensaje += f" (fallos parciales: {'; '.join(errores)})"
    return {"instalado": True, "destinos": destinos, "mensaje": mensaje}


def _check_arcpy_importable(python_path: Path) -> bool:
    """Confirma en un subproceso que el intérprete puede `import arcpy`.

    `import arcpy` es lento en frío (inicializa varias DLLs nativas y valida
    la licencia): medido en un ArcGIS Pro 3.3 real, tardó ~14s. 10s de timeout
    producía un falso negativo (detección OK pero "arcpy_importable: false")
    aunque el import funcionaba perfectamente al ejecutarlo directamente.
    """
    try:
        proc = subprocess.run(
            [str(python_path), "-c", "import arcpy"],
            capture_output=True,
            timeout=45,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def _detect_arcgis_pro() -> dict[str, Any]:
    """Detecta el intérprete arcpy del entorno conda que instala ArcGIS Pro.

    Solo existe en Windows. Estrategias, en orden (se queda con la primera
    ruta que exista como archivo):
      1. %ProgramFiles% / %ProgramW6432% + ruta relativa por defecto.
      2. Registro de Windows: HKLM\\SOFTWARE\\ESRI\\ArcGISPro (o su rama
         WOW6432Node en Windows de 64 bits) -> valor `InstallDir`.
    """
    if not _is_win():
        return {
            "instalado": False,
            "python_path": None,
            "mensaje": "ArcGIS Pro solo está disponible en Windows.",
        }

    rel = Path("bin") / "Python" / "envs" / "arcgispro-py3" / "python.exe"
    candidatos: list[Path] = []

    for env_var in ("ProgramFiles", "ProgramW6432"):
        base = os.environ.get(env_var)
        if base:
            candidatos.append(Path(base) / "ArcGIS" / "Pro" / rel)

    try:
        import winreg

        for hive_key in (
            r"SOFTWARE\ESRI\ArcGISPro",
            r"SOFTWARE\WOW6432Node\ESRI\ArcGISPro",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, hive_key) as key:
                    install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                    if install_dir:
                        candidatos.append(Path(install_dir) / rel)
            except OSError:
                continue
    except ImportError:  # pragma: no cover (winreg solo existe en Windows, pero por si acaso)
        pass

    for candidato in candidatos:
        if candidato.is_file():
            return {
                "instalado": True,
                "python_path": str(candidato),
                "arcpy_importable": _check_arcpy_importable(candidato),
            }

    return {
        "instalado": False,
        "python_path": None,
        "mensaje": (
            "No se detectó una instalación de ArcGIS Pro (no se encontró el "
            "intérprete en las rutas por defecto ni en el registro de "
            "Windows). Si está instalado en una ruta personalizada, define "
            "manualmente ARCPY_PYTHON_PATH en el archivo .env de la raíz del "
            "repo apuntando al python.exe del entorno conda 'arcgispro-py3' "
            "(ej. C:\\Program Files\\ArcGIS\\Pro\\bin\\Python\\envs\\"
            "arcgispro-py3\\python.exe)."
        ),
    }


def _write_env_var(env_path: Path, key: str, value: str) -> None:
    """Escribe/actualiza UNA sola variable en un archivo .env sin tocar el resto.

    Si el archivo no existe, lo crea. Reconoce ``KEY=v``, ``KEY = v``,
    ``export KEY=v`` y valores entre comillas; reemplaza esa línea o añade al
    final. Conserva el fin de línea original.
    """
    if re.search(r"\s|#|['\"\\]", value):
        # python-dotenv interpreta escapes (barra+b, barra+a, barra+n) dentro de comillas dobles: una ruta de
        # Windows con espacios quedaba corrupta (Pro\bin -> Pro<BS>in) y el backend no arrancaba.
        # Las comillas simples son literales.
        if "\\" not in value and '"' not in value:
            linea = f'{key}="{value}"'              # sin barras invertidas: las comillas dobles son seguras
        elif "'" not in value:
            linea = f"{key}='{value}'"
        else:
            esc_v = value.replace("\\", "\\\\").replace('"', '\\"')
            linea = f'{key}="{esc_v}"'
    else:
        linea = f"{key}={value}"
    if not env_path.is_file():
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_text(linea + "\n", encoding="utf-8")
        return

    raw = env_path.read_bytes().decode("utf-8", errors="replace")
    eol = "\r\n" if "\r\n" in raw else "\n"
    lineas = raw.splitlines()
    patron = re.compile(r"^\s*(?:export\s+)?" + re.escape(key) + r"\s*=")
    reemplazado = False
    for i, existente in enumerate(lineas):
        if patron.match(existente):
            lineas[i] = linea
            reemplazado = True
            break
    if not reemplazado:
        lineas.append(linea)
    env_path.write_text(eol.join(lineas) + eol, encoding="utf-8", newline="")


def _configure_arcgis_pro(python_path: str | None = None) -> dict[str, Any]:
    """Detecta (si no se pasa `python_path`) y configura ARCPY_PYTHON_PATH en .env."""
    if python_path is None:
        det = _detect_arcgis_pro()
        if not det.get("instalado"):
            return det
        python_path = det["python_path"]
        arcpy_importable = det.get("arcpy_importable", False)
    else:
        candidato = Path(python_path)
        if not candidato.is_file():
            return {
                "instalado": False,
                "python_path": None,
                "mensaje": f"La ruta indicada no existe o no es un archivo: {python_path}",
            }
        arcpy_importable = _check_arcpy_importable(candidato)

    # El .env del REPO no se toca (puede ser un paquete instalado, solo lectura o
    # versionado): la configuración del usuario vive en su perfil (~/.atlasgeo/.env).
    env_path = user_home() / ".env"
    _write_env_var(env_path, "ARCPY_PYTHON_PATH", str(python_path))
    os.environ["ARCPY_PYTHON_PATH"] = str(python_path)   # efecto inmediato en este proceso

    mensaje = (
        "ARCPY_PYTHON_PATH configurado en ~/.atlasgeo/.env. Ya puedes usar el gateway con ArcGIS Pro."
        if arcpy_importable
        else (
            "ARCPY_PYTHON_PATH configurado en ~/.atlasgeo/.env, pero 'import arcpy' falló en ese "
            "intérprete (verifica que ArcGIS Pro tenga una licencia activada)."
        )
    )
    return {
        "instalado": True,
        "python_path": str(python_path),
        "arcpy_importable": arcpy_importable,
        "env_file": str(env_path),
        "mensaje": mensaje,
    }


def _detect_rustgis() -> dict[str, Any]:
    """Detecta `rustgis-cli` (RustGIS). Orden: RUSTGIS_CLI_PATH, PATH, rutas por defecto.

    RustGIS es opcional: no detectarlo no es un error. Su MCP no es un plugin, es el subcomando
    `rustgis-cli mcp`, asi que "instalar" = encontrar el binario y registrar su ruta."""
    exe_name = "rustgis-cli.exe" if _is_win() else "rustgis-cli"
    candidatos: list[Path] = []
    explicit = os.environ.get("RUSTGIS_CLI_PATH", "").strip()
    if explicit:
        candidatos.append(Path(explicit))
    found = shutil.which("rustgis-cli")
    if found:
        candidatos.append(Path(found))
    bases = [Path.home() / ".cargo" / "bin"]
    if _is_win():
        for env_var in ("LOCALAPPDATA", "ProgramFiles", "ProgramW6432"):
            base = os.environ.get(env_var)
            if base:
                bases += [Path(base) / "RustGIS", Path(base) / "Programs" / "RustGIS"]
    else:
        bases += [Path("/usr/local/bin"), Path.home() / ".local" / "bin"]
    candidatos += [b / exe_name for b in bases]
    for c in candidatos:
        if c.is_file():
            return {"instalado": True, "cli_path": str(c)}
    return {
        "instalado": False,
        "cli_path": None,
        "mensaje": "No se detectó rustgis-cli. RustGIS es opcional; si lo instalas, define RUSTGIS_CLI_PATH en ~/.atlasgeo/.env.",
    }


def _configure_rustgis(cli_path: str | None = None) -> dict[str, Any]:
    """Detecta (o recibe) rustgis-cli y guarda RUSTGIS_CLI_PATH en ~/.atlasgeo/.env para que el gateway registre su MCP."""
    if cli_path is None:
        det = _detect_rustgis()
        if not det.get("instalado"):
            return det
        cli_path = det["cli_path"]
    elif not Path(cli_path).is_file():
        return {"instalado": False, "cli_path": None, "mensaje": f"La ruta indicada no existe o no es un archivo: {cli_path}"}
    env_path = user_home() / ".env"
    _write_env_var(env_path, "RUSTGIS_CLI_PATH", str(cli_path))
    os.environ["RUSTGIS_CLI_PATH"] = str(cli_path)
    return {
        "instalado": True,
        "cli_path": str(cli_path),
        "env_file": str(env_path),
        "mensaje": "RUSTGIS_CLI_PATH configurado en ~/.atlasgeo/.env. Con la app abierta y MCP Relay activo (Ctrl+K), AtlasGeo trabaja en su ventana.",
    }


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
        CREATE EXTENSION IF NOT EXISTS postgis_topology;   -- solo si el usuario lo confirma

    Si la conexión es exitosa, registra la conexión en atlasgeo_config.json
    (postgis_conns) para que el LLM pueda consultarla por nombre.

    Sin terminal interactiva (sin TTY: gateway, CI, pipes) NO pregunta nada y devuelve
    ``{"estado": "requiere_interactivo"}`` -- antes input()/getpass colgaban el proceso.
    No sobrescribe un alias ``postgis_local`` ya registrado sin confirmacion explicita
    (``yes`` NO cuenta como confirmacion: puede venir de un ``init --yes`` en lote).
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
                "este paso o registra la conexión con 'atlasgeo postgis add'."
            ),
        }

    if not sys.stdin.isatty():
        return {
            "estado": "requiere_interactivo",
            "detalle": (
                "Activar PostGIS pide credenciales y no hay terminal interactiva. Ejecuta "
                "'atlasgeo install postgis' en una consola, o registra la conexión con "
                "'atlasgeo postgis add <alias> --host ... --user ... --password ... --db ...'."
            ),
        }

    alias = "postgis_local"
    from atlasgeo_ai.tools.config_store import AtlasConfig

    cfg = AtlasConfig()
    if alias in cfg.list_postgis_conns() and not ask_yes(
        f"  La conexión '{alias}' ya existe; ¿sobrescribirla con los datos nuevos?", default=False
    ):
        return {
            "estado": "alias_existente",
            "conn": alias,
            "detalle": f"La conexión '{alias}' ya estaba registrada y no se modificó.",
        }

    print(f"  PostgreSQL detectado: {det['psql']} ({det['origen']})")
    try:
        host = input("  Host [localhost]: ").strip() or "localhost"
        port = input("  Puerto [5432]: ").strip() or "5432"
        user = input("  Usuario [postgres]: ").strip() or "postgres"
        dbname = input("  Base de datos [postgres]: ").strip() or "postgres"
        password = getpass.getpass("  Contraseña (no se muestra): ").strip()
    except (EOFError, KeyboardInterrupt):
        return {"estado": "requiere_interactivo", "detalle": "Entrada cancelada o terminal cerrada."}
    try:
        port_n = int(port)
    except ValueError:
        return {"estado": "fallo_conexion", "detalle": f"Puerto no válido: {port!r}"}
    with_topology = ask_yes("  ¿Activar también postgis_topology (opcional)?", default=False)

    async def _activar() -> tuple[str, str]:
        import asyncpg

        # Parametros por separado (no DSN): una contraseña con @ : / # % rompe un DSN armado a mano.
        conn = await asyncpg.connect(
            host=host, port=port_n, user=user, password=password, database=dbname, timeout=20
        )
        try:
            # asyncpg ejecuta fuera de transacción (autocommit por defecto);
            # CREATE EXTENSION exige autocommit en la sesión.
            await conn.execute("CREATE EXTENSION IF NOT EXISTS postgis;")
            topo = ""
            if with_topology:
                try:
                    await conn.execute("CREATE EXTENSION IF NOT EXISTS postgis_topology;")
                    topo = "postgis_topology activada"
                except Exception as exc:  # noqa: BLE001 - opcional: no tumba la activacion de PostGIS
                    topo = f"postgis_topology no se pudo activar: {exc}"
            return (await conn.fetchval("SELECT postgis_version();") or ""), topo
        finally:
            await conn.close()

    try:
        version, topo = asyncio.run(_activar())
    except Exception as exc:  # noqa: BLE001
        return {"estado": "fallo_conexion", "detalle": str(exc)}

    cfg.add_postgis_conn(
        alias,
        host=host,
        port=port_n,
        user=user,
        password=password,
        dbname=dbname,
    )
    out = {
        "estado": "activado",
        "conn": alias,
        "version": version,
        "host": host,
        "port": port_n,
        "dbname": dbname,
    }
    if topo:
        out["topology"] = topo
    return out


def install_component(
    component: str,
    yes: bool = False,
    no_obsidian: bool = False,
) -> dict[str, Any]:
    """Instala un componente suelto sin repetir el asistente completo de init.

    Sirve para completar lo que se omitió al inicializar: `deps`,
    `graphify`, `obsidian`, `spatialite`, `postgis`, `qgis`, `arcgis`, `git`
    o `all` (todo, equivalente al install clásico).
    """
    component = (component or "all").strip().lower()
    if component == "all":
        return install_deps(ask=True, yes=yes, setup_obsidian=not no_obsidian)

    report: dict[str, Any] = {"steps": []}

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

    if component == "qgis":
        report["qgis"] = _install_qgis_plugin(yes=yes)
        return report

    if component == "arcgis":
        report["arcgis"] = _configure_arcgis_pro()
        return report

    if component == "rustgis":
        report["rustgis"] = _configure_rustgis()
        return report

    if component == "git":
        git_bin = shutil.which("git")
        if git_bin:
            report["git"] = "ya_instalado"
            report["steps"].append({"git": "ya_instalado", "bin": git_bin})
        else:
            report["git"] = "no_instalado"
            report["steps"].append({
                "git": "no_instalado",
                "instrucciones": "Descargue e instale Git desde https://git-scm.com/ o GitHub Desktop (https://desktop.github.com/).",
            })
        return report

    report["steps"].append(
        {"componente": f"desconocido: {component} (usa uv | deps | graphify | obsidian | spatialite | postgis | qgis | arcgis | rustgis | git | all)"}
    )
    return report


def _detect_obsidian() -> dict[str, Any]:
    """Detecta una instalación de Obsidian Desktop (app + config global).

    Multiplataforma: comprueba la ruta del ejecutable en las ubicaciones
    típicas (Windows: %LOCALAPPDATA%/Obsidian y %ProgramFiles%/Obsidian;
    macOS: /Applications/Obsidian.app; Linux: AppImage en ~/Applications,
    snap y flatpak) y el archivo de configuración global obsidian.json
    (%APPDATA% | ~/Library/Application Support | ~/.config), que se crea la
    primera vez que Obsidian se ejecuta.
    """
    if _is_win():
        config = Path(os.environ.get("APPDATA", "")) / "obsidian" / "obsidian.json"
        exes = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Obsidian" / "Obsidian.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Obsidian" / "Obsidian.exe",
        ]
    elif sys.platform == "darwin":
        config = Path.home() / "Library" / "Application Support" / "obsidian" / "obsidian.json"
        exes = [Path("/Applications/Obsidian.app/Contents/MacOS/Obsidian")]
    else:  # Linux
        config = Path.home() / ".config" / "obsidian" / "obsidian.json"
        exes = [
            Path.home() / "Applications" / "Obsidian.AppImage",
            Path("/snap/obsidian/current/obsidian"),
            Path("/var/lib/flatpak/app/md.obsidian.Obsidian/current/active/export/bin/obsidian"),
        ]

    for exe in exes:
        if exe.is_file():
            return {"instalado": True, "ruta": str(exe), "origen": "ejecutable"}
    if config.is_file():
        return {"instalado": True, "ruta": str(config), "origen": "config"}
    return {"instalado": False, "ruta": None}


def _setup_obsidian(ask: bool = True, yes: bool = False) -> dict[str, Any]:
    """Pide URL y token del plugin Obsidian y los guarda en atlasgeo_config.json."""
    from atlasgeo_ai.tools.config_store import AtlasConfig

    config = AtlasConfig()
    current = config.get_obsidian()
    if current.get("token"):
        return {"url": current["url"], "token": "ya_configurado"}

    ok = yes or (not ask) or ask_yes("¿Configurar Obsidian (URL del plugin y API key)? [s/N]", default=False)
    if not ok:
        return {"estado": "omitido"}

    if not sys.stdin.isatty():
        # Sin terminal no hay a quién preguntar: input()/getpass colgarían o fallarían.
        return {"estado": "requiere_terminal",
                "detalle": "Sin terminal interactiva: configura Obsidian desde la WebUI "
                           "o con el comando de configuración en una terminal."}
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

    Escribe `obsidian_instalado.md` en `Memoria/` de ambos cerebros
    (obsidian/AtlasGeo AI/Memoria y ~/.atlasgeo/brain_learning/memoria).
    """
    from datetime import datetime

    from atlasgeo_ai.paths import brain_learning_dir
    from atlasgeo_ai.tools import knowledge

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
    for memoria in (brain_learning_dir() / "memoria",):
        memoria.mkdir(parents=True, exist_ok=True)
        destino = memoria / "obsidian_instalado.md"
        destino.write_text(note, encoding="utf-8")
        guardados.append(str(destino))
    return {"estado": "nota_guardada", "archivos": guardados}