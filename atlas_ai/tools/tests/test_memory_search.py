# ==============================================================================
# SCRIPT_ID: tools_memory_search_tests
# DESCRIPTION: Tests de search_memory contra el cerebro BASE REAL del repo (grafo
#   en atlas_ai/brain_base/, solo lectura, no escribe nada) y casos de robustez
#   (fuente inexistente, query vacia, limite). Sin LLM. La memoria vive en el
#   cerebro (grafo), no en notas de Obsidian: el test usa la misma ruta que la
#   tool `search_memory` del gateway (atlas_ai.brain.hooks.search_memory_sync).
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de search_memory sobre el cerebro"}
# DEPENDENCIES: [pytest, brain.hooks]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.brain.hooks import search_memory_sync  # noqa: E402


def test_search_memory_encuentra_leccion_real_del_cerebro_base():
    # La leccion 'multiplataforma_auditoria' vive como nodo del grafo BASE versionado (busqueda solo lectura).
    resultados = search_memory_sync("multiplataforma", sources=["memoria"], limit=10)

    assert resultados, "se esperaba al menos un resultado en el cerebro BASE"
    ids = [r["id"] for r in resultados]
    assert any("multiplataforma_auditoria" in i for i in ids)

    top = resultados[0]
    assert top["score"] > 0
    assert len(top["snippet"]) <= 200
    assert all(resultados[i]["score"] >= resultados[i + 1]["score"] for i in range(len(resultados) - 1))


def test_search_memory_fuente_inexistente_no_lanza():
    # "learning" puede no existir nunca en este entorno (no versionado): no debe fallar.
    resultados = search_memory_sync("multiplataforma", sources=["learning"], limit=5)
    assert isinstance(resultados, list)


def test_search_memory_query_vacia_devuelve_lista_vacia():
    assert search_memory_sync("   ", limit=5) == []


def test_search_memory_respeta_limit():
    resultados = search_memory_sync("skill", sources=["memoria", "docs"], limit=2)
    assert len(resultados) <= 2
