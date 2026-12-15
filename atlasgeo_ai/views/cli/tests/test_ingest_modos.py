"""`atlasgeo ingest --modo convertir|destilar`: los mismos servicios que la pestaña Documentos."""

from __future__ import annotations

from argparse import Namespace

import pytest

from atlasgeo_ai.tools import distill, ingest
from atlasgeo_ai.views.cli import handlers


def _args(modo, paths, **kw):
    return Namespace(paths=[str(p) for p in paths], modo=modo, foco=kw.get("foco", ""), nombre=kw.get("nombre"),
                     destino="auto", base=False, allow_risky=False)


def test_convertir_deja_el_markdown_sin_tocar_el_cerebro(tmp_path, monkeypatch):
    doc = tmp_path / "norma.md"
    doc.write_text("# Norma\n\nRetiro de 5 m.\n", encoding="utf-8")
    llamadas = []
    monkeypatch.setattr(ingest, "convert_to_markdown", lambda p, out, **kw: llamadas.append(kw["name"]) or
                        {"file": p.name, "path": str(out / "norma.md")})
    monkeypatch.setattr(ingest, "ingest_many", lambda *a, **k: pytest.fail("convertir no va al cerebro"))
    handlers._cmd_ingest(_args("convertir", [doc], nombre="mi_norma"))
    assert llamadas == ["mi_norma"]


def test_destilar_pasa_el_foco_y_un_fallo_sale_con_error(tmp_path, monkeypatch):
    doc = tmp_path / "a.md"
    doc.write_text("x", encoding="utf-8")
    focos = []

    def falla(p, focus, allow_risky):
        focos.append(focus)
        raise ingest.IngestError("texto sospechoso", revision_lines=["linea 1"])

    monkeypatch.setattr(distill, "distill_file", falla)
    with pytest.raises(SystemExit):
        handlers._cmd_ingest(_args("destilar", [doc], foco="retiros"))
    assert focos == ["retiros"]
