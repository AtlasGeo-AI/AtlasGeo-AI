"""Perfil aislado y dobles de Google para los tests de Colab (nunca se usa la red ni el almacen de credenciales)."""

from __future__ import annotations

from typing import Any

import pytest

from atlasgeo_ai.builtin_mcps.colab.engine import auth, runtimes, session
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, user: str) -> str | None:
        return self.store.get((service, user))

    def set_password(self, service: str, user: str, value: str) -> None:
        self.store[(service, user)] = value

    def delete_password(self, service: str, user: str) -> None:
        self.store.pop((service, user))


class FakeRuntimes:
    """API de runtimes en memoria."""

    def __init__(self) -> None:
        self.machines: dict[str, dict[str, Any]] = {}
        self.created: list[str] = []
        self.deleted: list[str] = []
        self.token_counter = 0
        self.expire = "2999-01-01T00:00:00.000000000Z"

    def _info(self) -> dict[str, Any]:
        self.token_counter += 1
        return {"url": "https://vm.example", "token": f"tok{self.token_counter}", "expireTime": self.expire}

    def create(self, accelerator: str = "CPU", wait_s: float = 0) -> dict[str, Any]:
        name = f"runtimes/r{len(self.created) + 1}"
        self.created.append(accelerator)
        self.machines[name] = {"name": name, "runtimeSpec": runtimes.spec_for(accelerator), "connectionInfo": self._info()}
        return self.machines[name]

    def list(self) -> list[dict[str, Any]]:
        return list(self.machines.values())

    def get(self, name: str) -> dict[str, Any]:
        if name not in self.machines:
            raise ColabError("Google respondio 404: not found")
        self.machines[name]["connectionInfo"] = self._info()
        return self.machines[name]

    def delete(self, name: str) -> None:
        if name not in self.machines:
            raise ColabError("Google respondio 404: not found")
        self.deleted.append(name)
        del self.machines[name]


class FakeKernel:
    """Kernel que responde segun el codigo: el bootstrap y Earth Engine no imprimen nada."""

    instances: list["FakeKernel"] = []

    def __init__(self, url: str, token: str, kernel_id: str | None = None) -> None:
        self.url, self.token, self.kernel_id = url.rstrip("/"), token, kernel_id
        self.executed: list[str] = []
        self.interrupted = self.restarted = False
        FakeKernel.instances.append(self)

    def connect(self) -> str:
        self.kernel_id = self.kernel_id or "k1"
        return self.kernel_id

    def execute(self, code: str, on_output=None, idle_timeout=None) -> list[dict[str, Any]]:
        self.executed.append(code)
        if "raise" in code:
            outs = [{"output_type": "error", "ename": "ValueError", "evalue": "malo", "traceback": ["\x1b[31mTraceback\x1b[0m"]}]
        elif "print" in code:
            outs = [{"output_type": "stream", "name": "stdout", "text": "hola\n"},
                    {"output_type": "stream", "name": "stdout", "text": "mundo\n"}]
        else:
            outs = []
        for out in outs:
            if on_output:
                on_output(out)
        return outs

    def interrupt(self) -> None:
        self.interrupted = True

    def restart(self) -> None:
        self.restarted = True

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def colab_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "perfil"))
    monkeypatch.setenv("ATLASGEO_GEE_PROJECT", "mi-proyecto-1")
    keyring = FakeKeyring()
    monkeypatch.setattr(auth, "_keyring", lambda: keyring)
    FakeKernel.instances = []
    return tmp_path / "perfil"


@pytest.fixture
def fake_runtimes(monkeypatch) -> FakeRuntimes:
    fake = FakeRuntimes()
    monkeypatch.setattr(session.ColabSession, "_runtimes", lambda self: fake)
    return fake


@pytest.fixture
def clock():
    class Clock:
        now = 1_000_000.0

        def __call__(self) -> float:
            return self.now

    return Clock()


@pytest.fixture
def colab(fake_runtimes, clock) -> session.ColabSession:
    return session.ColabSession(http_session=lambda: None, kernel_factory=FakeKernel, ee_token=lambda: None, clock=clock)
