# Auditoría F0 — ciclo de aprendizaje y MCP externos (2026-09-18)

> ciclo de aprendizaje, sandbox, check-first, graphify, MCP externos, seguridad

## Hallazgos y estado

| # | Hallazgo | Estado |
|---|---|---|
| 1 | `validate_script` con `server="qgis"` retornaba antes de persistir: un script PyQGIS validado NUNCA se guardaba aunque `save=True` | Corregido (F0) |
| 2 | El índice del cerebro guardaba una descripción genérica; el contrato (DESCRIPTION/INPUTS/OUTPUTS/DEPENDENCIES/EPSG_TARGET) se descartaba, así que el check-first no podía comparar por tarea | Corregido: `parse_contract_header` + metadatos en índice y ficha |
| 3 | `list_generated_scripts` devolvía solo nombres de archivo | Corregido: devuelve contrato y admite `query` con ranking |
| 4 | Persistir un script no actualizaba el grafo (Regla 4.2 incumplida) | Corregido: `graphify_mgr.schedule_update` en segundo plano, con coalescing |
| 5 | `add_mcp` no revisa el código de terceros, no detecta licencia y no verifica que el MCP arranque; con `yes=True` instala dependencias sin ver nada | Pendiente → F6 |
| 6 | `_find_entry` cae a `main.py` aunque no exista y registra un MCP roto | Pendiente → F6 |
| 7 | `JobOrchestrator` instanciado pero sin llamadores; el workflow solo veía llamadas terminadas (sin estado "en ejecución") | Pendiente → F1 |
| 8 | MarkItDown solo vía tool MCP `ingest_document` (gasta tokens); WebUI/CLI no convierten al subir | Pendiente → F2 |

## Cómo verificar el ciclo

1. `list_generated_scripts(query="...")` antes de programar.
2. Si no existe: `validate_script(save=True)` → sandbox → persistencia → ficha en Obsidian → `graphify update` en segundo plano.
3. La próxima vez el paso 1 lo encuentra con su descripción.
