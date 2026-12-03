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
        raise SystemExit(f"No existe la tool '{args.nombre}' (atlasgeo tools list).")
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
        raise SystemExit(f"No existe la tool '{args.nombre}' (atlasgeo tools list).")
    if not args.yes and not ux.confirm(f"Quitar {card['tool_id']} del toolbox AtlasGeo-AI?"):
        print(ux.dim("  Cancelado."))
        return
    res = tool_registry.remove(card["tool_id"], card.get("server"))
    print(ux.ok(f"  Quitada {res['removed']}; su codigo quedo archivado en {res['archived']}"))


def tools_import(args) -> None:
    """Importa una tool a la caja AtlasGeo-AI de su programa: el gateway la prueba con --test y solo la guarda si
    funciona (mismo guardado que cuando la crea el LLM)."""
    import asyncio
    import json

    from atlasgeo_ai.tools import tool_import
    from atlasgeo_ai.views.cli import ux

    info = tool_import.prepare(args.archivo, args.server)
    test, test_problem = tool_import.parse_test_parameters(args.test)
    problem = info.get("error") or test_problem
    if problem:
        raise SystemExit(problem)

    print(f"  Tool: {info['name']}  [{info['server']}]")
    print(f"  Clases: {', '.join(info['classes']) or '-'}   Lineas: {info['lines']}")
    print(f"  Importa: {', '.join(info['imports']) or '-'}")
    print(f"  Datos de prueba: {test or '-'}")
    print(ux.dim(f"  {tool_import.TRUST_NOTICE}"))
    if not args.yes and not ux.confirm("Probarla y guardarla en la caja AtlasGeo-AI?"):
        print(ux.dim("  Cancelado."))
        return
    print(ux.dim("  Probando la tool en su programa (puede tardar)..."))
    res = asyncio.run(tool_import.request_import(info["name"], info["code"], info["server"], test, args.overwrite))
    if res is None:
        raise SystemExit(tool_import.NO_GATEWAY)
    if not res.get("saved"):
        raise SystemExit(f"No se guardo: {res.get('error') or res}")
    card = res.get("card") or {}
    print(ux.ok(f"  Guardada {res.get('tool_id')} [{_place(card)}]"))
    print(f"  Prueba: {json.dumps(res.get('test_result'), ensure_ascii=False, default=str)[:600]}")
    print(f"  Ejecutar: {card.get('run_with', '')}")
    if res.get("rustgis_notice"):
        print(ux.dim(f"  {res['rustgis_notice']}"))


def tools_natives(args) -> None:
    from atlasgeo_ai.tools import native_registry
    from atlasgeo_ai.views.cli import ux

    if args.quitar:
        if not args.server:
            raise SystemExit("Indica el programa con --server (p. ej. --server qgis).")
        if not native_registry.remove(args.server, args.quitar):
            raise SystemExit(f"'{args.quitar}' no esta en los nativos de {args.server} (atlasgeo tools nativos).")
        print(ux.ok(f"  Quitado {args.quitar} ({args.server})"))
        return
    rows = native_registry.listing(args.server)
    if not rows:
        print(ux.dim("  (ninguno: se anotan solos cuando un algoritmo nativo funciona)"))
        return
    for row in rows:
        where = ux.ok("en el cerebro") if row["en_cerebro"] else ux.dim("anotado")
        print(f"  {row['server']:<10} {ux.bold(row['ref'])}  {where}  {ux.dim('ultimo uso ' + row.get('last', '-'))}")
        print(ux.dim(f"      {row.get('run_with', '')}"))
