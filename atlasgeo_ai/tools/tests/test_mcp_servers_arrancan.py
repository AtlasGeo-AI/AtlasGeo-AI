# ==============================================================================
# SCRIPT_ID: mcp_servers_arrancan_tests
# DESCRIPTION: Todo servidor MCP de fabrica debe poder lanzarse por stdio: tiene el bloque
#   `if __name__ == "__main__": mcp.run(...)`. Sin el, el proceso sale al instante y el gateway
#   lo marca "caido" (paso con odm tras una reescritura).
# INPUTS: {}
# OUTPUTS: {"asserts": "bloque main presente"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================
from __future__ import annotations

import ast

import pytest

from atlasgeo_ai.paths import repo_root
from atlasgeo_ai.tools.experts import MCP_SERVERS


@pytest.mark.parametrize("name,rel", sorted(MCP_SERVERS.items()))
def test_servidor_mcp_tiene_bloque_main(name, rel):
    path = repo_root() / "atlasgeo_ai" / "builtin_mcps" / rel
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mains = [n for n in tree.body if isinstance(n, ast.If) and "__main__" in ast.dump(n.test)]
    assert mains, f"{name}: falta el bloque __main__ (el servidor no arrancaria)"
    assert "run" in ast.dump(mains[0]), f"{name}: el bloque __main__ no llama a mcp.run"
