# Adaptador de Reglas
Lee y aplica de manera estricta todas las instrucciones, limites y protocolos definidos en el archivo maestro de este proyecto:

@AGENTS.md

# Instrucciones para Claude (Monorepo GIS)

## Contexto de Memoria
- Tienes acceso a un cerebro de notas en `obsidian/`.
- Al finalizar tareas complejas de geoprocesamiento o correccion de bugs, debes documentar el aprendizaje en `obsidian/AtlasAI/Memoria/errores_frecuentes.md` de forma autonoma.

## Practicas GIS Requeridas
- Valida la integridad de las geometrias (`is_valid`) antes de ejecutar operaciones espaciales pesadas de interseccion o union.
- Si requieres realizar calculos metricos (distancias, areas), transforma las capas geograficas (EPSG:4326) a un sistema proyectado local (UTM) correspondiente.


## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
