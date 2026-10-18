# ==============================================================================
# SCRIPT_ID: commands_experts_cmd
# DESCRIPTION: Comandos `atlasgeo experts list|show|install`: plantel de agentes
#   expertos por software/area y generacion de sus definiciones para el cliente.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "tabla / texto / rutas escritas"}
# DEPENDENCIES: [atlasgeo_ai.tools.experts]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.tools import experts


def cmd_list(args) -> None:
    rows = experts.roster()
    for r in rows:
        extra = f" (usa {', '.join(r['exclusivos'])}: una sesión a la vez)" if r["exclusivos"] else ""
        print(f"  {r['id']:<22} {r['estado']:<10} MCP: {', '.join(r['mcps']) or '-':<26} skills: {len(r['skills'])}{extra}")
    print(f"  {experts.COORDINATOR.id:<22} planifica la delegación (no ejecuta)")
    print(f"{len(rows)} expertos + coordinador")


def cmd_show(args) -> None:
    e = experts.get_expert(args.id)
    if e is None:
        ids = ", ".join(x.id for x in (*experts.EXPERTS, experts.COORDINATOR))
        raise SystemExit(f"Experto '{args.id}' no existe. Disponibles: {ids}")
    print(experts.render_claude_agent(e))


def cmd_install(args) -> None:
    only = [s.strip() for s in args.only.split(",")] if getattr(args, "only", None) else None
    files = experts.install(client=args.client, scope=args.scope, only=only)
    for p in files:
        print(f"  + {p}")
    print(f"{len(files)} agente(s) escritos")
    if args.client == "claude":
        print("Reinicia la sesión de Claude Code para que cargue los agentes (se invocan por nombre o por descripción).")
