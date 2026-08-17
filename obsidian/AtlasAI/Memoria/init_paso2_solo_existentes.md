# init_paso2_solo_existentes

> init, paso2, autoconfigure, clientes_llm, no_crear_carpetas

El Paso 2 del init (inyectar atlas-gateway) y autoconfigure solo configuran clientes REALMENTE instalados: binario en PATH, perfil de app, o config existente. Si un cliente no existe, se omite (skipped) y NO se crea su carpeta. En _cmd_init la entrada interactiva se filtra contra 'candidates' (no contra 'detected' que siempre lista todas las claves). autoconfigure usa detect() para decidir: exists = bin_detected or installed or config_existing; si no existe -> skip sin crear directorio.
