# ==============================================================================
# SCRIPT_ID: gateway_skills_tools_tests
# DESCRIPTION: list_skills/read_skill son tools del gateway (no de un MCP): listan las skills de fabrica y del
#   usuario, leen por ruta o por name, la de fabrica gana ante una ruta repetida y nunca salen de sus carpetas.
# INPUTS: {}
# OUTPUTS: {"asserts": "listado, lectura, prioridad y path traversal"}
# DEPENDENCIES: [pytest, mcp]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from atlasgeo_ai.gateway import local_tools as lt
from atlasgeo_ai.gateway.discovery import discover_skills
from atlasgeo_ai.tools import skills


@pytest.fixture
def skill_dirs(monkeypatch, tmp_path):
    builtin, user = tmp_path / "builtin", tmp_path / "user"
    (builtin / "metodo").mkdir(parents=True)
    (user / "propias").mkdir(parents=True)
    (builtin / "metodo" / "plan.md").write_text("---\nname: gis-plan\n---\nfabrica", encoding="utf-8")
    (builtin / "metodo" / "README.md").write_text("indice", encoding="utf-8")
    (user / "propias" / "nota.md").write_text("del usuario", encoding="utf-8")
    (user / "metodo").mkdir()
    (user / "metodo" / "plan.md").write_text("copia del usuario", encoding="utf-8")
    (tmp_path / "secreto.md").write_text("no", encoding="utf-8")
    monkeypatch.setattr(skills, "builtin_skills_dir", lambda: builtin)
    monkeypatch.setattr(skills, "user_skills_dir", lambda: user)
    return tmp_path


def _call(name: str, args: dict) -> dict:
    tools = lt.build_local_tools(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(), logging.getLogger("t"))
    handler = next(h for tool, h in tools if tool.name == name)
    return asyncio.run(handler(args))


def test_son_tools_del_gateway_con_esquema_estricto():
    tools = {t.name: t for t, _ in lt.build_local_tools(SimpleNamespace(), SimpleNamespace(), SimpleNamespace(),
                                                       logging.getLogger("t"))}
    assert tools["read_skill"].inputSchema["required"] == ["skill_path"]
    assert tools["list_skills"].inputSchema["additionalProperties"] is False


def test_lista_ambos_origenes_sin_readme_y_fabrica_primero(skill_dirs):
    listed = json.loads(_call("list_skills", {})["content"][0]["text"])["skills"]
    assert {(s["path"], s["origen"]) for s in listed} == {("metodo/plan.md", "builtin"), ("propias/nota.md", "user")}
    assert next(s for s in listed if s["path"] == "metodo/plan.md")["name"] == "gis-plan"


def test_lee_por_ruta_y_por_name(skill_dirs):
    by_path = _call("read_skill", {"skill_path": "metodo/plan.md"})
    by_name = _call("read_skill", {"skill_path": "gis-plan"})
    assert not by_path["isError"] and "fabrica" in by_path["content"][0]["text"]
    assert "fabrica" in by_name["content"][0]["text"]
    assert "del usuario" in _call("read_skill", {"skill_path": "propias/nota.md"})["content"][0]["text"]


@pytest.mark.parametrize("bad", ["../secreto.md", "..\\secreto.md", "metodo/../../secreto.md", "metodo/plan", ""])
def test_no_sale_de_las_carpetas_de_skills(skill_dirs, bad):
    assert _call("read_skill", {"skill_path": bad})["isError"]


def test_ruta_absoluta_rechazada(skill_dirs):
    assert _call("read_skill", {"skill_path": str(skill_dirs / "secreto.md")})["isError"]


def test_inventario_de_componentes_reutiliza_el_listado(skill_dirs):
    inventory = discover_skills()
    assert inventory["metodo"]["origen"] == "builtin" and inventory["metodo"]["files"] == ["plan.md"]
    assert inventory["propias"]["files"] == ["nota.md"]
