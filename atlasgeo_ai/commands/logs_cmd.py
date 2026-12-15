"""`atlasgeo gateway logs`: el registro centralizado (system, gateway y cada servidor), como la consola de la WebUI."""

from __future__ import annotations

import time

from atlasgeo_ai.core import log_view, ux

_COLOR = {"err": ux.r, "warn": ux.y}


def _print_row(row: dict[str, str]) -> None:
    text = f"{row['ts'] or '--:--:--'} {row['src']:<12} {row['text']}"
    print(_COLOR.get(row["level"], str)(text))


def cmd_logs(args) -> None:
    """Ultimas lineas de todos los logs del perfil; con --follow sigue mostrando las nuevas hasta Ctrl+C."""
    ux.enable_ansi()
    follower = log_view.LogFollower() if args.follow else None
    for row in log_view.recent_rows(args.lines, source=args.server):
        _print_row(row)
    if follower is None:
        return
    try:
        while True:
            time.sleep(log_view.FOLLOW_POLL_S)
            for row in follower.poll():
                if not args.server or row["src"] == args.server:
                    _print_row(row)
    except KeyboardInterrupt:
        print()
