# ==============================================================================
# SCRIPT_ID: tools_experts_tests
# DESCRIPTION: Tests de los agentes expertos: herramientas reales de cada MCP
#   (AST), agentes generados validos, estado por licencia y uso por experto.
# INPUTS: {}
# OUTPUTS: {"asserts": "perfiles, generacion, estado, metricas"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re

from atlasgeo_ai.paths import builtin_skills_dir
from atlasgeo_ai.tools import experts, skill_kb


def test_tool_names_lee_las_tools_reales_de_cada_mcp():
    assert {"las_info", "classify_ground", "generate_dem"} <= set(experts.tool_names("lidar"))
    assert {"run_envi_task", "run_idl_code", "envi_open_session"} <= set(experts.tool_names("envi"))
    assert {"run_processing", "get_project_context"} <= set(experts.tool_names("qgis"))
    assert {"execute_read_query", "execute_write_query"} <= set(experts.tool_names("postgis"))
    assert experts.tool_names("no_existe") == []


def test_cada_experto_tiene_tools_y_skills_existentes():
    names = {skill_kb.parse_skill(p).meta["name"] for p in skill_kb.iter_skill_files(builtin_skills_dir())}
    for e in experts.EXPERTS:
        assert set(e.skills) <= names, f"{e.id}: skill inexistente {set(e.skills) - names}"
        tools = experts.expert_tools(e)
        assert "search_memory" in tools and "log_execution" in tools      # base comun
        for m in e.mcps:
            assert set(experts.tool_names(m)) <= set(tools)
        assert len(tools) == len(set(tools))


def test_ids_unicos_y_recursos_exclusivos_son_mcps_del_experto():
    ids = [e.id for e in (*experts.EXPERTS, experts.COORDINATOR)]
    assert len(ids) == len(set(ids))
    for e in experts.EXPERTS:
        assert set(e.exclusivos) <= set(e.mcps)


def test_agente_claude_es_yaml_valido_y_restringe_herramientas():
    text = experts.render_claude_agent(experts.get_expert("atlasgeo-lidar"))
    m = re.match(r'---\nname: (atlasgeo-lidar)\ndescription: "(.+)"\ntools: (.+)\n---\n', text)
    assert m, text[:300]
    tools = m.group(3).split(", ")
    assert all(t.startswith("mcp__atlasgeo-gateway__") for t in tools)
    assert "mcp__atlasgeo-gateway__classify_ground" in tools
    assert "mcp__atlasgeo-gateway__run_envi_task" not in tools               # un experto no ve los MCP ajenos
    assert "[F" not in text.split("---", 2)[2]                            # sin citas colgantes
    assert "leer_nota_cerebro" in text and "skill:lidar_filtrado_suelo_calidad" in text


def test_la_descripcion_con_comillas_y_dos_puntos_queda_escapada():
    e = experts.Expert(id="x", titulo="X", cuando='Usar para "algo": ahora', rol="r")
    text = experts.render_claude_agent(e)
    assert 'description: "Usar para \\"algo\\": ahora"' in text


def test_install_escribe_un_archivo_por_experto_mas_coordinador(tmp_path):
    files = experts.install(client="claude", dest=tmp_path)
    assert {p.stem for p in files} == {e.id for e in (*experts.EXPERTS, experts.COORDINATOR)}
    only = experts.install(client="generic", dest=tmp_path / "g", only=["atlasgeo-datos"])
    assert [p.name for p in only] == ["atlasgeo-datos.md"]
    assert "Herramientas permitidas" in only[0].read_text(encoding="utf-8")


def test_estado_marca_ocupado_por_llamada_en_curso_y_degradado_por_mcp_caido():
    act = {"running": [{"server": "envi", "tool": "run_envi_task"}],
           "backends": {"qgis": {"status": "down"}, "lidar": {"status": "up"}}}
    st = {r["id"]: r for r in experts.status(act)}
    assert st["atlasgeo-teledeteccion"]["estado"] == "ocupado" and st["atlasgeo-teledeteccion"]["ocupado_en"] == ["envi"]
    assert st["atlasgeo-sig"]["estado"] == "degradado" and st["atlasgeo-sig"]["mcps_caidos"] == ["qgis"]
    assert st["atlasgeo-lidar"]["estado"] == "libre"


def test_uso_por_experto_agrupa_por_mcp_y_herramientas_comunes():
    rows = [
        {"server": "lidar", "tool": "classify_ground", "calls": 4, "fail": 1, "total_ms": 400.0},
        {"server": "lidar", "tool": "las_info", "calls": 2, "fail": 0, "total_ms": 20.0},
        {"server": "envi", "tool": "run_envi_task", "calls": 1, "fail": 0, "total_ms": 3000.0},
        {"server": "__local__", "tool": "search_memory", "calls": 5, "fail": 0, "total_ms": 50.0},
        {"server": "otro", "tool": "x", "calls": 9, "fail": 0, "total_ms": 1.0},
    ]
    u = {r["experto"]: r for r in experts.usage(rows)}
    assert u["atlasgeo-lidar"]["calls"] == 6 and u["atlasgeo-lidar"]["fail"] == 1 and u["atlasgeo-lidar"]["avg_ms"] == 70.0
    assert u["atlasgeo-teledeteccion"]["calls"] == 1
    assert u["(herramientas comunes)"]["calls"] == 5
    assert "otro" not in u


def test_la_tool_atlasgeo_experts_esta_registrada_en_el_gateway():
    from atlasgeo_ai.gateway import local_tools

    src = open(local_tools.__file__, encoding="utf-8").read()
    assert 'name="atlasgeo_experts"' in src and "atlasgeo_experts" in experts.BASE_TOOLS


def test_documentalista_destila_y_guarda_con_tools_locales():
    e = experts.get_expert("atlasgeo-documentalista")
    tools = experts.expert_tools(e)
    assert {"distill_document", "save_to_brain", "ingest_document"} <= set(tools)
    assert e.mcps == ()                                    # no toca MCPs de procesamiento


def test_distill_y_save_to_brain_estan_registrados_en_el_gateway():
    from atlasgeo_ai.gateway import local_tools

    src = open(local_tools.__file__, encoding="utf-8").read()
    assert 'name="distill_document"' in src and 'name="save_to_brain"' in src
