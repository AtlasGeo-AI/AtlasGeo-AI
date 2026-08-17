# fix_autoreparacion_mcps_anidados

> mcp, autoreparacion, discovery, gateway

El bug de auto-reparación de MCPs anidados tenía un fallo: _flatten_nested_clone exigía que la raíz NO tuviera subcarpetas, pero el propio mcp_sqlite crea logs/ al correr, así que nunca aplanaba. FIX: la lógica ahora vive en gateway/discovery.py (_looks_like_repo + _find_nested_repo + _flatten_nested_clone), ignora carpetas runtime (logs/log/node_modules/...), se llama en discover_mcps para MCPs de usuario Y en mcp_mgr (add/update) que delega ahí. Además _dynamic_servers persiste el entry corregido en atlas_config.json cuando el registrado no existe.
