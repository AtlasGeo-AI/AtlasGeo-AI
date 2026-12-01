# ==============================================================================
# SCRIPT_ID: commands_tools_cmd
# DESCRIPTION: Comandos CLI de las tools reutilizables del toolbox AtlasGeo-AI de cada programa (`atlasgeo tools
#   list|show|remove`). Crear una tool lo hace el LLM con validate_script(save=true): aqui solo se consultan y se
#   quitan (el codigo de la tool quitada queda archivado en _versions/).
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "tools, ficha o resultado de quitarla"}
# DEPENDENCIES: [tools.tool_registry]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations


def tools_list(args) -> None:
    from atlasgeo_ai.tools import tool_registry
    from atlasgeo_ai.views.cli import ux

    cards = tool_registry.iter_tools(args.server)
    if not cards:
        print(ux.dim("  (sin tools: se crean desde el chat cuando un proceso se va a repetir)"))
        return
    for card in sorted(cards, key=lambda c: (c.get("server") or "", c.get("group") or "", c["tool_id"])):
        print(f"  {card['tool_id']} [{_place(card)}]  {card.get('display_name', '')}")
        print(ux.dim(f"      {card.get('description', '')}"))


def _place(card: dict) -> str:
    """Programa y grupo de la tool dentro de su caja AtlasGeo-AI (p. ej. arcgispro > Hidrologia)."""
    return f"{card.get('server')} > {card['group']}" if card.get("group") else str(card.get("server"))


def tools_show(args) -> None:
    from atlasgeo_ai.tools import tool_registry
    from atlasgeo_ai.views.cli import ux

    card = tool_registry.find(args.nombre, args.server)
    if card is None:
        raise SystemExit(ux.err(f"No existe la tool '{args.nombre}' (atlasgeo tools list)."))
    print(f"  {card['tool_id']} [{_place(card)}]  {card.get('display_name', '')}")
    print(f"  {card.get('description', '')}")
    print(f"  Ejecutar: {card.get('run_with', '')}")
    print("  Parametros:")
    for param in card.get("parameters", []):
        optional = " (opcional)" if param.get("optional") else ""
        print(f"    {param['name']}: {param.get('description', '')} [{param.get('type', '')}]{optional}")
    print(ux.dim(f"  Archivo: {card['path']}"))


def tools_remove(args) -> None:
    from atlasgeo_ai.tools import tool_registry
    from atlasgeo_ai.views.cli import ux

    card = tool_registry.find(args.nombre, args.server)
    if card is None:
        raise SystemExit(ux.err(f"No existe la tool '{args.nombre}' (atlasgeo tools list)."))
    if not args.yes and not ux.confirm(f"Quitar {card['tool_id']} del toolbox AtlasGeo-AI?"):
        print(ux.dim("  Cancelado."))
        return
    res = tool_registry.remove(card["tool_id"], card.get("server"))
    print(ux.ok(f"  Quitada {res['removed']}; su codigo quedo archivado en {res['archived']}"))
