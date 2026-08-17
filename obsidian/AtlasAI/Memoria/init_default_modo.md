# init_default_modo

> init, default, modo_automatico, postgis, obsidian, graphify, spatialite

'atlas-ai init --default' ejecuta el init completo con valores por defecto SIN preguntar, en 6 pasos: Paso1 carpetas del perfil, Paso2 configura SOLO los LLM realmente instalados, Paso3 cerebros (BASE+APRENDIZAJE) + modo de aprendizaje, Paso4 graphify para los LLM del Paso2 + grafo del perfil (~/.atlasai/graphify-out), Paso5 spatialite, Paso6 postgis (solo detecta; si hay PostgreSQL muestra aviso de registrar credenciales con atlas-ai postgis add, si no hay mensaje corto). NO instala Obsidian (se quitó del init): al final muestra 'Siguiente paso recomendado' pidiendo instalar Obsidian (https://obsidian.md) y luego 'atlas-ai install obsidian'. Solo existe el flag --default (dest default_flag); NO hay posicional 'default', ni --yes, ni --no-obsidian (eliminados por redundantes/innecesarios).
