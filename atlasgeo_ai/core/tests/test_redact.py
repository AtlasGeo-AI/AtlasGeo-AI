"""Los logs, el linaje y la auditoria no guardan contraseñas ni tokens."""

from __future__ import annotations

import json

from atlasgeo_ai.builtin_mcps.server_kit import describe_arguments
from atlasgeo_ai.core.logs import REDACTED, redact, redact_text


def test_redact_text_oculta_credenciales_en_el_valor():
    assert redact_text("postgresql://user:clave@host:5432/db") == f"postgresql://user:{REDACTED}@host:5432/db"
    assert redact_text("host=h password=s3cr3t dbname=d") == f"host=h password={REDACTED} dbname=d"
    assert redact_text("https://x/api?apikey=ZZZ&page=2") == f"https://x/api?apikey={REDACTED}&page=2"
    assert redact_text("password='abc'") == f"password='{REDACTED}'"
    assert "sbp_" + REDACTED in redact_text("token sbp_0123456789abcdef")
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlX2V4YW1wbGU"
    assert jwt not in redact_text(f"Bearer {jwt}")


def test_redact_recorre_estructuras_y_conserva_lo_demas():
    data = {"password": "x", "uri": "mysql://a:b@h/db", "n": 3, "items": ["token=1", "libre"], "t": ("k=v",)}
    out = redact(data)
    assert out == {"password": REDACTED, "uri": f"mysql://a:{REDACTED}@h/db", "n": 3,
                   "items": [f"token={REDACTED}", "libre"], "t": ("k=v",)}
    assert data["password"] == "x"  # no muta el original


def test_describe_arguments_oculta_clave_y_valor():
    text = describe_arguments({"dsn": "postgresql://u:clave@h/db", "api_key": "zzz", "layer": "rios"})
    assert "clave" not in text and "zzz" not in text and "rios" in text


def test_lineage_no_guarda_secretos(tmp_path, monkeypatch):
    from atlasgeo_ai.brain import lineage

    monkeypatch.setattr(lineage, "path", lambda: tmp_path / "lineage.jsonl")
    lineage.record("consulta", "ok", params={"conn": "postgresql://u:clave@h/db", "password": "p"},
                   script="SELECT 1 -- password='abc'")
    line = json.loads((tmp_path / "lineage.jsonl").read_text(encoding="utf-8"))
    dumped = json.dumps(line)
    assert "clave" not in dumped and '"p"' not in dumped and "abc" not in dumped
