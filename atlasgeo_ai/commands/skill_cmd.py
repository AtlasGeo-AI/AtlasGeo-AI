# ==============================================================================
# SCRIPT_ID: commands_skill_cmd
# DESCRIPTION: Comandos CLI de skills (FASE 3). Subcomandos de `atlasgeo skill`:
#   add <url-git|ruta-local> -> registra/copia archivos .md o carpetas de
#                               prompts en ~/.atlasgeo/skills/.
#   list                     -> muestra skills de fábrica y personalizadas.
#   remove <nombre>          -> elimina la skill del perfil de usuario.
#   update <nombre>          -> sincroniza/actualiza la skill.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.resources, paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai.paths import builtin_skills_dir, user_skills_dir
from atlasgeo_ai.tools import resources
from atlasgeo_ai.tools.config_store import AtlasConfig

try:  # rich es opcional (fallback a texto plano)
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text

    _HAS_RICH = True
except Exception:  # noqa: BLE001
    _HAS_RICH = False


def _table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    if _HAS_RICH:
        table = Table(title=Text(title), title_justify="left")
        for col in columns:
            table.add_column(col)
        for row in rows:
            # Text(...) evita que Rich interprete "[...]" de rutas/alias como markup
            # (un "[/x]" suelto lanza MarkupError y tumbaba el comando).
            table.add_row(*(Text(str(cell)) for cell in row))
        Console().print(table)
    else:
        print(title)
        print("  " + " | ".join(columns))
        for row in rows:
            print("  " + " | ".join(row))
    print()


def _builtin_skills() -> list[str]:
    root = builtin_skills_dir()
    if not root.exists():
        return []
    return sorted(child.name for child in root.iterdir() if child.is_dir())


def _user_skills() -> dict[str, dict[str, str]]:
    return AtlasConfig().list_skills()


def cmd_add(args) -> None:
    src = args.source.strip()
    if src.startswith(("http://", "https://")):
        rep = resources.add_skill_git(src, yes=args.yes, allow_risky=bool(getattr(args, 'allow_risky', False)))
        if rep.get('estado') in ('bloqueada', 'rechazada_riesgo'):
            for line in rep.get('revision_lines', []):
                print(line)
            why = 'no es una skill válida' if rep['estado'] == 'bloqueada' else 'hallazgos sospechosos: usa --allow-risky si confías en el origen'
            print(f"Skill '{rep['skill']}': NO instalada ({why})")
            print()
            return
        if rep.get("estado") == "sin_git":
            print(f"Skill '{rep.get('skill', '')}': {rep.get('salida', 'Git no está instalado. Instale Git para esta operación.')}")
        elif rep.get("estado") == "clone_fallo":
            print(f"Skill '{rep['skill']}': clonado FALLÓ -> {rep.get('salida', '')[:300]}")
        else:
            print(f"Skill '{rep['skill']}' clonada -> {rep['path']}")
    else:
        rep = resources.add_skill(src, yes=args.yes)
        if "error" in rep:
            print(f"Skill: {rep['error']} ({rep.get('sugerencia', '')})")
        else:
            print(f"Skill '{rep.get('skill')}' {rep.get('estado')} -> {rep.get('path', '')}")
    print()


def cmd_list(_args) -> None:
    rows: list[list[str]] = []
    for name in _builtin_skills():
        rows.append([name, "fabrica", "builtin_skills/" + name, "-"])
    for name, info in sorted(_user_skills().items()):
        active = "si" if info.get("active") else "no"
        rows.append([name, "personalizada", info.get("path", ""), active])
    _table("Skills (de fábrica + personalizadas)", ["nombre", "tipo", "ruta", "activo"], rows)


def cmd_remove(args) -> None:
    rep = resources.remove_skill(args.name, yes=True)
    if rep.get("estado") == "no_registrado":
        print(f"Skill '{args.name}': no registrada")
    else:
        base = user_skills_dir().resolve()
        dest = (user_skills_dir() / args.name).resolve()
        # Defensa en profundidad: ".."/"" o rutas absolutas no deben sacar el
        # borrado de ~/.atlasgeo/skills (ni vaciar la carpeta de skills entera).
        if dest != base and dest.is_relative_to(base) and dest.exists():
            import shutil

            shutil.rmtree(dest, ignore_errors=True)
        print(f"Skill '{rep['skill']}': {rep['estado']}")
    print()


def cmd_update(args) -> None:
    rep = resources.update_skill(args.name, yes=True)
    if rep.get("estado") == "no_registrado":
        print(f"Skill '{args.name}': no registrada")
    elif rep.get("estado") == "sin_git":
        print(f"Skill '{args.name}': {rep.get('salida', 'Git no está instalado. Instale Git para esta operación.')}")
    elif rep.get("estado") == "clone_fallo":
        print(f"Skill '{args.name}': actualización FALLÓ -> {rep.get('salida', '')[:300]}")
    elif rep.get("estado") == "sin_origen":
        print(f"Skill '{args.name}': sin origen registrado para sincronizar")
    else:
        print(f"Skill '{rep['skill']}': {rep['estado']} -> {rep['path']}")
    print()


__all__ = ["cmd_add", "cmd_list", "cmd_remove", "cmd_update"]


# --------------------------------------------------------- skills con respaldo


def cmd_validate(args) -> None:
    """`atlasgeo skill validate [ruta]`: comprueba fuentes, fechas y cifras citadas de las skills de fabrica."""
    from atlasgeo_ai.tools import skill_kb

    root = Path(getattr(args, "path", None) or builtin_skills_dir())
    files = skill_kb.iter_skill_files(root)
    if not files:
        print(f"Sin skills con formato de respaldo en {root}")
        return
    issues = skill_kb.validate_dir(root)
    errors = [i for i in issues if i.level == "error"]
    for i in issues:
        print(f"  {i}")
    print(f"{len(files)} skill(s): {len(errors)} error(es), {len(issues) - len(errors)} aviso(s)")
    if errors:
        raise SystemExit(1)


def cmd_sync_brain(args) -> None:
    """`atlasgeo skill sync-brain`: sube las skills validas al cerebro (capa BASE, desde un checkout del repo)."""
    from atlasgeo_ai.tools import skill_kb

    rep = skill_kb.sync_to_brain(builtin_skills_dir())
    for name in rep["synced"]:
        print(f"  + {name}")
    for s in rep["skipped"]:
        print(f"  - {s['file']}: NO sincronizada")
        for e in s["errors"]:
            print(f"      {e}")
    print(f"{len(rep['synced'])} sincronizada(s), {len(rep['skipped'])} omitida(s)")
