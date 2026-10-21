"""`atlasgeo setup --remove --all` quita atlasgeo-gateway de todos los clientes LLM."""
import argparse

from atlasgeo_ai.tools import clients
from atlasgeo_ai.views.cli import handlers


def test_remove_all_recorre_todos_los_clientes(monkeypatch, capsys):
    vistos: list[str] = []

    def fake_remove(client, target=None):
        vistos.append(client)
        return {"estado": "eliminado", "path": f"/cfg/{client}.json"}

    monkeypatch.setattr(clients, "remove_client_config", fake_remove)
    args = argparse.Namespace(action=None, remove=True, all=True, client=None, target=None)
    handlers._cmd_setup(args)
    assert sorted(vistos) == sorted(clients.CLIENTS)


def test_remove_sin_cliente_ni_all_pide_indicarlo(monkeypatch, capsys):
    monkeypatch.setattr(clients, "remove_client_config", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    args = argparse.Namespace(action=None, remove=True, all=False, client=None, target=None)
    handlers._cmd_setup(args)
    assert "--all" in capsys.readouterr().out
