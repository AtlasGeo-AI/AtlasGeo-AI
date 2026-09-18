# ==============================================================================
# SCRIPT_ID: tools_memory_search_tests
# DESCRIPTION: Tests de search_memory (Fase 8.2): busqueda lexica multi-fuente
#   contra el cerebro BASE real del repo (solo lectura, no escribe nada) y
#   casos de robustez (fuente inexistente, query vacia, limite). Sin LLM.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de search_memory"}
# DEPENDENCIES: [pytest, tools.memory_search]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.tools.memory_search import search_memory  # noqa: E402


def test_search_memory_encuentra_nota_real_del_repo():
    # obsidian/AtlasAI/Memoria/multiplataforma_auditoria.md existe en el repo:
    # busqueda de solo lectura contra el cerebro BASE real (no se modifica nada).
    resultados = asyncio.run(search_memory("multiplataforma", sources=["memoria"], limit=10))

    assert resultados, "se esperaba al menos un resultado en Memoria/"
    rutas = [r["path"] for r in resultados]
    assert any("multiplataforma_auditoria" in p for p in rutas)

    top = resultados[0]
    assert top["source"] == "memoria"
    assert top["score"] > 0
    assert len(top["snippet"]) <= 201  # 200 chars + posible "…"
    assert all(resultados[i]["score"] >= resultados[i + 1]["score"] for i in range(len(resultados) - 1))


def test_search_memory_fuente_inexistente_no_lanza():
    # "learning" puede no existir nunca en este entorno (no versionado): no debe fallar.
    resultados = asyncio.run(search_memory("multiplataforma", sources=["learning"], limit=5))
    assert isinstance(resultados, list)


def test_search_memory_query_vacia_devuelve_lista_vacia():
    assert asyncio.run(search_memory("   ", limit=5)) == []


def test_search_memory_respeta_limit():
    resultados = asyncio.run(search_memory("de", sources=["memoria", "docs"], limit=2))
    assert len(resultados) <= 2
