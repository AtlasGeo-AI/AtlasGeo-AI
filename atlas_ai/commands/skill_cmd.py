# ==============================================================================
# SCRIPT_ID: commands_skill_cmd
# DESCRIPTION: Comandos CLI de skills (FASE 3). Subcomandos de `atlas-ai skill`:
#   add <url-git|ruta-local> -> registra/copia archivos .md o carpetas de
#                               prompts en ~/.atlasai/skills/.
#   list                     -> muestra skills de fábrica y personalizadas.
#   remove <nombre>          -> elimina la skill del perfil de usuario.
#   update <nombre>          -> sincroniza/actualiza la skill.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [rich, tools.resources, paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from atlas_ai.paths import builtin_skills_dir, user_skills_dir
from atlas_ai.tools import resources
from atlas_ai.tools.config_store import AtlasConfig

try:  # rich es opcional (fallback a texto plano)
    from rich.console import Console
    from rich.table import Table

    _HAS_RICH = True
except Exception:  # noqa: BLE001
    _HAS_RICH = False


def _table(title: str, columns: list[str], rows: list[list[str]]) -> None:
    if _HAS_RICH:
        table = Table(title=title, title_justify="left")
        for col in columns:
            table.add_column(col)
        for row in rows:
            table.add_row(*row)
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
        rows.append([name, "fabrica", "builtin_skills/" + name])
    for name, info in sorted(_user_skills().items()):
        active = "si" if info.get("active") else "no"
        rows.append([name, "personalizada", info.get("path", ""), active])
    _table("Skills (de fábrica + personalizadas)", ["nombre", "tipo", "ruta", "activo"], rows)


def cmd_remove(args) -> None:
    rep = resources.remove_skill(args.name, yes=True)
    if rep.get("estado") == "no_registrado":
        print(f"Skill '{args.name}': no registrada")
    else:
        dest = user_skills_dir() / args.name
        if dest.exists():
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
