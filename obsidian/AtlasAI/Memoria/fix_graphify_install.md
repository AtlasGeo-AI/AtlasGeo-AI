# fix_graphify_install

> graphify, init, bugfix, pypi, graphifyy

BUG GRAPHIFY: el paquete en PyPI es 'graphifyy' (DOBLE y), no 'graphify'. 'uv tool install graphify' devuelve 404 y falla la instalación en el Paso 4 del init. Corregido en _install_graphify_tool: ahora usa 'graphifyy' y retorna (code==0, out) porque antes devolvía _run(...) que es (returncode:int, out) y con returncode 0 (éxito) ok_bool=0=falsy -> reportaba 'fallo' pese a haber instalado. También corregidos los mensajes de error/help (webui/graphify.py, graphify_mgr.py, console.py, handlers.py) para decir 'uv tool install graphifyy'. 'atlas-ai init --default' instala graphify correctamente.
