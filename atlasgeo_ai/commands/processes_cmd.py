"""Comandos `atlasgeo gateway running|cancel|kill`: destrabar llamadas que quedaron "en ejecucion" y cerrar el
programa asociado. Los mismos servicios que la vista Workflow de la WebUI (`tools/process_control`)."""

from __future__ import annotations

from atlasgeo_ai.core import ux
from atlasgeo_ai.tools import process_control


def cmd_running(args) -> None:
    """Llamadas a tools que el gateway tiene en ejecucion (con su id, para `gateway cancel`)."""
    from atlasgeo_ai.tools.gateway_activity import gateway_activity

    live = gateway_activity().get("running") or []
    if not live:
        print("No hay llamadas en ejecucion.")
        return
    for r in live:
        print(f"  {r.get('call_id') or '-':<14} {r.get('server') or '?':<14} {r.get('tool') or '?':<28} "
              f"{r.get('elapsed_s', 0):>7.0f} s")


def cmd_cancel(args) -> None:
    """Descarta de la vista una llamada pegada, las de un servidor o todas. No toca el proceso real."""
    res = process_control.cancel_running(call_id=args.call_id or None, server=args.server or None)
    print(f"Descartadas: {res['cancelled']}")


def cmd_kill(args) -> None:
    """Cierra el programa (con sus hijos). Por defecto solo lo que abrio AtlasGeo; `--todas` tambien los del usuario."""
    target = "TODAS las instancias de" if args.todas else "lo que AtlasGeo abrio de"
    if not args.yes and not ux.confirm(f"Cerrar {target} {args.programa}? Se pierde lo que no este guardado."):
        print("Cancelado.")
        return
    res = process_control.kill_software(args.programa, force_all=args.todas)
    if "error" in res:
        raise SystemExit(f"Error: {res['error']}")
    if res.get("requires_confirmation"):
        print(res["message"].replace("force_all=true", "--todas"))
        for exe, pids in (res.get("running") or {}).items():
            print(f"  {exe}: PID {', '.join(map(str, pids))}")
        return
    process_control.cancel_running(server=res["software"])
    for label, key in (("cerrados", "killed"), ("no estaban abiertos", "not_running"), ("sin permiso", "denied"),
                       ("fallaron", "failed")):
        if res.get(key):
            print(f"  {label}: {', '.join(res[key])}")
