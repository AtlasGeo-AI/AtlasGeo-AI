# fix_mcp_remove_reinicios_gateway

> mcp, remove, gateway, windows

`atlas-ai mcp remove` no borraba la carpeta completa de un MCP activo porque el gateway reinicia el subproceso del MCP (bucle supervise, máx 3 reinicios) tras cada kill del CLI, y cada reinicio re-bloquea la carpeta en Windows (cwd dentro de la carpeta). El remanente típico era una carpeta con solo .git/ y logs/ (el rmtree con ignore_errors borraba lo que podía). FIX: remove_mcp ahora corre un bucle de 6 intentos: en cada uno barre y mata procesos (3 pasadas) cuyo cmdline contenga la ruta del MCP, espera a que se libere y reintenta rmtree; así vence a los 3 reinicios del gateway. El borrado es de SOLO la copia en ~/.atlasai/mcps (nunca la carpeta fuente del usuario, confirmado por el usuario).
