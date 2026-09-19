"""Aislamiento global de tests: el registro de workspaces nunca debe apuntar al perfil real."""

import pytest


@pytest.fixture(autouse=True)
def _aislar_registro_de_workspaces(tmp_path_factory, monkeypatch):
    from atlas_ai.tools import config_store

    reg = tmp_path_factory.mktemp("ws_registry") / "workspaces.json"
    monkeypatch.setattr(config_store, "WORKSPACES_PATH", reg)
