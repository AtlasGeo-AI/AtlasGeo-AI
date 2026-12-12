"""El aviso de Windows del vigilante no interpola texto del job en el comando de PowerShell."""

from __future__ import annotations

from atlasgeo_ai.tools import vigilante


def test_notify_pasa_el_texto_por_entorno_y_no_en_el_comando(monkeypatch):
    calls: list[tuple[list[str], dict]] = []

    def fake_popen(argv, **kwargs):
        calls.append((argv, kwargs))

    monkeypatch.setattr(vigilante.os, "name", "nt")
    monkeypatch.setattr(vigilante.subprocess, "Popen", fake_popen)
    payload = "falta C:/datos/$(Start-Process calc).tif `whoami`"

    vigilante.notify("Workflow $(calc)", payload)

    assert len(calls) == 1
    argv, kwargs = calls[0]
    command = " ".join(argv)
    assert "$(Start-Process" not in command
    assert "$(calc)" not in command
    assert "whoami" not in command
    assert kwargs["env"]["ATLASGEO_NOTIFY_TITLE"] == "Workflow $(calc)"
    assert kwargs["env"]["ATLASGEO_NOTIFY_TEXT"] == payload


def test_notify_recorta_el_texto(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(vigilante.os, "name", "nt")
    monkeypatch.setattr(vigilante.subprocess, "Popen", lambda argv, **kw: captured.update(kw))

    vigilante.notify("t", "x" * (vigilante.NOTIFY_TEXT_MAX + 50))

    assert len(captured["env"]["ATLASGEO_NOTIFY_TEXT"]) == vigilante.NOTIFY_TEXT_MAX
