# ==============================================================================
# SCRIPT_ID: tools_distill_tests
# DESCRIPTION: Tests del destilador de documentos (relevancia heuristica sin LLM y
#   volcado al cerebro de APRENDIZAJE, nunca al BASE).
# INPUTS: {}
# OUTPUTS: {"asserts": "seleccion, foco, ruido, capa de destino"}
# DEPENDENCIES: [pytest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlas_ai.brain.brain import Brain
from atlas_ai.brain.store import GraphStore
from atlas_ai.tools import distill

DOC = """# Norma técnica de cartografía

## Índice
1. Introducción ......... 3
2. Alcance ......... 4

## Agradecimientos
Gracias a todas las personas que colaboraron en la elaboración de este documento tan importante.

## Introducción
Este documento fue preparado con mucho cariño por el equipo técnico durante varios años de trabajo conjunto.

## Requisitos de exactitud
La exactitud posicional horizontal debe ser menor o igual a 0.5 m en zonas urbanas.
El error máximo permitido en altura es 0.20 m.

| Escala | Tolerancia |
|---|---|
| 1:1000 | 0.3 m |
| 1:5000 | 1.5 m |

## Definiciones
Se define como punto de control a todo punto con coordenadas conocidas.

## Procedimiento
1. Seleccionar los puntos.
2. Medir con GNSS.
3. Calcular el error.
4. Reportar el RMSE.

## Referencias
Autor, A. (2001). Algo muy largo y sin cifras relevantes para el análisis posterior.
"""


def test_conserva_lo_relevante_y_descarta_el_ruido():
    r = distill.distill_markdown(DOC, name="norma")
    d = r["distilled"]
    assert "0.5 m" in d and "| 1:1000 | 0.3 m |" in d          # requisito y tabla
    assert "punto de control" in d and "Medir con GNSS" in d    # definicion y procedimiento
    assert "Gracias a todas" not in d and "Autor, A." not in d  # agradecimientos y referencias
    assert "cariño" not in d                                    # relleno sin cifras
    assert r["kept"] < r["total"] and r["ratio"] < 1


def test_el_foco_sube_la_relevancia_de_un_tema():
    doc = DOC + "\n## Notas\nEl sensor Landsat tiene bandas termicas utiles para estudios locales de calor.\n"
    sin = distill.distill_markdown(doc, name="n")
    con = distill.distill_markdown(doc, focus="landsat termicas", name="n")
    assert "Landsat" not in sin["distilled"] or "Landsat" in con["distilled"]
    assert "Landsat" in con["distilled"]


def test_no_duplica_bloques_repetidos():
    frase = "El error máximo permitido en la posición horizontal es de 0.5 m en todo el proyecto."
    doc = f"## A\n{frase}\n\n## B\n{frase}\n"
    r = distill.distill_markdown(doc, name="d")
    assert r["distilled"].count(frase) == 1


def test_save_va_siempre_al_cerebro_de_aprendizaje_aun_en_desarrollo(tmp_path):
    brain = Brain(learning=GraphStore(tmp_path / "L", "learning", writable=True),
                  base=GraphStore(tmp_path / "B", "base", writable=True), mode="development")
    r = distill.distill_markdown(DOC, name="norma")
    out = distill.save_distilled(r, "norma", source="norma.pdf", focus="exactitud", brain=brain)
    assert out["layer"] == "learning"
    assert brain.learning.get_node(out["doc"]) is not None
    assert brain.base.get_node(out["doc"]) is None
    assert len(out["nodes"]) >= 2


def test_distill_file_con_convertidor_inyectado(tmp_path):
    f = tmp_path / "norma.pdf"
    f.write_bytes(b"%PDF")
    brain = Brain(learning=GraphStore(tmp_path / "L", "learning", writable=True),
                  base=GraphStore(tmp_path / "B", "base", writable=True), mode="production")
    out = distill.distill_file(f, converter=lambda p: DOC, brain=brain)
    assert out["destino"] == "destilado" and out["bloques_conservados"] > 0 and out["doc"].startswith("doc:")
