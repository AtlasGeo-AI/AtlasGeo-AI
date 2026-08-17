# autoreparar_mcps_anidados

> mcp, autoreparacion, discovery, gateway

Los MCPs de terceros instalados desde GitHub pueden quedar anidados en .<name>_download si el move falla. add_mcp y update_mcp ahora llaman _flatten_nested_clone para aplanar, _detect_entry busca recursivamente en subcarpetas y _dynamic_servers usa el entry real de discovery si el configurado no existe. Nunca edites la estructura del MCP a mano: Atlas lo repara solo.
