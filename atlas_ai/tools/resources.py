# ==============================================================================
# SCRIPT_ID: cli_resources
# DESCRIPTION: Gestion de skills, BDs espaciales, conexiones PostGIS y
#   workspaces (Fases 4 y 5).
#   - add-skill <nombre|ruta>: registra/copia un skill en skills/<nombre>/SKILL.md.
# INPUTS: {"nombre": "str", "path": "str?", "yes": "bool"}
# OUTPUTS: {"dict": "reporte de la operacion"}
# DEPENDENCIES: [shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from atlas_ai.tools.config_store import AtlasConfig, REPO_ROOT, sanitize_name
from atlas_ai.paths import user_skills_dir

SKILLS_PATH = user_skills_dir()


def add_skill(name_or_path: str, yes: bool = False) -> dict[str, Any]:
    src = Path(name_or_path)
    config = AtlasConfig()
    source = str(src)

    if src.is_dir() and (src / "SKILL.md").exists():
        safe = sanitize_name(src.name)
        dest = SKILLS_PATH / safe
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(src, dest)
        config.register_skill(safe, path=str(dest), source=source)
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    if src.is_file() and src.name in ("SKILL.md",):
        safe = sanitize_name(src.parent.name)
        dest = SKILLS_PATH / safe / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        config.register_skill(safe, path=str(dest.parent), source=source)
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    existing = SKILLS_PATH / sanitize_name(name_or_path) / "SKILL.md"
    if existing.exists():
        config.register_skill(sanitize_name(name_or_path), path=str(existing.parent), source=source)
        return {"skill": sanitize_name(name_or_path), "path": str(existing.parent), "estado": "registrado"}
    return {"error": "ruta o skill no encontrado", "sugerencia": f"busca en {SKILLS_PATH}"}


def _rmtree_robust(path: Path, attempts: int = 3) -> bool:
    import os
    import stat
    import time

    def _onerror(func, p, exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    for _ in range(attempts):
        if not path.exists():
            return True
        shutil.rmtree(path, onerror=_onerror)
        if not path.exists():
            return True
        time.sleep(0.3)
    return not path.exists()


def add_skill_git(url: str, yes: bool = False, allow_risky: bool = False) -> dict[str, Any]:
    """Clona una skill desde GitHub hacia ~/.atlasai/skills/<nombre>."""
    import re
    import subprocess

    if not shutil.which("git"):
        return {
            "skill": re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1]),
            "estado": "sin_git",
            "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
        }

    name = re.sub(r"\.git$", "", url.rstrip("/").split("/")[-1])
    safe = sanitize_name(name)
    tmp = SKILLS_PATH / f".{safe}_download"
    if tmp.exists():
        _rmtree_robust(tmp)
    proc = subprocess.run(
        ["git", "clone", "--depth", "1", url, str(tmp)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        _rmtree_robust(tmp)
        return {"skill": safe, "estado": "clone_fallo", "salida": (proc.stdout + proc.stderr)[:400]}

    from atlas_ai.tools import vetting

    review = vetting.vet_skill(tmp)
    revision = {"verdict": review["verdict"], "reasons": review["reasons"],
                "scripts": review["scripts"], "injection": review["injection"]}
    if review["verdict"] == "blocked" or (review["verdict"] == "review" and not allow_risky):
        _rmtree_robust(tmp)
        return {
            "skill": safe, "origen": url, "revision": revision,
            "revision_lines": vetting.format_report(review),
            "estado": "bloqueada" if review["verdict"] == "blocked" else "rechazada_riesgo",
        }

    dest = SKILLS_PATH / safe
    if dest.exists():
        _rmtree_robust(dest)
    shutil.move(str(tmp), str(dest))
    config = AtlasConfig()
    config.register_skill(safe, path=str(dest), source=url)
    from atlas_ai.brain.hooks import learn_installed

    learn_installed("skill", safe, source=url, description=f"Skill instalada desde {url}")
    return {"skill": safe, "origen": url, "path": str(dest), "estado": "clonado", "revision": revision,
            "revision_lines": vetting.format_report(review)}


def update_skill(name: str, yes: bool = False) -> dict[str, Any]:
    """Sincroniza/actualiza una skill del perfil de usuario.

    Si tiene repositorio Git (.git o source URL), ejecuta `git pull` o re-clona de forma segura.
    Si se registró desde una carpeta local, la copia de nuevo.
    """
    import subprocess

    config = AtlasConfig()
    entry = config.list_skills().get(name)
    if entry is None:
        return {"skill": name, "estado": "no_registrado"}
    source = entry.get("source", "")
    dest = Path(entry.get("path", SKILLS_PATH / name))

    if dest.exists() and (dest / ".git").exists():
        if not shutil.which("git"):
            return {
                "skill": name,
                "estado": "sin_git",
                "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
            }
        proc = subprocess.run(
            ["git", "-C", str(dest), "pull"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode == 0:
            return {"skill": name, "estado": "actualizada", "origen": source, "path": str(dest), "salida": proc.stdout.strip()}

    if source.startswith(("http://", "https://")):
        if not shutil.which("git"):
            return {
                "skill": name,
                "estado": "sin_git",
                "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
            }
        tmp = SKILLS_PATH / f".{name}_download"
        if tmp.exists():
            _rmtree_robust(tmp)
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", source, str(tmp)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            _rmtree_robust(tmp)
            return {"skill": name, "estado": "clone_fallo", "salida": (proc.stdout + proc.stderr)[:400]}
        if dest.exists():
            _rmtree_robust(dest)
        shutil.move(str(tmp), str(dest))
        return {"skill": name, "estado": "actualizada", "origen": source, "path": str(dest)}
    if source and Path(source).is_dir():
        if dest.exists():
            _rmtree_robust(dest)
        shutil.copytree(Path(source), dest)
        return {"skill": name, "estado": "actualizada", "origen": source, "path": str(dest)}
    return {"skill": name, "estado": "sin_origen", "path": str(dest)}


def list_skills(config: AtlasConfig) -> dict[str, Any]:
    return config.list_skills()


def remove_skill(name: str, yes: bool = False) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.unregister_skill(name):
        return {"skill": name, "estado": "no_registrado"}
    return {"skill": name, "estado": "desregistrado"}


def add_spatial_db(name: str, path: str) -> dict[str, Any]:
    target = Path(path)
    if not target.is_absolute():
        target = (REPO_ROOT / target).resolve()
    if not target.is_file():
        return {"db": name, "estado": "no_encontrado", "path": str(target)}
    config = AtlasConfig()
    config.add_spatial_db(sanitize_name(name), path=str(target))
    return {"db": name, "estado": "registrada", "path": str(target)}


def list_spatial_dbs(config: AtlasConfig) -> dict[str, Any]:
    return config.list_spatial_dbs()


def remove_spatial_db(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_spatial_db(name):
        return {"db": name, "estado": "no_registrada"}
    return {"db": name, "estado": "eliminada"}


def add_postgis_conn(
    name: str,
    *,
    host: str = "localhost",
    port: int = 5432,
    user: str = "postgres",
    password: str = "",
    dbname: str = "postgis_db",
) -> dict[str, Any]:
    config = AtlasConfig()
    slug = sanitize_name(name)
    config.add_postgis_conn(
        slug,
        host=host or "localhost",
        port=int(port or 5432),
        user=user or "postgres",
        password=password or "",
        dbname=dbname or "postgis_db",
    )
    return {
        "conn": slug,
        "estado": "registrada",
        "host": host or "localhost",
        "port": int(port or 5432),
        "user": user or "postgres",
        "dbname": dbname or "postgis_db",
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
                  origen: str | None = None) -> dict[str, Any]:
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import add_workspace as _add, get_catalog

    if origen is None:
        origen = "creado" if create else "mapeado"
    try:
        rep = _add(name, path, create=create, origen=origen)
    except FileNotFoundError as exc:
        return {"workspace": name, "estado": "no_encontrado", "ruta": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "sin_nombre", "detalle": str(exc)}
    try:
        catalog = get_catalog(name).get("catalog", {})
        proj = projects.register(name, rep["path"], catalog, scanned_at=rep.get("scanned_at", ""))
        rep["project"] = proj
    except Exception as exc:  # noqa: BLE001
        rep["project_error"] = str(exc)
    return rep


def rescan_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import get_catalog, refresh_workspace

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
    (`atlas-ai workspace put`); la WebUI hace lo mismo desde /api/upload."""
    from atlas_ai.gateway.workspace import EXCLUDED_DIRS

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
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            copied.append(dest)

    rescan = rescan_workspace(workspace)
    ingested: list[dict[str, Any]] = []
    if ingest:
        from atlas_ai.tools.ingest import ingest_many, is_ingestible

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
    .atlas/ATLAS.md si existe (mantiene el catálogo)."""
    from atlas_ai.tools import projects

    config = AtlasConfig()
    if not config.rename_workspace(old, new):
        return {"workspace": old, "estado": "no_registrado"}
    entry = config.list_workspaces().get(new) or {}
    path = entry.get("path", "")
    if path:
        md = Path(path).resolve() / projects.ATLAS_DIR / projects.ATLAS_MD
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
    from atlas_ai.tools import projects
    from atlas_ai.gateway.workspace import remove_workspace as _remove

    if not _remove(name):
        return {"workspace": name, "estado": "no_registrado"}
    projects.remove(name)
    return {"workspace": name, "estado": "eliminado"}