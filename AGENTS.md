## INSTRUCCION DE CONFIGURACION AUTOMATICA Y RUTAS (.env / MCP JSON)

### 1. Gestion de Rutas y Variables de Entorno (.env)
* **Carga Dinamica:** Los servidores MCP deben resolver sus rutas utilizando la libreria `python-dotenv` para cargar el archivo `.env` raiz.
* **Fallbacks Relativos:** Si una variable del `.env` no esta definida, se debe calcular la ruta relativa al perfil del usuario (`~/.atlasai`, via `atlas_ai.paths.user_home()`) o a la raiz del repositorio:
  ```python
  from atlas_ai.paths import generated_scripts_dir, logs_dir, user_home
  SCRIPTS_PATH = os.getenv("SCRIPTS_PATH", str(generated_scripts_dir()))          # ~/.atlasai/generated_scripts
  OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(BASE_DIR / "obsidian"))
  GRAPHIFY_OUT_PATH = os.getenv("GRAPHIFY_OUT_PATH", str(BASE_DIR / "graphify_out"))
  ```
* **Carpetas Runtime (NO versionadas):** El contenido runtime vive en `~/.atlasai/` y dentro del vault de Obsidian. Las carpetas versionadas en el repo se mantienen con `.gitkeep`/`_indice_*.md`. NUNCA se crean ni eliminan carpetas automaticamente:
  ```
  ~/.atlasai/                                                     # Perfil del usuario (runtime, no versionado)
  ~/.atlasai/generated_scripts/{qgis,executor,spatialite,obsidian,graphify,postgis}/   # Scripts del LLM por servidor
  ~/.atlasai/logs/                                                # Logs centralizados (qgis.log, etc.)
  ~/.atlasai/graphify/                                            # Raiz de graphify del perfil (grafo + skills LLM)
  ~/.atlasai/graphify/graphify-out/                               # Grafo de conocimiento (solo runtime, no versionado)
  ~/.atlasai/.graphifyignore                                      # Solo indexa generated_scripts, mcps, skills
  obsidian/                                                       # Boveda Obsidian (versionada solo estructura)
  obsidian/AtlasAI/Logs/                                          # Bitacora de ejecuciones (lineage)
  obsidian/AtlasAI/Memoria/                                       # Lecciones aprendidas, errores frecuentes
  obsidian/AtlasAI/Scripts/                                       # Indice de scripts generados
  obsidian/AtlasAI/Docs/                                          # Documentos ingeridos (MarkItDown)
  ```
* **Configs MCP (setup.py):** `python setup.py` NO crea archivos. Solo MUESTRA el JSON de configuracion para cada cliente LLM (claude, opencode, cursor, antigravity) con rutas absolutas resueltas. Copia y pega el JSON en el cliente segun la ruta indicada.
* **Repo Limpio:** El contenido runtime (scripts generados, logs, notas) esta en `.gitignore` - solo se versionan las carpetas con `.gitkeep`/indices. NUNCA subas archivos de contenido runtime al repositorio.
* **Donde guardar cada cosa:**
  * Script generado por el LLM -> `~/.atlasai/generated_scripts/<servidor_mcp>/` (ej. un script NDVI del servidor QGIS -> `~/.atlasai/generated_scripts/qgis/`)
  * Nota/memoria nueva -> `obsidian/AtlasAI/Memoria/`
  * Bitacora de ejecucion -> `obsidian/AtlasAI/Logs/`
  * Errores frecuentes -> `obsidian/AtlasAI/Memoria/errores_frecuentes.md`
  * Indice de scripts -> `obsidian/AtlasAI/Scripts/`
* **Logs Centralizados:** Todos los servidores MCP escriben en `~/.atlasai/logs/` (cada uno su archivo: `qgis.log`, `spatialite.log`, etc.) via `mcp_servers.get_logger(name, server_name=...)`. Prohibido escribir logs dentro de `mcp_servers/`.
* **Grafo Automatico:** Tras cualquier modificacion de codigo, ejecutar `graphify update ~/.atlasai` para mantener `~/.atlasai/graphify/graphify-out/` actualizado (solo rastrea generated_scripts, mcps y skills via `.graphifyignore`).

# Manual Operativo y Reglas del Agente Geoespacial

## Seccion 1: Los 4 Pilares Criticos de Autonomia

### Pilar 1: Bucle de Auto-Evaluacion y Correccion (Self-Correction Loop)

* **REGLA 1.1 - Captura de Traza de Error:** El agente nunca debe devolver un error no controlado al usuario. Toda ejecucion de codigo Python, PyQGIS o SQL debe envolverse en un bloque de ejecucion con captura de `stderr` y `Traceback`.
* **REGLA 1.2 - Reintentos Autonomos (Maximo 3):** Si un script falla, el agente debe analizar el error, contrastarlo con la documentacion o su memoria, modificar el codigo y reejecutar automaticamente antes de reportar un fallo.
* **REGLA 1.3 - Registro de Fallos:** Si el error persiste tras 3 intentos, el agente debe documentar el patron fallido en `obsidian/AtlasAI/Memoria/errores_frecuentes.md` para no repetir el mismo enfoque en el futuro.

```text
[Ejecucion de Script/SQL]
       |
       |---> Exitoso? ---> [Persistir Resultado y Notificar]
       |
       `---> Fallo? ---> [Analizar Error] ---> Intento < 3 ---> [Corregir Codigo y Reintentar]
                               |
                               `---> Intento = 3 ---> [Registrar en Obsidian y Solicitar Ayuda]

```

---

### Pilar 2: Validacion y Sandbox para Scripts Autogenerados

* **REGLA 2.1 - Homogeneizacion de CRS (Obligatoria):** Antes de ejecutar operaciones vectoriales o matriciales entre dos o mas capas, el agente DEBE validar que compartan el mismo Sistema de Referencia Espacial (CRS/EPSG). Si difieren, debe reprogramar una reproyeccion automatica a la capa base.
* **REGLA 2.2 - Estructura de Contrato:** Todo script guardado en `generated_scripts/` debe incluir el siguiente bloque de metadatos en su encabezado:

```python
# ==============================================================================
# SCRIPT_ID: <nombre_unico_snake_case>
# DESCRIPTION: <definicion clara de la funcion geoespacial>
# INPUTS: {"param1": "tipo (ej. str ruta_raster)", "param2": "tipo"}
# OUTPUTS: {"output1": "tipo (ej. str ruta_gpkg)"}
# DEPENDENCIES: [gdal, geopandas, pyqgis, etc.]
# EPSG_TARGET: <codigo_epsg_esperado_o_dinamico>
# ==============================================================================

```

* **REGLA 2.3 - Limpieza de Archivos Temporales:** Los scripts deben eliminar automaticamente rasters intermedios, capas de memoria o tablas temporales al finalizar la ejecucion exitosa o fallida.

---

### Pilar 3: Trazabilidad, Registros y Linaje de Datos (Logging & Lineage)

* **REGLA 3.1 - Registro de Linaje (Data Lineage):** Por cada producto generado (mapa, vector, raster, reporte), el agente debe guardar una nota en `obsidian/AtlasAI/Logs/` indicando:
* Archivos y fuentes de origen utilizados.
* Parametros aplicados (buffers, umbrales, bandas seleccionadas).
* Script o consulta SQL exacta ejecutada.
* Tiempo total de procesamiento y consumo de recursos.


* **REGLA 3.2 - Auditoria de Scripts:** Ningun script puede sobreescribir datos originales; todo producto derivado debe ir a una carpeta de salida (`outputs/` o la especificada por el usuario).

---

### Pilar 4: Gestion de Memoria Jerarquica y Poda (Memory Pruning)

* **REGLA 4.1 - Criterio de Seleccion:** No todos los scripts se guardan permanentemente. Solo se persisten en `generated_scripts/` aquellos scripts que:
* Tengan una complejidad superior a una transformacion basica.
* Requieran combinaciones complejas de librerias o logica de procesamiento de mas de 20 lineas.
* Hayan requerido correcciones en el *Self-Correction Loop*.


* **REGLA 4.2 - Sincronizacion Doble:** Cada vez que se anade un script a `generated_scripts/`, el agente debe:
1. Crear la ficha en `obsidian/AtlasAI/Scripts/`.
2. Indexar la relacion nodo-funcion mediante el MCP de Graphify en `graphify_out/`.



---

## Seccion 2: Alcance, Capacidades y Limites del Agente via MCP

### Matriz de Capacidades: Lo que el Agente PUEDE y NO PUEDE hacer

| Categoria | Lo que el Agente PUEDE hacer | Lo que el Agente NO PUEDE hacer |
| --- | --- | --- |
| **Logica de Servidores MCP** | Ejecutar consultas asincronas en PostGIS, SpatiaLite y GeoPackage saltando dinamicamente segun la BD seleccionada. | Modificar el codigo fuente de los servidores MCP en ejecucion sin reiniciar el entorno. |
| **QGIS / PyQGIS** | Procesar rasters y vectores mediante scripts headless (sin interfaz) usando la API de PyQGIS o GDAL/OGR. | Manipular manualmente la interfaz grafica (GUI) de QGIS Desktop en tiempo real. |
| **Bases de Datos Espaciales** | Crear tablas, indices espaciales (`R-Tree`, `GIST`), vistas, ejecutar `ST_Intersects`, `ST_Buffer`, etc. | Eliminar bases de datos o esquemas completos (`DROP DATABASE`) sin confirmacion explicita del usuario. |
| **Autonomia de Scripts** | Crear, corregir, optimizar y reutilizar scripts Python en la carpeta `generated_scripts/`. | Ejecutar comandos destructivos en el sistema operativo (`rm -rf /`, formateo de discos, etc.). |
| **Obsidian / Memoria** | Crear notas Markdown, actualizar indices, vincular conceptos geoespaciales y actualizar el grafo de Graphify. | Leer archivos personales fuera de la ruta definida en `OBSIDIAN_VAULT_PATH`. |

---

## Seccion 3: Reglas Operativas Estandar (Protocolo Check-First)

Para garantizar la autonomia continua, el agente debe seguir obligatoriamente este protocolo de 5 pasos en cada requerimiento geoespacial:

1. **Paso 1: Consulta de Memoria (Check-First):**
* Buscar en `graphify_out/` y `obsidian/AtlasAI/Scripts/` si ya existe un script o flujo registrado para la tarea solicitada.


2. **Paso 2: Evaluacion de Recursos y Fuentes:**
* Verificar la disponibilidad de las bases de datos (via `list_spatial_dbs`) y validar los CRS de las capas de entrada.


3. **Paso 3: Decision de Ejecucion:**
* **PRIMERO reutilizar, CREAR es ultimo recurso:** Antes de crear cualquier cosa, listar las herramientas disponibles del gateway (`list_tools`, `list_generated_scripts`) y las de cada MCP (QGIS: `search_geoprocessing_tools`/`get_algorithm_details` + `run_processing`; spatialite: `list_tables`/`get_table_schema`; obsidian: `search_vault`/`list_vault_files`). Aplica a TODOS los MCPs, no solo QGIS.
* **Si la herramienta/flujo ya existe:** Invocarla pasandole los parametros correspondientes (no duplicar con un script nuevo).
* **Si NO existe:** Disenar la solucion, escribir el script con su cabecera de contrato y ejecutarlo en el entorno de validacion (`validate_script`) antes de persistirlo.


4. **Paso 4: Auto-Correccion o Finalizacion:**
* En caso de fallo, aplicar el Pilar 1. En caso de exito, guardar el script si cumple con la Regla 4.1.


5. **Paso 5: Documentacion y Grafo:**
* Registrar el resultado en el log de ejecuciones de Obsidian y actualizar el mapa de relaciones en Graphify.

### Regla de Centralizacion de Registros (Centralized Logging)
* **Prohibicion:** Ningun servidor MCP debe escribir archivos de registro o salida dentro de su propia carpeta en `mcp_servers/`.
* **Logs de Sistema:** Todos los mensajes de depuracion de bajo nivel (`stderr`, `stdout`, errores de proceso) deben dirigirse a `~/.atlasai/logs/system.log`.
* **Logs de Trabajo (Lineage):** Las bitacoras de ejecucion de analisis GIS deben guardarse como notas Markdown en `obsidian/AtlasAI/Logs/` para que puedan ser indexadas por Graphify.

### Ingesta Eficiente de Documentos (Token-Saving Pipeline)
* **Prohibicion de Adjuntos Pesados:** Nunca enviar archivos binarios (PDF, DOCX, XLSX) directamente al contexto del LLM si superan las 5 paginas.
* **Pre-procesamiento Obligatorio:** Todo documento externo debe convertirse primero a Markdown localmente mediante el script `markitdown`.
* **Criterio de Destino:**
  * Si el documento contiene normas, tablas o teoria -> Guardar sintesis en `obsidian/AtlasAI/Docs/`.
  * Si el documento contiene un procedimiento ejecutable -> Sintetizar como archivo `.md` en `~/.atlasai/skills/`.

# Arquitectura de los Dos Cerebros (obligatoria)
- AtlasAI tiene DOS cerebros: el **BASE** (`obsidian/AtlasAI/`, la bóveda de Obsidian, conocimiento del desarrollador, versionado) y el de **APRENDIZAJE** (`~/.atlasai/brain_learning/`, conocimiento del usuario, no versionado).
- Guia completa: `obsidian/AtlasAI/Docs/cerebros.md` (LEERLA antes de persistir conocimiento).
- **MODO DE GUARDADO (obligatorio):**
  - **development** (default tras `init`): los scripts que el LLM valida en el sandbox se guardan en el cerebro **BASE** (`obsidian/AtlasAI/Scripts/`). Así se entrena el conocimiento que se sube a producción.
  - **production**: el cerebro BASE es SOLO LECTURA (no guarda nada). Todo lo aprendido se guarda en el cerebro de **APRENDIZAJE** (`~/.atlasai/brain_learning/scripts/`).
- El gateway registra cada script persistido en el `_indice_scripts.json` del cerebro de escritura (según modo). Cambiar modo con `atlas-ai brains mode development|production` (o env `ATLAS_AI_MODE=dev|prod`).
- Para subir el cerebro entrenado a producción: `atlas-ai brains export <destino.zip>` (empaqueta el BASE) → `atlas-ai brains import <origen.zip>` en el entorno destino.
- El cerebro BASE solo lo modifica el desarrollador.

# Directrices del Sistema de Informacion Geografica (GIS) y MCP

## Arquitectura de Memoria Obligatoria
- Toda la memoria de errores, lecciones aprendidas y el indice de scripts vive exclusivamente en `obsidian/AtlasAI/Memoria/`.
- Antes de comenzar cualquier tarea, debes leer `obsidian/AtlasAI/Memoria/errores_frecuentes.md` para evitar repetir fallos de programacion previos.
- Esta prohibido leer o indexar directorios del sistema operativo que esten fuera de este repositorio.

## Reglas para crear herramientas MCP
- Cada nueva herramienta en `servers/` debe contar con un JSON Schema estricto.
- Toda funcion de geoprocesamiento debe asumir por defecto que el orden de las coordenadas en los arrays es `[Longitud, Latitud]` (Eje X, Eje Y).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
