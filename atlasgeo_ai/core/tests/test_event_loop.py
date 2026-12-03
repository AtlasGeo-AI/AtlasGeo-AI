"""El bucle de AtlasGeo calla solo el corte inocuo de Windows al cerrar una conexion; lo demas se sigue informando."""
from __future__ import annotations

import sys

import pytest

from atlasgeo_ai.core import event_loop

RESET = {"message": "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)",
         "exception": ConnectionResetError(10054, "reset")}


@pytest.mark.parametrize("platform,context,quiet", [
    ("win32", RESET, True),
    ("linux", RESET, False),                                                   # fuera de Windows no se toca nada
    ("win32", {**RESET, "exception": ValueError("otro")}, False),
    ("win32", {"message": "Task exception was never retrieved", "exception": ConnectionResetError()}, False),
])
def test_solo_el_corte_al_cerrar_en_windows(monkeypatch, platform, context, quiet):
    monkeypatch.setattr(sys, "platform", platform)
    assert event_loop.is_peer_reset_on_close(context) is quiet


def test_el_bucle_lleva_el_filtro_y_deja_pasar_lo_demas(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    loop = event_loop.new_event_loop()
    seen = []
    monkeypatch.setattr(loop, "default_exception_handler", seen.append)
    try:
        loop.call_exception_handler(RESET)
        loop.call_exception_handler({"message": "otro", "exception": ValueError("x")})
    finally:
        loop.close()
    assert [c["message"] for c in seen] == ["otro"]
