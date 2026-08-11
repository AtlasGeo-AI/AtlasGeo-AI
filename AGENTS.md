## INSTRUCCIÃ“N DE CONFIGURACIÃ“N AUTOMÃTICA Y RUTAS (.env / MCP JSON)

### 1. GestiÃ³n de Rutas y Variables de Entorno (.env)
* **Carga DinÃ¡mica:** Los servidores MCP deben resolver sus rutas utilizando la librerÃ­a `python-dotenv` para cargar el archivo `.env` raÃ­z.
* **Fallbacks Relativos:** Si una variable del `.env` no estÃ¡ definida, se debe calcular la ruta de forma relativa a la raÃ­z del repositorio usando `pathlib.Path`:
  ```python
  BASE_DIR = Path(__file__).resolve().parent.parent
  SKILLS_PATH = os.getenv("SKILLS_PATH", str(BASE_DIR / "skills"))
  SCRIPTS_PATH = os.getenv("SCRIPTS_PATH", str(BASE_DIR / "generated_scripts"))
  OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(BASE_DIR / "obsidian"))
  GRAPHIFY_OUT_PATH = os.getenv("GRAPHIFY_OUT_PATH", str(BASE_DIR / "graphify_out"))
  ```
* **Carpetas por Defecto (versionadas):** Las carpetas runtime ya estÃ¡n creadas en el repositorio (con `.gitkeep`). NUNCA se crean ni se eliminan automÃ¡ticamente:
  ```
  generated_scripts/{qgis,executor,spatialite,obsidian,graphify,postgis}/   # Scripts del LLM por servidor
  logs/                                                                    # Logs centralizados (qgis.log, etc.)
  obsidian/.obsidian/                                                # CEREBRO â€” notas y memoria del agente
  obsidian/Log_Ejecuciones/                                          # BitÃ¡cora de ejecuciones (lineage)
  obsidian/Memory/                                                   # Lecciones aprendidas, errores frecuentes
  obsidian/Scripts_Index/                                            # Ãndice de scripts generados
  graphify-out/                                                            # Grafo de conocimiento (solo runtime, no versionado)
  ```
* **Configs MCP (setup.py):** `python setup.py` NO crea archivos. Solo MUESTRA el JSON de configuraciÃ³n para cada cliente LLM (claude, opencode, cursor, antigravity) con rutas absolutas resueltas. Copia y pega el JSON en el cliente segÃºn la ruta indicada.
* **Repo Limpio:** El contenido runtime (scripts generados, logs, notas) estÃ¡ en `.gitignore` â€” solo se versionan las carpetas con `.gitkeep`. NUNCA subas archivos de contenido runtime al repositorio.
* **DÃ³nde guardar cada cosa:**
  * Script generado por el LLM â†’ `generated_scripts/<servidor_mcp>/` (ej. un script NDVI del servidor QGIS â†’ `generated_scripts/qgis/`)
  * Nota/memoria nueva â†’ `obsidian/.obsidian/`
  * BitÃ¡cora de ejecuciÃ³n â†’ `obsidian/Log_Ejecuciones/`
  * Errores frecuentes â†’ `obsidian/Memory/errores_frecuentes.md`
  * Ãndice de scripts â†’ `obsidian/Scripts_Index/`
* **Logs Centralizados:** Todos los servidores MCP escriben en `logs/` de la raÃ­z (cada uno su archivo: `qgis.log`, `spatialite.log`, etc.) vÃ­a `mcp_servers.get_logger(name, server_name=...)`. Prohibido escribir logs dentro de `mcp_servers/`.
* **Grafo AutomÃ¡tico:** Tras cualquier modificaciÃ³n de cÃ³digo, ejecutar `graphify update .` para mantener `graphify_out/` actualizado.

# Manual Operativo y Reglas del Agente Geoespacial

## Seccion 1: Los 4 Pilares CrÃ­ticos de AutonomÃ­a

### Pilar 1: Bucle de Auto-EvaluaciÃ³n y CorrecciÃ³n (Self-Correction Loop)

* **REGLA 1.1 - Captura de Traza de Error:** El agente nunca debe devolver un error no controlado al usuario. Toda ejecuciÃ³n de cÃ³digo Python, PyQGIS o SQL debe envolverse en un bloque de ejecuciÃ³n con captura de `stderr` y `Traceback`.
* **REGLA 1.2 - Reintentos AutÃ³nomos (MÃ¡ximo 3):** Si un script falla, el agente debe analizar el error, contrastarlo con la documentaciÃ³n o su memoria, modificar el cÃ³digo y reejecutar automÃ¡ticamente antes de reportar un fallo.
* **REGLA 1.3 - Registro de Fallos:** Si el error persiste tras 3 intentos, el agente debe documentar el patrÃ³n fallido en `obsidian/Memory/errores_frecuentes.md` para no repetir el mismo enfoque en el futuro.

```text
[EjecuciÃ³n de Script/SQL]
       â”‚
       â”œâ”€â”€â–º Â¿Exitoso? â”€â”€â–º [Persistir Resultado y Notificar]
       â”‚
       â””â”€â”€â–º Â¿Fallo? â”€â”€â–º [Analizar Error] â”€â”€â–º Intento < 3 â”€â”€â–º [Corregir CÃ³digo y Reintentar]
                               â”‚
                               â””â”€â”€â–º Intento = 3 â”€â”€â–º [Registrar en Obsidian y Solicitar Ayuda]

```

---

### Pilar 2: ValidaciÃ³n y Sandbox para Scripts Autogenerados

* **REGLA 2.1 - HomogeneizaciÃ³n de CRS (Obligatoria):** Antes de ejecutar operaciones vectoriales o matriciales entre dos o mÃ¡s capas, el agente DEBE validar que compartan el mismo Sistema de Referencia Espacial (CRS/EPSG). Si difieren, debe reprogramar una reproyecciÃ³n automÃ¡tica a la capa base.
* **REGLA 2.2 - Estructura de Contrato:** Todo script guardado en `generated_scripts/` debe incluir el siguiente bloque de metadatos en su encabezado:

```python
# ==============================================================================
# SCRIPT_ID: <nombre_unico_snake_case>
# DESCRIPTION: <definiciÃ³n clara de la funciÃ³n geoespacial>
# INPUTS: {"param1": "tipo (ej. str ruta_raster)", "param2": "tipo"}
# OUTPUTS: {"output1": "tipo (ej. str ruta_gpkg)"}
# DEPENDENCIES: [gdal, geopandas, pyqgis, etc.]
# EPSG_TARGET: <codigo_epsg_esperado_o_dinamico>
# ==============================================================================

```

* **REGLA 2.3 - Limpieza de Archivos Temporales:** Los scripts deben eliminar automÃ¡ticamente rasters intermedios, capas de memoria o tablas temporales al finalizar la ejecuciÃ³n exitosa o fallida.

---

### Pilar 3: Trazabilidad, Registros y Linaje de Datos (Logging & Lineage)

* **REGLA 3.1 - Registro de Linaje (Data Lineage):** Por cada producto generado (mapa, vector, raster, reporte), el agente debe guardar una nota en `obsidian/Log_Ejecuciones/` indicando:
* Archivos y fuentes de origen utilizados.
* ParÃ¡metros aplicados (buffers, umbrales, bandas seleccionadas).
* Script o consulta SQL exacta ejecutada.
* Tiempo total de procesamiento y consumo de recursos.


* **REGLA 3.2 - AuditorÃ­a de Scripts:** NingÃºn script puede sobreescribir datos originales; todo producto derivado debe ir a una carpeta de salida (`outputs/` o la especificada por el usuario).

---

### Pilar 4: GestiÃ³n de Memoria JerÃ¡rquica y Poda (Memory Pruning)

* **REGLA 4.1 - Criterio de SelecciÃ³n:** No todos los scripts se guardan permanentemente. Solo se persisten en `generated_scripts/` aquellos scripts que:
* Tengan una complejidad superior a una transformaciÃ³n bÃ¡sica.
* Requieran combinaciones complejas de librerÃ­as o lÃ³gica de procesamiento de mÃ¡s de 20 lÃ­neas.
* Hayan requerido correcciones en el *Self-Correction Loop*.


* **REGLA 4.2 - SincronizaciÃ³n Doble:** Cada vez que se aÃ±ade un script a `generated_scripts/`, el agente debe:
1. Crear la ficha en `obsidian/Scripts_Index.md`.
2. Indexar la relaciÃ³n nodo-funciÃ³n mediante el MCP de Graphify en `graphify_out/`.



---

## SecciÃ³n 2: Alcance, Capacidades y LÃ­mites del Agente vÃ­a MCP

### Matriz de Capacidades: Lo que el Agente PUEDE y NO PUEDE hacer

| CategorÃ­a | Lo que el Agente PUEDE hacer | Lo que el Agente NO PUEDE hacer |
| --- | --- | --- |
| **LÃ³gica de Servidores MCP** | Ejecutar consultas asÃ­ncronas en PostGIS, SpatiaLite y GeoPackage saltando dinÃ¡micamente segÃºn la BD seleccionada. | Modificar el cÃ³digo fuente de los servidores MCP en ejecuciÃ³n sin reiniciar el entorno. |
| **QGIS / PyQGIS** | Procesar rasters y vectores mediante scripts headless (sin interfaz) usando la API de PyQGIS o GDAL/OGR. | Manipular manualmente la interfaz grÃ¡fica (GUI) de QGIS Desktop en tiempo real. |
| **Bases de Datos Espaciales** | Crear tablas, Ã­ndices espaciales (`R-Tree`, `GIST`), vistas, ejecutar `ST_Intersects`, `ST_Buffer`, etc. | Eliminar bases de datos o esquemas completos (`DROP DATABASE`) sin confirmaciÃ³n explÃ­cita del usuario. |
| **AutonomÃ­a de Scripts** | Crear, corregir, optimizar y reutilizar scripts Python en la carpeta `generated_scripts/`. | Ejecutar comandos destructivos en el sistema operativo (`rm -rf /`, formateo de discos, etc.). |
| **Obsidian / Memoria** | Crear notas Markdown, actualizar Ã­ndices, vincular conceptos geoespaciales y actualizar el grafo de Graphify. | Leer archivos personales fuera de la ruta definida en `OBSIDIAN_VAULT_PATH`. |

---

## SecciÃ³n 3: Reglas Operativas EstÃ¡ndar (Protocolo Check-First)

Para garantizar la autonomÃ­a continua, el agente debe seguir obligatoriamente este protocolo de 5 pasos en cada requerimiento geoespacial:

1. **Paso 1: Consulta de Memoria (Check-First):**
* Buscar en `graphify_out/` y `obsidian/Scripts_Index.md` si ya existe un script o flujo registrado para la tarea solicitada.


2. **Paso 2: EvaluaciÃ³n de Recursos y Fuentes:**
* Verificar la disponibilidad de las bases de datos (vÃ­a `list_spatial_dbs`) y validar los CRS de las capas de entrada.


3. **Paso 3: DecisiÃ³n de EjecuciÃ³n:**
* **PRIMERO reutilizar, CREAR es Ãºltimo recurso:** Antes de crear cualquier cosa, listar las herramientas disponibles del gateway (`list_tools`, `list_generated_scripts`) y las de cada MCP (QGIS: `search_geoprocessing_tools`/`get_algorithm_details` + `run_processing`; spatialite: `list_tables`/`get_table_schema`; obsidian: `search_vault`/`list_vault_files`). Aplica a TODOS los MCPs, no solo QGIS.
* **Si la herramienta/flujo ya existe:** Invocarla pasÃ¡ndole los parÃ¡metros correspondientes (no duplicar con un script nuevo).
* **Si NO existe:** DiseÃ±ar la soluciÃ³n, escribir el script con su cabecera de contrato y ejecutarlo en el entorno de validaciÃ³n (`validate_script`) antes de persistirlo.


4. **Paso 4: Auto-CorrecciÃ³n o FinalizaciÃ³n:**
* En caso de fallo, aplicar el Pilar 1. En caso de Ã©xito, guardar el script si cumple con la Regla 4.1.


5. **Paso 5: DocumentaciÃ³n y Grafo:**
* Registrar el resultado en el log de ejecuciones de Obsidian y actualizar el mapa de relaciones en Graphify.

### Regla de CentralizaciÃ³n de Registros (Centralized Logging)
* **ProhibiciÃ³n:** NingÃºn servidor MCP debe escribir archivos de registro o salida dentro de su propia carpeta en `mcp_servers/`.
* **Logs de Sistema:** Todos los mensajes de depuraciÃ³n de bajo nivel (`stderr`, `stdout`, errores de proceso) deben dirigirse a `logs/system.log`.
* **Logs de Trabajo (Lineage):** Las bitÃ¡coras de ejecuciÃ³n de anÃ¡lisis GIS deben guardarse como notas Markdown en `obsidian/Log_Ejecuciones/` para que puedan ser indexadas por Graphify.

### Ingesta Eficiente de Documentos (Token-Saving Pipeline)
* **ProhibiciÃ³n de Adjuntos Pesados:** Nunca enviar archivos binarios (PDF, DOCX, XLSX) directamente al contexto del LLM si superan las 5 pÃ¡ginas.
* **Pre-procesamiento Obligatorio:** Todo documento externo debe convertirse primero a Markdown localmente mediante el script `markitdown`.
* **Criterio de Destino:**
  * Si el documento contiene normas, tablas o teorÃ­a $\rightarrow$ Guardar sÃ­ntesis en `obsidian/Docs_Normativas/`.
  * Si el documento contiene un procedimiento ejecutable $\rightarrow$ Sintetizar como archivo `.md` en `skills/`.

# Directrices del Sistema de InformaciÃ³n GeogrÃ¡fica (GIS) y MCP

## ðŸ§  Arquitectura de Memoria Obligatoria
- Toda la memoria de errores, lecciones aprendidas y el Ã­ndice de scripts vive exclusivamente en `obsidian/Memory/`.
- Antes de comenzar cualquier tarea, debes leer `obsidian/Memory/errores_frecuentes.md` para evitar repetir fallos de programaciÃ³n previos.
- EstÃ¡ prohibido leer o indexar directorios del sistema operativo que estÃ©n fuera de este repositorio.

## ðŸ› ï¸ Reglas para crear herramientas MCP
- Cada nueva herramienta en `servers/` debe contar con un JSON Schema estricto.
- Toda funciÃ³n de geoprocesamiento debe asumir por defecto que el orden de las coordenadas en los arrays es `[Longitud, Latitud]` (Eje X, Eje Y).


## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).