"""La politica de las tools vive en un solo modulo y los demas la leen de ahi (no se desincronizan)."""

from __future__ import annotations

from atlasgeo_ai.gateway import check_first, lazy_catalog, router, tool_policy, workspace_gate, write_guard


def test_todos_leen_la_misma_politica():
    assert check_first.DISCOVERY_TOOLS is tool_policy.DISCOVERY_TOOLS
    assert check_first.GATED_TOOLS is tool_policy.GATED_TOOLS
    assert workspace_gate.ALLOWED_TOOLS is tool_policy.NO_WORKSPACE_TOOLS
    assert lazy_catalog.DANGEROUS_TOOLS is tool_policy.DANGEROUS_TOOLS
    assert write_guard.PROTECTED_TOOLS is tool_policy.PROTECTED_TOOLS
    assert router._WORKSPACE_TOOLS is tool_policy.SESSION_WORKSPACE_TOOLS


def test_la_busqueda_nativa_abre_la_ventana_para_programar():
    """Las INSTRUCTIONS citan gee_catalog/gee_search/list_tables como busqueda nativa: antes no contaban."""
    assert {"gee_catalog", "gee_search", "list_tables"} <= tool_policy.DISCOVERY_TOOLS

