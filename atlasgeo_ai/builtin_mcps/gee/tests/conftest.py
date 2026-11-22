"""Catalogo de Earth Engine simulado para todos los tests del MCP de GEE (nunca se consulta la red)."""

from __future__ import annotations

import pytest

from atlasgeo_ai.builtin_mcps.gee.tests import stac_fixtures


@pytest.fixture(autouse=True)
def catalog_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLASGEO_HOME", str(tmp_path / "home"))
    return stac_fixtures.install(monkeypatch)
