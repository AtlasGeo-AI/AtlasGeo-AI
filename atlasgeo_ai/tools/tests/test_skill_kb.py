"""Tests del validador de skills con respaldo y su sincronizacion con el cerebro. Tambien valida las skills
REALES de fabrica del repo."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from atlasgeo_ai.paths import builtin_skills_dir
from atlasgeo_ai.tools import skill_kb

TODAY = date(2026, 10, 10)

GOOD = """---
name: demo-skill
description: >
  Usar para probar el validador de skills con respaldo: activar cuando el usuario mencione demo, prueba o validador.
version: 1.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [lidar, calidad]
software: [pdal]
---

# Demo

## Cuándo usar
Cuando se necesite una skill de ejemplo para pruebas automáticas del validador.

## Flujo recomendado
1. Inspeccionar la nube. 2. Filtrar. 3. Validar con puntos de control.

## Parámetros y criterios
| Parámetro | Valor |
|---|---|
| Densidad mínima QL2 | 2 pts/m² [F1] |
| Celda sugerida | 1 m (criterio práctico) |

La tolerancia vertical es 0.10 m [F1][F2].

## Errores frecuentes
- Olvidar el CRS vertical.

## Validación
Comparar contra puntos de control independientes y reportar RMSEz.

## Fuentes
- [F1] USGS (2025). Lidar Base Specification 2025 rev. A. https://www.usgs.gov/ — verificado: 2026-10-10 — tipo: estandar
- [F2] PDAL (2025). filters.smrf. https://pdal.io/stages/filters.smrf.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Pingel et al. (2013). SMRF. ISPRS J. Photogramm. Remote Sens. 77. https://doi.org/10.1016/j.isprsjprs.2013.01.001 — verificado: 2026-10-10 — tipo: paper
"""


def _write(tmp_path: Path, text: str, name: str = "demo.md") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _codes(path: Path, level: str = "error") -> set[str]:
    return {i.code for i in skill_kb.validate_skill(path, TODAY) if i.level == level}


def test_skill_valida_no_tiene_errores(tmp_path):
    p = _write(tmp_path, GOOD)
    assert _codes(p) == set()


def test_cifra_sin_fuente_es_error(tmp_path):
    bad = GOOD.replace("| Densidad mínima QL2 | 2 pts/m² [F1] |", "| Densidad mínima QL2 | 2 pts/m² |")
    assert "cifra_sin_fuente" in _codes(_write(tmp_path, bad))


def test_cita_inexistente_y_fuente_sin_uso(tmp_path):
    bad = GOOD.replace("[F1][F2]", "[F1][F9]")
    p = _write(tmp_path, bad)
    assert "cita_sin_fuente" in _codes(p)
    assert "fuente_sin_uso" in _codes(p, "warn")


def test_fuente_requiere_url_verificacion_y_tipo(tmp_path):
    bad = GOOD.replace("— verificado: 2026-10-10 — tipo: paper", "")
    codes = _codes(_write(tmp_path, bad))
    assert {"fuente_sin_verificacion", "fuente_sin_tipo"} <= codes


def test_minimo_de_fuentes_y_fuente_fuerte(tmp_path):
    only_guides = GOOD.replace("tipo: estandar", "tipo: guia").replace("tipo: doc-oficial", "tipo: guia").replace("tipo: paper", "tipo: guia")
    assert "sin_fuente_fuerte" in _codes(_write(tmp_path, only_guides))
    few = GOOD.split("- [F3]")[0]
    assert "pocas_fuentes" in _codes(_write(tmp_path, few, "few.md"))


def test_fechas_y_secciones(tmp_path):
    assert "fecha_incoherente" in _codes(_write(tmp_path, GOOD.replace("revisar_antes: 2027-04-10", "revisar_antes: 2026-01-01")))
    assert "falta_seccion" in _codes(_write(tmp_path, GOOD.replace("## Errores frecuentes", "## Otra cosa"), "s.md"))
    old = GOOD.replace("actualizado: 2026-10-10", "actualizado: 2025-01-01").replace("revisar_antes: 2027-04-10", "revisar_antes: 2026-06-01")
    assert "vencida" in _codes(_write(tmp_path, old, "old.md"), "warn")


def test_resync_quita_las_etiquetas_que_la_skill_ya_no_tiene(tmp_path):
    from atlasgeo_ai.brain.brain import Brain
    from atlasgeo_ai.brain.store import GraphStore

    skills = tmp_path / "skills"
    skills.mkdir()
    _write(skills, GOOD, "bueno.md")
    brain = Brain(learning=GraphStore(tmp_path / "L", "learning", writable=True),
                  base=GraphStore(tmp_path / "B", "base", writable=True))
    skill_kb.sync_to_brain(skills, brain, TODAY)
    assert "lidar" in brain.base.get_node("skill:demo_skill")["tags"]
    _write(skills, GOOD.replace("lidar", "terreno"), "bueno.md")
    skill_kb.sync_to_brain(skills, brain, TODAY)
    assert "lidar" not in brain.base.get_node("skill:demo_skill")["tags"]


def test_sync_sube_solo_skills_validas_al_cerebro(tmp_path):
    from atlasgeo_ai.brain.brain import Brain
    from atlasgeo_ai.brain.store import GraphStore

    skills = tmp_path / "skills"
    skills.mkdir()
    _write(skills, GOOD, "bueno.md")
    _write(skills, GOOD.replace("name: demo-skill", "name: malo").replace("[F1][F2]", "[F7]"), "malo.md")
    brain = Brain(learning=GraphStore(tmp_path / "L", "learning", writable=True),
                  base=GraphStore(tmp_path / "B", "base", writable=True))
    rep = skill_kb.sync_to_brain(skills, brain, TODAY)
    assert rep["synced"] == ["demo-skill"] and rep["skipped"][0]["file"] == "malo.md"
    node = brain.base.get_node("skill:demo_skill")
    assert node and "skill-respaldada" in node["tags"] and "lidar" in node["tags"]
    assert "Flujo recomendado" in node["body"]                       # el texto completo es buscable
    assert brain.base.get_node("concept:area_lidar") is not None


def test_las_skills_reales_de_fabrica_pasan_la_validacion():
    """Cada skill de fabrica con formato de respaldo debe cumplir todas las reglas."""
    root = builtin_skills_dir()
    files = skill_kb.iter_skill_files(root)
    errors = [str(i) for f in files for i in skill_kb.validate_skill(f) if i.level == "error"]
    assert not errors, "\n".join(errors)
    if not files:
        pytest.skip("aun no hay skills con formato de respaldo")


def test_formato_de_instruccion_y_neutralidad_de_software_son_avisos(tmp_path):
    """Una skill sin 'Antes de empezar'/'Reglas duras'/'Qué reportar' o que nombra un programa de escritorio avisa."""
    p = _write(tmp_path, GOOD.replace("Comparar contra puntos de control", "Abrir QGIS y comparar contra puntos de control"))
    warns = {i.code for i in skill_kb.validate_skill(p, TODAY) if i.level == "warn"}
    assert {"falta_seccion_recomendada", "software_especifico"} <= warns
    assert _codes(p) == set()                                        # avisos, no errores


def test_las_skills_reales_siguen_el_formato_de_instruccion_y_son_neutrales():
    """Las skills de fabrica traen todas las secciones de instruccion, no atan a un programa y citan toda fuente."""
    files = skill_kb.iter_skill_files(builtin_skills_dir())
    if not files:
        pytest.skip("aun no hay skills con formato de respaldo")
    flagged = {"falta_seccion_recomendada", "software_especifico", "fuente_sin_uso"}
    bad = [str(i) for f in files for i in skill_kb.validate_skill(f) if i.code in flagged]
    assert not bad, "\n".join(bad)


def test_sync_en_una_instalacion_no_duplica_las_skills_en_aprendizaje(tmp_path):
    """BASE de solo lectura (instalacion del paquete): las skills de fabrica ya estan ahi, no se copian a APRENDIZAJE."""
    from atlasgeo_ai.brain.brain import Brain
    from atlasgeo_ai.brain.store import GraphStore

    skills = tmp_path / "skills"
    skills.mkdir()
    _write(skills, GOOD, "bueno.md")
    brain = Brain(learning=GraphStore(tmp_path / "L", "learning", writable=True),
                  base=GraphStore(tmp_path / "B", "base", writable=False))
    rep = skill_kb.sync_to_brain(skills, brain, TODAY)
    assert rep["read_only"] and rep["synced"] == []
    assert brain.learning.get_node("skill:demo_skill") is None
