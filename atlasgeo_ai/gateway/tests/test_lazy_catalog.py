import asyncio
import json
from types import SimpleNamespace

import pytest

from atlasgeo_ai.gateway import lazy_catalog as lc


def _tool(name):
    return SimpleNamespace(name=name, description=f"desc {name}", inputSchema={"type": "object"})


class _Router:
    def __init__(self):
        self.routes = {"run_processing": "qgis", "execute_code": "qgis", "gee_composite": "gee", "ping": "qgis"}
        self._schemas = {n: _tool(n) for n in self.routes}
        self.called = []

    async def call_tool(self, name, arguments):
        self.called.append((name, arguments))
        return {"isError": False, "content": [{"type": "text", "text": "ok"}]}


def _run(coro):
    return asyncio.run(coro)


def _payload(result):
    return json.loads(result["content"][0]["text"])


def test_lazy_es_el_defecto(monkeypatch):
    monkeypatch.delenv("ATLASGEO_TOOL_EXPOSURE", raising=False)
    assert lc.is_lazy()


@pytest.mark.parametrize("value", ["full", "ALL", "0", "off"])
def test_full_devuelve_todo(monkeypatch, value):
    monkeypatch.setenv("ATLASGEO_TOOL_EXPOSURE", value)
    tools = [_tool("run_processing"), _tool("gee_composite")]
    assert lc.filter_visible(tools) == tools


def test_lazy_filtra_pero_deja_peligrosas_y_meta(monkeypatch):
    monkeypatch.setenv("ATLASGEO_TOOL_EXPOSURE", "lazy")
    names = ["run_processing", "gee_composite", "execute_code", "delete_file", "atlas_call", "find_tool_for_task"]
    visibles = {t.name for t in lc.filter_visible([_tool(n) for n in names])}
    assert visibles == {"execute_code", "delete_file", "atlas_call", "find_tool_for_task"}


def test_peligrosas_y_meta_estan_visibles():
    assert lc.DANGEROUS_TOOLS <= lc.VISIBLE_IN_LAZY
    assert lc.META_TOOLS <= lc.VISIBLE_IN_LAZY
    assert not (lc.DANGEROUS_TOOLS & lc.META_TOOLS)


def test_call_ejecuta_via_router():
    r = _Router()
    out = _run(lc.handle_call(r, {"name": "run_processing", "arguments": {"algorithm": "native:buffer"}}))
    assert out["isError"] is False
    assert r.called == [("run_processing", {"algorithm": "native:buffer"})]


@pytest.mark.parametrize("name", sorted(lc.DANGEROUS_TOOLS | lc.META_TOOLS))
def test_call_rechaza_peligrosas_y_meta(name):
    r = _Router()
    out = _run(lc.handle_call(r, {"name": name, "arguments": {}}))
    assert out["isError"] is True
    assert r.called == []


def test_call_desconocida_y_argumentos_invalidos():
    r = _Router()
    assert _run(lc.handle_call(r, {"name": "no_existe"}))["isError"]
    assert _run(lc.handle_call(r, {"name": "ping", "arguments": "x"}))["isError"]
    assert _run(lc.handle_call(r, {}))["isError"]
    assert r.called == []


def test_describe_por_nombre_servidor_y_faltante():
    r = _Router()
    one = _payload(_run(lc.handle_describe(r, {"name": "ping"})))
    assert [t["name"] for t in one["tools"]] == ["ping"]
    srv = _payload(_run(lc.handle_describe(r, {"server": "gee"})))
    assert [t["name"] for t in srv["tools"]] == ["gee_composite"]
    miss = _run(lc.handle_describe(r, {"name": "nada"}))
    assert miss["isError"] and _payload(miss)["no_encontradas"] == ["nada"]


def test_servers_agrupa_por_servidor():
    rows = {s["server"]: s["tools"] for s in lc.servers_summary(_Router())["servers"]}
    assert rows == {"qgis": 3, "gee": 1}
