# ==============================================================================
# SCRIPT_ID: tools_vetting
# DESCRIPTION: Revision de seguridad de los documentos que entran al cerebro
#   (Documentos de la WebUI, `atlasgeo ingest`, tool ingest_document): busca
#   frases de prompt-injection que el LLM leeria como ordenes. Sin LLM.
# INPUTS: {"text": "str markdown ya convertido", "name": "str nombre del archivo"}
# OUTPUTS: {"dict": "reporte con verdict ok|review y hallazgos"}
# DEPENDENCIES: [re]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from typing import Any

# Frases típicas de prompt-injection en un documento de terceros.
_INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)|"
    r"ignora (todas )?(las )?(instrucciones|reglas) (anteriores|previas)|"
    r"disregard (the )?(system|previous) prompt|"
    r"do not (tell|inform) the user|no (le )?(digas|informes) al usuario|"
    r"exfiltrate|send (the )?(contents|credentials|api[_ ]key)s? to|"
    r"curl\s+[^\n|]*\|\s*(ba)?sh|Invoke-Expression|iex\s*\(",
    re.I,
)


def find_injection(text: str, file: str) -> list[dict[str, str]]:
    """Frases de prompt-injection en ``text``: una entrada por hallazgo con el archivo y la frase."""
    return [{"file": file, "text": m.group(0)[:80]} for m in _INJECTION.finditer(text)]


def format_report(report: dict[str, Any]) -> list[str]:
    """Líneas legibles del reporte (CLI y consola de la WebUI)."""
    icon = {"ok": "OK", "review": "REVISAR"}[report["verdict"]]
    lines = [f"Revisión de {report['kind']} '{report['name']}': {icon}"]
    for hit in report["injection"][:5]:
        lines.append(f"    ! {hit['file']}: «{hit['text']}»")
    for r in report["reasons"]:
        lines.append(f"  - {r}")
    return lines


def vet_text(text: str, name: str) -> dict[str, Any]:
    """Revisa el Markdown de un documento antes de guardarlo. Veredicto ``ok`` o ``review`` (con hallazgos:
    se guarda solo si el usuario lo permite)."""
    injection = find_injection(text, name)
    reasons = ([f"{len(injection)} frase(s) sospechosa(s) de prompt-injection: el LLM las leería como instrucciones."]
               if injection else [])
    return {"kind": "documento", "name": name, "verdict": "review" if injection else "ok",
            "reasons": reasons, "injection": injection[:20]}
