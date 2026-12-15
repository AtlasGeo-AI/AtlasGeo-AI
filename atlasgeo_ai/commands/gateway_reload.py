"""Recarga en caliente del daemon compartido del gateway, para la CLI y los comandos que cambian su configuracion."""

from __future__ import annotations

from atlasgeo_ai.core import ux


def request_reload() -> dict | None:
    """Pide al daemon compartido la recarga en caliente. None si no hay daemon (o no respondio)."""
    from atlasgeo_ai.gateway import daemon_client

    return daemon_client.request_reload()


def print_reload(resp: dict | None, *, announce_missing: bool = True) -> bool:
    """Imprime el resultado de una recarga; True si el daemon la aplico."""
    if not resp:
        if announce_missing:
            print(ux.warn("No hay daemon compartido vivo: nada que recargar. El próximo arranque del gateway "
                          "(o 'atlasgeo gateway start') ya usará la configuración nueva."))
        return False
    if not resp.get("ok"):
        print(ux.err(resp.get("error") or "El daemon rechazó la recarga."))
        return False
    rep = resp.get("reload") or {}
    parts = []
    for key, label in (("iniciados", "iniciados"), ("reiniciados", "reiniciados"), ("detenidos", "detenidos")):
        if rep.get(key):
            parts.append(f"{label}: {', '.join(rep[key])}")
    print(ux.ok("Gateway recargado" + (" — " + " · ".join(parts) if parts else " — sin cambios en los backends")
                + f" ({len(rep.get('mantenidos') or [])} sin tocar)."))
    for err in rep.get("errores") or []:
        print(ux.err(f"  backend con error: {err}"))
    return True
