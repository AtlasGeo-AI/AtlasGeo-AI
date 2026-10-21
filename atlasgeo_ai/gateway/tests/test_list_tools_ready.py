"""list_tools espera al arranque de los backends y el Router avisa cuando el catalogo cambia."""
import asyncio
import logging

from atlasgeo_ai.gateway.router import Router


def test_wait_backends_ready_espera_y_notifica() -> None:
    async def run() -> tuple[bool, bool, int]:
        router = Router(logging.getLogger("t"))
        avisos: list[int] = []
        router._on_change.append(lambda: avisos.append(1))
        router.expect_backends()
        timeout_antes = await router.wait_backends_ready(0.05)
        asyncio.get_running_loop().call_later(0.05, router.mark_backends_ready)
        listo = await router.wait_backends_ready(2.0)
        return timeout_antes, listo, len(avisos)

    timeout_antes, listo, avisos = asyncio.run(run())
    assert timeout_antes is False and listo is True and avisos == 1
