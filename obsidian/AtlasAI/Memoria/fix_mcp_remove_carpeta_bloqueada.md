# fix_mcp_remove_carpeta_bloqueada

> mcp, remove, windows, procesos

`atlas-ai mcp remove` reportaba 'eliminado' pero la carpeta seguía existiendo en Windows: el gateway mantiene subprocesos que ejecutan server.py DENTRO de la carpeta del MCP (cwd), y shutil.rmtree(ignore_errors=True) traga el PermissionError. FIX: remove_mcp ahora llama _kill_mcp_processes (matchea cmdline por ruta del MCP via Win32_Process, solo procesos del gateway, nunca otros proyectos) antes de borrar, espera a que se libere la ruta, y si la carpeta persiste devuelve estado 'desregistrado' con error honesto en vez de 'eliminado'.
