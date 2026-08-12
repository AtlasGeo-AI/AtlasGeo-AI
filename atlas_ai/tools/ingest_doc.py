# ==============================================================================
# SCRIPT_ID: ingest_doc
# DESCRIPTION: Ingesta de documentos a la bóveda de Obsidian (Fase 3).
#   Convierte un archivo (PDF, DOCX, XLSX, ...) a Markdown con MarkItDown y lo
#   parte en notas pequeñas por sección dentro de AtlasAI/Docs/<doc>/. Reutiliza
#   el VaultManager del gateway (misma lógica que la herramienta MCP local
#   ingest_document).
# INPUTS: {"file_path": "str ruta_documento", "doc_name": "str opcional"}
# OUTPUTS: {"dict": "rutas del documento completo, notas por sección e índice"}
# DEPENDENCIES: [markitdown, gateway.vault]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from atlas_ai.gateway.vault import VaultManager  # noqa: E402
from atlas_ai.builtin_mcps import get_logger  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingiere un documento en la bóveda de Obsidian.")
    parser.add_argument("file_path", help="Ruta del documento a ingerir (PDF, DOCX, XLSX, ...).")
    parser.add_argument("--doc-name", default=None, help="Nombre del documento (default: nombre del archivo).")
    args = parser.parse_args()

    logger = get_logger("atlas.ingest_doc", server_name="gateway")
    vault = VaultManager(logger=logger)
    report = vault.ingest_document(args.file_path, doc_name=args.doc_name)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
