# ==============================================================================
# SCRIPT_ID: gateway_main_reload_tests
# DESCRIPTION: Gateway.start_backends / reload (atlasgeo_ai/main.py): un backend que
#   falla al arrancar NO queda "mantenido" (reload lo reintenta), reload
#   compara el ServerSpec completo, arranque en paralelo y shutdown limpio.
#   ManagedProcess/BackendClient se sustituyen por dobles (sin procesos reales).
# INPUTS: {}
# OUTPUTS: {"asserts": "start_backends/reload/shutdown de Gateway"}
# DEPENDENCIES: [pytest, asyncio]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlasgeo_ai import main as gw_main  # noqa: E402
from atlasgeo_ai.gateway import config as gw_config  # noqa: E402
from atlasgeo_ai.gateway.config import ServerSpec  # noqa: E402

FAILING: set[str] = set()
STARTED: list[str] = []


class _FakeMP:
    def __init__(self, spec: ServerSpec, logger) -> None:
        self.spec = spec
        self.stopped = False

    async def start(self) -> None:
        STARTED.append(self.spec.name)

    async def stop(self) -> None:
        self.stopped = True

    async def supervise(self, on_exit=None) -> None:
        await asyncio.sleep(3600)


class _FakeClient:
    def __init__(self, managed: _FakeMP, logger) -> None:
        self.managed = managed
        self.name = managed.spec.name
        self.tools: list = []
        self.connected = False

    async def connect(self) -> None:
        if self.name in FAILING:
            raise RuntimeError("boom")
        self.connected = True

    async def disconnect(self) -> None:
        self.connected = False


def _spec(name: str, arg: str = "a") -> ServerSpec:
    return ServerSpec(name=name, command="python", args=(arg,), cwd=Path("."))


@pytest.fixture()
def gateway(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path))
    FAILING.clear()
    STARTED.clear()
    registry: list[ServerSpec] = [_spec("alfa"), _spec("beta")]
    monkeypatch.setattr(gw_main, "ManagedProcess", _FakeMP)
    monkeypatch.setattr(gw_main, "BackendClient", _FakeClient)
    monkeypatch.setattr(gw_main, "build_local_tools", lambda *a, **k: [])
    monkeypatch.setattr(gw_main, "get_server_registry", lambda: list(registry))
    monkeypatch.setattr(gw_config, "get_server_registry", lambda: list(registry))
    monkeypatch.setattr(gw_config, "repo_root", lambda: tmp_path)   # .env inexistente: sin cambios
    gw = gw_main.Gateway()
    gw._registry = registry  # type: ignore[attr-defined]
    return gw


def test_backend_caido_al_arrancar_no_queda_mantenido_y_reload_lo_reintenta(gateway) -> None:
    async def _run() -> None:
        FAILING.add("beta")
        await gateway.start_backends()
        assert "alfa" in gateway.managed and "beta" not in gateway.managed
        assert "beta" not in gateway.clients and "beta" not in gateway._super_tasks

        FAILING.clear()
        result = await gateway.reload()
        assert result["iniciados"] == ["beta"]
        assert result["mantenidos"] == ["alfa"]
        assert "beta" in gateway.managed
        await gateway.shutdown()

    asyncio.run(_run())


def test_reload_reinicia_solo_si_cambia_el_spec_completo(gateway) -> None:
    async def _run() -> None:
        await gateway.start_backends()
        first = gateway.managed["alfa"]

        again = await gateway.reload()
        assert again["reiniciados"] == [] and gateway.managed["alfa"] is first

        gateway._registry[0] = _spec("alfa", arg="otro")            # cambia args, no .env
        changed = await gateway.reload()
        assert changed["reiniciados"] == ["alfa"]
        assert gateway.managed["alfa"] is not first and first.stopped
        await gateway.shutdown()

    asyncio.run(_run())


def test_reload_concurrente_se_serializa_y_shutdown_limpia(gateway) -> None:
    async def _run() -> None:
        await gateway.start_backends()
        a, b = await asyncio.gather(gateway.reload(), gateway.reload())
        assert a["estado"] == b["estado"] == "ok"
        assert set(gateway.managed) == {"alfa", "beta"}
        await gateway.shutdown()
        assert not gateway.managed and not gateway._super_tasks and not gateway.clients

    asyncio.run(_run())


def test_reload_relanza_backend_con_pid_muerto_y_respeta_restart(gateway) -> None:
    async def _run() -> None:
        await gateway.start_backends()
        first = gateway.managed["alfa"]
        first.running = False                                   # el proceso murio sin que el supervisor lo note
        dead = await gateway.reload()
        assert dead["reiniciados"] == ["alfa"] and gateway.managed["alfa"] is not first

        second = gateway.managed["beta"]
        forced = await gateway.reload(restart=["beta"])         # vivo, pero se fuerza el reinicio
        assert forced["reiniciados"] == ["beta"] and gateway.managed["beta"] is not second
        await gateway.shutdown()

    asyncio.run(_run())
