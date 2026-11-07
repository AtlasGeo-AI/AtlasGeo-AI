# ==============================================================================
# SCRIPT_ID: cli_resources
# DESCRIPTION: Gestion de skills, BDs espaciales, conexiones PostGIS y
#   workspaces (Fases 4 y 5).
#   - add-skill <nombre|ruta>: registra/copia un skill en skills/<nombre>/SKILL.md.
# INPUTS: {"nombre": "str", "path": "str?", "allow_risky": "bool"}
# OUTPUTS: {"dict": "reporte de la operacion"}
# DEPENDENCIES: [shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.tools.config_store import (
    PG_DEFAULT_DBNAME,
    PG_DEFAULT_HOST,
    PG_DEFAULT_PORT,
    PG_DEFAULT_USER,
    AtlasConfig,
    REPO_ROOT,
    sanitize_name,
)
from atlasgeo_ai.paths import user_skills_dir

SKILLS_PATH = user_skills_dir()


def add_skill(name_or_path: str, *, allow_risky: bool = False) -> dict[str, Any]:
    """Instala/registra una skill local, SIEMPRE tras vetting.

    La skill se copia primero a una carpeta temporal del perfil, se revisa con
    ``vetting.vet_skill`` y solo si pasa (o ``allow_risky``) reemplaza el destino
    con backup. ``allow_risky`` es solo por nombre (el antiguo ``yes`` posicional se elimino).
    """
    src = Path(name_or_path)
    config = AtlasConfig()
    source = str(src)

    if src.is_dir() and (src / "SKILL.md").exists():
        safe = sanitize_name(src.name)
        dest = SKILLS_PATH / safe
        tmp = _fresh_tmp(safe)
        shutil.copytree(src, tmp, symlinks=True)
        return _install_vetted(tmp, dest, safe, source, config, allow_risky, estado="copiado", origen=str(src))
    if src.is_file() and src.name in ("SKILL.md",):
        safe = sanitize_name(src.parent.name)
        dest = SKILLS_PATH / safe
        tmp = _fresh_tmp(safe)
        tmp.mkdir(parents=True)
        shutil.copy2(src, tmp / "SKILL.md")
        return _install_vetted(tmp, dest, safe, source, config, allow_risky, estado="copiado", origen=str(src))
    safe_existing = sanitize_name(name_or_path)
    existing = SKILLS_PATH / safe_existing / "SKILL.md"
    if existing.exists():
        from atlasgeo_ai.tools import vetting

        review = vetting.vet_skill(existing.parent)
        rejected = _vet_rejection(review, safe_existing, name_or_path, allow_risky)
        if rejected:
            return rejected
        config.register_skill(safe_existing, path=str(existing.parent), source=source)
        return {"skill": safe_existing, "path": str(existing.parent), "estado": "registrado"}
    return {"error": "ruta o skill no encontrado", "sugerencia": f"busca en {SKILLS_PATH}"}


def _fresh_tmp(safe: str) -> Path:
    """Carpeta temporal hermana del destino (mismo volumen), limpia."""
    SKILLS_PATH.mkdir(parents=True, exist_ok=True)
    tmp = SKILLS_PATH / f".{safe}_incoming"
    if tmp.exists():
        _rmtree_robust(tmp)
    return tmp


def _vet_rejection(review: dict[str, Any], safe: str, origen: str, allow_risky: bool) -> dict[str, Any] | None:
    """Política única de vetting para skills: devuelve el dict de rechazo o None si pasa."""
    from atlasgeo_ai.tools import vetting

    if review["verdict"] == "blocked" or (review["verdict"] == "review" and not allow_risky):
        return {
            "skill": safe, "origen": origen,
            "revision": {"verdict": review["verdict"], "reasons": review["reasons"],
                         "scripts": review["scripts"], "injection": review["injection"]},
            "revision_lines": vetting.format_report(review),
            "estado": "bloqueada" if review["verdict"] == "blocked" else "rechazada_riesgo",
        }
    return None


def _install_vetted(
    tmp: Path, dest: Path, safe: str, source: str, config: AtlasConfig, allow_risky: bool,
    *, estado: str, origen: str,
) -> dict[str, Any]:
    """Vetea ``tmp`` ANTES de tocar ``dest``; si pasa, lo reemplaza con backup y registra."""
    from atlasgeo_ai.tools import mcp_mgr, vetting

    review = vetting.vet_skill(tmp)
    rejected = _vet_rejection(review, safe, origen, allow_risky)
    if rejected:
        _rmtree_robust(tmp)
        return rejected
    try:
        mcp_mgr.swap_dir(tmp, dest)
    except OSError as exc:
        _rmtree_robust(tmp)
        return {"skill": safe, "estado": "en_uso", "salida": f"no se pudo reemplazar {dest}: {exc}"}
    config.register_skill(safe, path=str(dest), source=source)
    return {"skill": safe, "origen": origen, "path": str(dest), "estado": estado,
            "revision": {"verdict": review["verdict"], "reasons": review["reasons"],
                         "scripts": review["scripts"], "injection": review["injection"]},
            "revision_lines": vetting.format_report(review)}


def _rmtree_robust(path: Path, attempts: int = 3) -> bool:
    def _fix_and_retry(func, p) -> None:
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    def _onerror(func, p, exc_info):          # Python < 3.12
        _fix_and_retry(func, p)

    def _onexc(func, p, exc):                 # Python >= 3.12 (onerror esta deprecado)
        _fix_and_retry(func, p)

    for _ in range(attempts):
        if not path.exists():
            return True
        if sys.version_info >= (3, 12):
            shutil.rmtree(path, onexc=_onexc)
        else:
            shutil.rmtree(path, onerror=_onerror)
        if not path.exists():
            return True
        time.sleep(0.3)
    return not path.exists()


def add_skill_git(url: str, *, allow_risky: bool = False) -> dict[str, Any]:
    """Clona una skill desde GitHub hacia ~/.atlasgeo/skills/<nombre> (con vetting previo)."""
    from atlasgeo_ai.tools import mcp_mgr

    name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1])
    safe = sanitize_name(name)
    if not mcp_mgr.is_http_url(url):
        return {"skill": safe, "estado": "url_invalida",
                "salida": "Solo se aceptan URLs http(s) de un repositorio git."}
    if not shutil.which("git"):
        return {
            "skill": safe,
            "estado": "sin_git",
            "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
        }

    tmp = _fresh_tmp(safe)
    code, out = mcp_mgr.git_clone(url, tmp)
    if code != 0:
        _rmtree_robust(tmp)
        return {"skill": safe, "estado": "clone_fallo", "salida": out[:400]}

    res = _install_vetted(tmp, SKILLS_PATH / safe, safe, url, AtlasConfig(), allow_risky,
                          estado="clonado", origen=url)
    if res.get("estado") == "clonado":
        from atlasgeo_ai.brain.hooks import learn_installed

        learn_installed("skill", safe, source=url, description=f"Skill instalada desde {url}")
    return res


def update_skill(name: str, *, allow_risky: bool = False) -> dict[str, Any]:
    """Actualiza una skill del perfil RE-VETÁNDOLA (misma política que al instalarla).

    Ya no hace ``git pull`` en sitio: re-clona (o re-copia si el origen es una
    carpeta local) a una carpeta temporal, la revisa con ``vetting.vet_skill`` y solo
    si pasa reemplaza la instalada, con backup. Un upstream que se vuelve malicioso
    queda rechazado y la versión instalada no cambia.
    """
    import subprocess

    from atlasgeo_ai.tools import mcp_mgr

    config = AtlasConfig()
    entry = config.list_skills().get(name)
    if entry is None:
        return {"skill": name, "estado": "no_registrado"}
    source = entry.get("source", "")
    dest = Path(entry.get("path", SKILLS_PATH / name))
    safe = sanitize_name(name)
    no_git = {
        "skill": name, "estado": "sin_git",
        "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
    }

    url = source if mcp_mgr.is_http_url(source) else ""
    if not url and dest.exists() and (dest / ".git").exists() and shutil.which("git"):
        try:
            proc = subprocess.run(
                ["git", "-C", str(dest), "remote", "get-url", "origin"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
            cand = proc.stdout.strip()
            if proc.returncode == 0 and mcp_mgr.is_http_url(cand):
                url = cand
        except (OSError, subprocess.SubprocessError):
            pass

    if url:
        if not shutil.which("git"):
            return no_git
        tmp = _fresh_tmp(safe)
        code, out = mcp_mgr.git_clone(url, tmp)
        if code != 0:
            _rmtree_robust(tmp)
            return {"skill": name, "estado": "clone_fallo", "salida": out[:400]}
        res = _install_vetted(tmp, dest, safe, url, config, allow_risky, estado="actualizada", origen=url)
        return res
    if source and Path(source).is_dir():
        tmp = _fresh_tmp(safe)
        shutil.copytree(Path(source), tmp, symlinks=True)
        return _install_vetted(tmp, dest, safe, source, config, allow_risky,
                               estado="actualizada", origen=source)
    return {"skill": name, "estado": "sin_origen", "path": str(dest)}


def list_skills(config: AtlasConfig) -> dict[str, Any]:
    return config.list_skills()


def is_safe_skill_name(name: str) -> bool:
    """Un nombre de skill es un solo segmento: sin separadores, `..`, ni rutas absolutas."""
    n = (name or "").strip()
    return bool(n) and n not in (".", "..") and ".." not in n and not any(c in n for c in ("/", "\\", ":", "\x00"))


def remove_skill(name: str) -> dict[str, Any]:
    """Desregistra la skill. La confirmacion es responsabilidad del llamador (CLI: --yes / prompt)."""
    if not is_safe_skill_name(name):
        return {"skill": name, "estado": "nombre_invalido",
                "detalle": "el nombre no puede contener separadores de ruta ni '..'"}
    config = AtlasConfig()
    if not config.unregister_skill(name):
        return {"skill": name, "estado": "no_registrado"}
    return {"skill": name, "estado": "desregistrado"}


def add_spatial_db(name: str, path: str) -> dict[str, Any]:
    """Registra una BD espacial tras validar que es un SQLite/GeoPackage real (cabecera)."""
    from atlasgeo_ai.gateway.spatial import validate_db_file

    from atlasgeo_ai.gateway import gdb

    target = Path(path)
    if not target.is_absolute():
        target = (REPO_ROOT / target).resolve()
    es_gdb = gdb.is_gdb(target)
    if not (target.is_file() or es_gdb):
        return {"db": name, "estado": "no_encontrado", "path": str(target)}
    try:
        validate_db_file(target)
    except ValueError as exc:
        return {"db": name, "estado": "invalida", "path": str(target), "detalle": str(exc)}
    capas = None
    if es_gdb:                                  # Geodatabase: se lee con GDAL y se deja lista su copia GeoPackage (solo lectura)
        try:
            capas = gdb.build_mirror(target)["layers"]
        except ValueError as exc:
            return {"db": name, "estado": "invalida", "path": str(target), "detalle": str(exc)}
    config = AtlasConfig()
    config.add_spatial_db(sanitize_name(name), path=str(target))
    rep = {"db": name, "estado": "registrada", "path": str(target)}
    if capas is not None:
        rep["tipo"] = "geodatabase"
        rep["capas"] = [c["layer"] for c in capas if "error" not in c]
        rep["con_error"] = [c for c in capas if "error" in c]
    return rep


def list_spatial_dbs(config: AtlasConfig) -> dict[str, Any]:
    return config.list_spatial_dbs()


def remove_spatial_db(name: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway import gdb

    config = AtlasConfig()
    old_path = (config.list_spatial_dbs().get(name) or {}).get("path")
    if not config.remove_spatial_db(name):
        return {"db": name, "estado": "no_registrada"}
    if old_path and gdb.is_gdb(old_path):       # la copia GeoPackage es nuestra; la .gdb del usuario no se toca
        gdb.drop_mirror(old_path)
    return {"db": name, "estado": "eliminada"}


def add_postgis_conn(
    name: str,
    *,
    host: str = PG_DEFAULT_HOST,
    port: int = PG_DEFAULT_PORT,
    user: str = PG_DEFAULT_USER,
    password: str = "",
    dbname: str = PG_DEFAULT_DBNAME,
) -> dict[str, Any]:
    config = AtlasConfig()
    slug = sanitize_name(name)
    config.add_postgis_conn(
        slug,
        host=host or PG_DEFAULT_HOST,
        port=int(port or PG_DEFAULT_PORT),
        user=user or PG_DEFAULT_USER,
        password=password or "",
        dbname=dbname or PG_DEFAULT_DBNAME,
    )
    return {
        "conn": slug,
        "estado": "registrada",
        "host": host or PG_DEFAULT_HOST,
        "port": int(port or PG_DEFAULT_PORT),
        "user": user or PG_DEFAULT_USER,
        "dbname": dbname or PG_DEFAULT_DBNAME,
        "password_set": bool(password),
    }


def list_postgis_conns(config: AtlasConfig) -> dict[str, Any]:
    return config.list_postgis_conns()


def remove_postgis_conn(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_postgis_conn(name):
        return {"conn": name, "estado": "no_registrada"}
    return {"conn": name, "estado": "eliminada"}


def add_workspace(name: str, path: str, *, create: bool = False,
                  origen: str | None = None, utm_zone: str = "", require_utm: bool = False) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import UtmRequired, add_workspace as _add, get_catalog

    if origen is None:
        origen = "creado" if create else "mapeado"
    try:
        rep = _add(name, path, create=create, origen=origen, utm_zone=utm_zone, require_utm=require_utm)
    except FileNotFoundError as exc:
        return {"workspace": name, "estado": "no_encontrado", "ruta": str(exc)}
    except UtmRequired as exc:
        return {"workspace": name, "estado": "utm_requerida", "detalle": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "sin_nombre", "detalle": str(exc)}
    try:
        catalog = get_catalog(name).get("catalog", {})
        proj = projects.register(name, rep["path"], catalog, scanned_at=rep.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def set_workspace_utm(name: str, utm_zone: str) -> dict[str, Any]:
    """Define (o con '' quita) la zona UTM de trabajo de un workspace."""
    from atlasgeo_ai.gateway.workspace import set_workspace_utm as _set

    try:
        return _set(name, utm_zone)
    except KeyError as exc:
        return {"workspace": name, "estado": "no_registrado", "detalle": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "utm_invalida", "detalle": str(exc)}


def rescan_workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import get_catalog, refresh_workspace

    try:
        rep = refresh_workspace(name)
    except KeyError as exc:
        return {"workspace": name, "estado": "no_registrado", "detalle": str(exc)}
    try:
        entry = get_catalog(name)
        proj = projects.register(name, entry.get("path", rep.get("path", "")),
                                 entry.get("catalog", {}), scanned_at=entry.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def put_files(
    workspace: str, paths: list[str], *, force: bool = False, ingest: bool = True
) -> dict[str, Any]:
    """Copia archivos/carpetas DENTRO de un workspace (nunca fuera), re-cataloga y, si
    hay documentos (Word/PDF/...), los convierte a Markdown sin LLM. Lo usa la CLI
    (`atlasgeo workspace put`); la WebUI hace lo mismo desde /api/upload."""
    from atlasgeo_ai.gateway.workspace import EXCLUDED_DIRS

    ws = AtlasConfig().list_workspaces().get(workspace)
    if ws is None:
        return {"workspace": workspace, "estado": "no_registrado"}
    root = Path(ws["path"]).resolve()

    copied: list[Path] = []
    skipped: list[str] = []
    for raw in paths:
        src = Path(raw).expanduser()
        if src.is_dir():
            items = [
                (f, Path(src.name) / f.relative_to(src))
                for f in sorted(src.rglob("*"))
                if f.is_file() and not (set(f.relative_to(src).parts[:-1]) & EXCLUDED_DIRS)
            ]
        elif src.is_file():
            items = [(src, Path(src.name))]
        else:
            skipped.append(f"{raw} (no existe)")
            continue
        for f, rel in items:
            dest = (root / rel).resolve()
            try:
                dest.relative_to(root)
            except ValueError:
                skipped.append(f"{rel} (fuera del workspace)")
                continue
            if dest.exists() and not force:
                skipped.append(str(rel))
                continue
            try:
                if dest.exists() and os.path.samefile(f, dest):
                    skipped.append(f"{rel} (es el mismo archivo)")
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest)
            except shutil.SameFileError:
                skipped.append(f"{rel} (es el mismo archivo)")
                continue
            except OSError as exc:          # un archivo bloqueado/sin permiso no aborta el resto
                skipped.append(f"{rel} (error: {exc})")
                continue
            copied.append(dest)

    rescan = rescan_workspace(workspace)
    ingested: list[dict[str, Any]] = []
    if ingest:
        from atlasgeo_ai.tools.ingest import ingest_many, is_ingestible

        docs = [p for p in copied if is_ingestible(p)]
        if docs:
            ingested = ingest_many(docs)
    return {
        "workspace": workspace, "estado": "ok", "copiados": len(copied), "omitidos": skipped,
        "archivos": [str(p) for p in copied], "ingested": ingested,
        "counts": rescan.get("counts", {}),
    }


def list_workspaces(config: AtlasConfig) -> dict[str, Any]:
    return config.list_workspaces()


def rename_workspace(old: str, new: str) -> dict[str, Any]:
    """Renombra un workspace en el registro único y actualiza el encabezado de
    .atlasgeo/ATLASGEO.md si existe (mantiene el catálogo)."""
    from atlasgeo_ai.tools import projects

    config = AtlasConfig()
    if not config.rename_workspace(old, new):
        return {"workspace": old, "estado": "no_registrado"}
    entry = config.list_workspaces().get(new) or {}
    path = entry.get("path", "")
    if path:
        md = Path(path).resolve() / projects.ATLASGEO_DIR / projects.ATLASGEO_MD
        if md.exists():
            try:
                text = md.read_text(encoding="utf-8")
                lines = text.splitlines()
                if lines and lines[0].startswith("# Proyecto:"):
                    lines[0] = f"# Proyecto: {new}"
                    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
            except OSError:
                pass
    return {"workspace": old, "estado": "renombrado", "nuevo": new, "path": path}


def remove_workspace(name: str) -> dict[str, Any]:
    from atlasgeo_ai.tools import projects
    from atlasgeo_ai.gateway.workspace import remove_workspace as _remove

    if not _remove(name):
        return {"workspace": name, "estado": "no_registrado"}
    projects.remove(name)
    return {"workspace": name, "estado": "eliminado"}