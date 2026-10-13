# ==============================================================================
# SCRIPT_ID: tools_ingest_tests
# DESCRIPTION: Tests de la ingesta automatica de documentos (F2): clasificacion
#   docs/skill sin LLM, escritura en Docs del cerebro (dev/prod) y como skill,
#   errores controlados y la subida por la WebUI. Sin MarkItDown real (convertidor
#   inyectado) ni tocar el perfil del usuario.
# INPUTS: {}
# OUTPUTS: {"asserts": "cobertura de atlas_ai.tools.ingest"}
# DEPENDENCIES: [pytest, tools.ingest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from atlas_ai.gateway.vault import VaultManager  # noqa: E402
from atlas_ai.tools import ingest  # noqa: E402

TEORIA = """# Norma técnica de proyecciones

## Alcance
Esta norma define el sistema de referencia oficial.

## Definiciones
El datum WGS84 se usa para coordenadas geográficas.
"""

PROCEDIMIENTO = """# Procedimiento para calcular NDVI

## Pasos
1. Abrir las bandas roja e infrarroja.
2. Convertir a reflectancia.
3. Aplicar la fórmula (NIR - RED) / (NIR + RED).
4. Exportar el resultado a GeoTIFF.
5. Validar el CRS de salida.

```python
ndvi = (nir - red) / (nir + red)
```
"""


def test_classify_docs_vs_skill():
    assert ingest.classify_markdown(TEORIA)[0] == "docs"
    kind, signals = ingest.classify_markdown(PROCEDIMIENTO)
    assert kind == "skill" and signals["steps"] >= 4


def test_is_ingestible():
    assert ingest.is_ingestible("a.PDF") and ingest.is_ingestible(Path("x.docx"))
    assert not ingest.is_ingestible("mapa.shp") and not ingest.is_ingestible("scan.las")


def _doc(tmp_path: Path, name="norma.docx") -> Path:
    p = tmp_path / name
    p.write_bytes(b"binario")
    return p


def _vault(tmp_path: Path) -> VaultManager:
    return VaultManager(logging.getLogger("t"), str(tmp_path / "vault"))


def test_ingest_docs_en_desarrollo_escribe_en_vault(tmp_path):
    vault = _vault(tmp_path)
    rep = ingest.ingest_file(
        _doc(tmp_path), vault=vault, mode="development", converter=lambda p: TEORIA,
    )
    assert rep["destino"] == "docs" and rep["clasificado_auto"] is True
    assert Path(rep["full_doc"]).is_file()
    assert (vault.docs_dir / "norma" / "_indice.md").is_file()
    assert rep["section_count"] >= 2


def test_ingest_docs_en_produccion_no_toca_el_base(tmp_path):
    vault = _vault(tmp_path)
    learning = tmp_path / "learning_docs"
    rep = ingest.ingest_file(
        _doc(tmp_path), vault=vault, mode="production",
        converter=lambda p: TEORIA, docs_root=learning,
    )
    assert Path(rep["full_doc"]).is_relative_to(learning)
    assert not (vault.docs_dir / "norma").exists()  # el BASE queda solo lectura


def test_ingest_skill_escribe_skill_md(tmp_path):
    skills = tmp_path / "skills"
    rep = ingest.ingest_file(
        _doc(tmp_path, "ndvi.pdf"), mode="development",
        converter=lambda p: PROCEDIMIENTO, skills_dir=skills,
    )
    assert rep["destino"] == "skill"
    text = (skills / "ndvi" / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: ndvi\n") and "Procedimiento para calcular NDVI" in text


def test_destino_forzado_ignora_la_heuristica(tmp_path):
    rep = ingest.ingest_file(
        _doc(tmp_path), destino="docs", vault=_vault(tmp_path), mode="development",
        converter=lambda p: PROCEDIMIENTO,
    )
    assert rep["destino"] == "docs" and rep["clasificado_auto"] is False


@pytest.mark.parametrize(
    "kw,msg",
    [
        ({"destino": "raro"}, "destino inválido"),
    ],
)
def test_errores_controlados(tmp_path, kw, msg):
    with pytest.raises(ingest.IngestError, match=msg):
        ingest.ingest_file(_doc(tmp_path), converter=lambda p: TEORIA, **kw)


def test_errores_archivo_formato_y_vacio(tmp_path):
    with pytest.raises(ingest.IngestError, match="no encontrado"):
        ingest.ingest_file(tmp_path / "nada.pdf")
    raro = tmp_path / "x.shp"
    raro.write_bytes(b"1")
    with pytest.raises(ingest.IngestError, match="no soportado"):
        ingest.ingest_file(raro)
    with pytest.raises(ingest.IngestError, match="no produjo texto"):
        ingest.ingest_file(_doc(tmp_path), converter=lambda p: "   ")


def test_ingest_many_no_se_detiene_ante_un_fallo(tmp_path):
    ok = _doc(tmp_path, "a.docx")
    res = ingest.ingest_many(
        [tmp_path / "no_existe.pdf", ok],
        vault=_vault(tmp_path), mode="development", converter=lambda p: TEORIA,
    )
    assert [r["ok"] for r in res] == [False, True]


def test_upload_webui_convierte_documentos_automaticamente(tmp_path, monkeypatch):
    monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))
    monkeypatch.setattr(ingest, "_default_converter", lambda p: TEORIA)
    from fastapi.testclient import TestClient

    from atlas_ai.views.webui import server

    captured: dict = {}

    def fake_ingest_many(paths, **kw):
        captured["paths"] = [Path(p).name for p in paths]
        return [{"ok": True, "file": Path(p).name, "destino": "docs", "clasificado_auto": True} for p in paths]

    monkeypatch.setattr("atlas_ai.tools.ingest.ingest_many", fake_ingest_many)
    client = TestClient(server.app)
    target = tmp_path / "proyecto_nuevo"
    target.mkdir()
    from atlas_ai.tools import resources

    monkeypatch.setattr(resources, "list_workspaces", lambda cfg: {"demo": {"path": str(target)}})
    monkeypatch.setattr(resources, "rescan_workspace", lambda name: None)
    r = client.post(
        "/api/upload",
        data={"workspace": "demo", "rels": '["norma.docx","datos.shp"]'},
        files=[("files", ("norma.docx", b"x")), ("files", ("datos.shp", b"y"))],
    )
    body = r.json()
    assert r.status_code == 200 and body["saved"] == 2
    assert captured["paths"] == ["norma.docx"]  # el .shp no se convierte
    assert body["ingested"][0]["destino"] == "docs"
