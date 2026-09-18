# ==============================================================================
# SCRIPT_ID: views_webui_icons
# DESCRIPTION: Iconos SVG (inline, estilo lucide) usados en la WebUI. Sin
#   emojis; se controlan por token de diseno (stroke-width consistente).
# INPUTS: {"name": "str"}
# OUTPUTS: {"SVG_BODY": "dict[str, str]"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

# Glifos Material Symbols Outlined (fiel al diseño Stitch "MCP Orchestrator").
# Cada vista del nav mapea a un glifo. Se renderizan como <span> en el HTML.
GLYPHS: dict[str, str] = {
    "dashboard": "dashboard",
    "skills": "auto_stories",
    "mcps": "dns",
    "databases": "database",
    "files": "folder_open",
    "workspaces": "workspaces",
    "projects": "account_tree",
    "graphify": "hub",
    "map": "map",
    "system": "settings",
    "terminal": "terminal",
    "refresh": "refresh",
    "search": "search",
    "sensors": "sensors",
    "notifications": "notifications",
    "account_circle": "account_circle",
    "play_arrow": "play_arrow",
    "open_in_full": "open_in_full",
    "mediation": "mediation",
    "create_new_folder": "create_new_folder",
    "tune": "tune",
    "folder_open": "folder_open",
    "folder_off": "folder_off",
    "arrow_upward": "arrow_upward",
    "health_and_safety": "health_and_safety",
    "speed": "speed",
    "reports": "description",
    "brain": "psychology",
}

# Fallback: iconos SVG (inline) por si un cliente no carga la fuente de glifos.
SVG_BODY = {
    "dashboard": '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
    "skills": '<circle cx="12" cy="12" r="3.2"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.6 4.6l2.1 2.1M17.3 17.3l2.1 2.1M19.4 4.6l-2.1 2.1M6.7 17.3l-2.1 2.1"/>',
    "mcps": '<path d="M7 4h10v4a4 4 0 0 1-4 4h-2a4 4 0 0 1-4-4V4z"/><path d="M12 12v4"/><path d="M9 20h6"/>',
    "databases": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "workspaces": '<path d="M3 7a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
    "projects": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/>',
    "graphify": '<circle cx="6" cy="6" r="2.4"/><circle cx="18" cy="7" r="2.4"/><circle cx="11" cy="17" r="2.4"/><path d="M8.1 7.3l7 8M15.8 8.8l-4.2 6.3"/>',
    "map": '<path d="M9 3l6 2 6-2v16l-6 2-6-2-6 2V5l6-2z"/><path d="M9 3v16M15 5v16"/>',
    "system": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.6 4.6l2.1 2.1M17.3 17.3l2.1 2.1M19.4 4.6l-2.1 2.1M6.7 17.3l-2.1 2.1"/>',
    "terminal": '<polyline points="5 7 10 12 5 17"/><line x1="13" y1="17" x2="19" y2="17"/>',
}