# ==============================================================================
# SCRIPT_ID: atlas_ai_reporting_init
# DESCRIPTION: Paquete de reportes autónomos (Fase 3). Expone ReportBuilder,
#   el motor encadenable HTML/PDF usado por la herramienta MCP generate_report.
# INPUTS: {}
# OUTPUTS: {"ReportBuilder": "clase", "ReportingDependencyError": "excepción",
#   "ReportTemplateError": "excepción"}
# DEPENDENCIES: [atlas_ai.reporting.pdf_report]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlas_ai.reporting.pdf_report import (
    ReportBuilder,
    ReportingDependencyError,
    ReportTemplateError,
)

__all__ = ["ReportBuilder", "ReportingDependencyError", "ReportTemplateError"]
