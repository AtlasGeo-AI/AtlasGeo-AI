## INSTRUCCIÓN DE CONFIGURACIÓN AUTOMÁTICA Y RUTAS (.env / MCP JSON)

### 1. Gestión de Rutas y Variables de Entorno (.env)
* **Carga Dinámica:** Los servidores MCP deben resolver sus rutas utilizando la librería `python-dotenv` para cargar el archivo `.env` raíz.
* **Fallbacks Relativos:** Si una variable del `.env` no está definida, se debe calcular la ruta de forma relativa a la raíz del repositorio usando `pathlib.Path`:
  ```python
  BASE_DIR = Path(__file__).resolve().parent.parent
  SKILLS_PATH = os.getenv("SKILLS_PATH", str(BASE_DIR / "skills"))
  SCRIPTS_PATH = os.getenv("SCRIPTS_PATH", str(BASE_DIR / "generated_scripts"))
  OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(BASE_DIR / "vault_obsidian"))
  GRAPHIFY_OUT_PATH = os.getenv("GRAPHIFY_OUT_PATH", str(BASE_DIR / "graphify_out"))
  ```
* **Carpetas por Defecto (versionadas):** Las carpetas runtime ya están creadas en el repositorio (con `.gitkeep`). NUNCA se crean ni se eliminan automáticamente:
  ```
  generated_scripts/{qgis,executor,spatialite,obsidian,graphify,postgis}/   # Scripts del LLM por servidor
  logs/                                                                    # Logs centralizados (qgis.log, etc.)
  vault_obsidian/.obsidian/                                                # CEREBRO — notas y memoria del agente
  vault_obsidian/Log_Ejecuciones/                                          # Bitácora de ejecuciones (lineage)
  vault_obsidian/Memory/                                                   # Lecciones aprendidas, errores frecuentes
  vault_obsidian/Scripts_Index/                                            # Índice de scripts generados
  graphify-out/                                                            # Grafo de conocimiento (solo runtime, no versionado)
  ```
* **Configs MCP (setup.py):** `python setup.py` NO crea archivos. Solo MUESTRA el JSON de configuración para cada cliente LLM (claude, opencode, cursor, antigravity) con rutas absolutas resueltas. Copia y pega el JSON en el cliente según la ruta indicada.
* **Repo Limpio:** El contenido runtime (scripts generados, logs, notas) está en `.gitignore` — solo se versionan las carpetas con `.gitkeep`. NUNCA subas archivos de contenido runtime al repositorio.
* **Dónde guardar cada cosa:**
  * Script generado por el LLM → `generated_scripts/<servidor_mcp>/` (ej. un script NDVI del servidor QGIS → `generated_scripts/qgis/`)
  * Nota/memoria nueva → `vault_obsidian/.obsidian/`
  * Bitácora de ejecución → `vault_obsidian/Log_Ejecuciones/`
  * Errores frecuentes → `vault_obsidian/Memory/errores_frecuentes.md`
  * Índice de scripts → `vault_obsidian/Scripts_Index/`
* **Logs Centralizados:** Todos los servidores MCP escriben en `logs/` de la raíz (cada uno su archivo: `qgis.log`, `spatialite.log`, etc.) vía `mcp_servers.get_logger(name, server_name=...)`. Prohibido escribir logs dentro de `mcp_servers/`.
* **Grafo Automático:** Tras cualquier modificación de código, ejecutar `graphify update .` para mantener `graphify_out/` actualizado.

# Manual Operativo y Reglas del Agente Geoespacial

## Seccion 1: Los 4 Pilares Críticos de Autonomía

### Pilar 1: Bucle de Auto-Evaluación y Corrección (Self-Correction Loop)

* **REGLA 1.1 - Captura de Traza de Error:** El agente nunca debe devolver un error no controlado al usuario. Toda ejecución de código Python, PyQGIS o SQL debe envolverse en un bloque de ejecución con captura de `stderr` y `Traceback`.
* **REGLA 1.2 - Reintentos Autónomos (Máximo 3):** Si un script falla, el agente debe analizar el error, contrastarlo con la documentación o su memoria, modificar el código y reejecutar automáticamente antes de reportar un fallo.
* **REGLA 1.3 - Registro de Fallos:** Si el error persiste tras 3 intentos, el agente debe documentar el patrón fallido en `vault_obsidian/Memory/errores_frecuentes.md` para no repetir el mismo enfoque en el futuro.

```text
[Ejecución de Script/SQL]
       │
       ├──► ¿Exitoso? ──► [Persistir Resultado y Notificar]
       │
       └──► ¿Fallo? ──► [Analizar Error] ──► Intento < 3 ──► [Corregir Código y Reintentar]
                               │
                               └──► Intento = 3 ──► [Registrar en Obsidian y Solicitar Ayuda]

```

---

### Pilar 2: Validación y Sandbox para Scripts Autogenerados

* **REGLA 2.1 - Homogeneización de CRS (Obligatoria):** Antes de ejecutar operaciones vectoriales o matriciales entre dos o más capas, el agente DEBE validar que compartan el mismo Sistema de Referencia Espacial (CRS/EPSG). Si difieren, debe reprogramar una reproyección automática a la capa base.
* **REGLA 2.2 - Estructura de Contrato:** Todo script guardado en `generated_scripts/` debe incluir el siguiente bloque de metadatos en su encabezado:

```python
# ==============================================================================
# SCRIPT_ID: <nombre_unico_snake_case>
# DESCRIPTION: <definición clara de la función geoespacial>
# INPUTS: {"param1": "tipo (ej. str ruta_raster)", "param2": "tipo"}
# OUTPUTS: {"output1": "tipo (ej. str ruta_gpkg)"}
# DEPENDENCIES: [gdal, geopandas, pyqgis, etc.]
# EPSG_TARGET: <codigo_epsg_esperado_o_dinamico>
# ==============================================================================

```

* **REGLA 2.3 - Limpieza de Archivos Temporales:** Los scripts deben eliminar automáticamente rasters intermedios, capas de memoria o tablas temporales al finalizar la ejecución exitosa o fallida.

---

### Pilar 3: Trazabilidad, Registros y Linaje de Datos (Logging & Lineage)

* **REGLA 3.1 - Registro de Linaje (Data Lineage):** Por cada producto generado (mapa, vector, raster, reporte), el agente debe guardar una nota en `vault_obsidian/Log_Ejecuciones/` indicando:
* Archivos y fuentes de origen utilizados.
* Parámetros aplicados (buffers, umbrales, bandas seleccionadas).
* Script o consulta SQL exacta ejecutada.
* Tiempo total de procesamiento y consumo de recursos.


* **REGLA 3.2 - Auditoría de Scripts:** Ningún script puede sobreescribir datos originales; todo producto derivado debe ir a una carpeta de salida (`outputs/` o la especificada por el usuario).

---

### Pilar 4: Gestión de Memoria Jerárquica y Poda (Memory Pruning)

* **REGLA 4.1 - Criterio de Selección:** No todos los scripts se guardan permanentemente. Solo se persisten en `generated_scripts/` aquellos scripts que:
* Tengan una complejidad superior a una transformación básica.
* Requieran combinaciones complejas de librerías o lógica de procesamiento de más de 20 líneas.
* Hayan requerido correcciones en el *Self-Correction Loop*.


* **REGLA 4.2 - Sincronización Doble:** Cada vez que se añade un script a `generated_scripts/`, el agente debe:
1. Crear la ficha en `vault_obsidian/Scripts_Index.md`.
2. Indexar la relación nodo-función mediante el MCP de Graphify en `graphify_out/`.



---

## Sección 2: Alcance, Capacidades y Límites del Agente vía MCP

### Matriz de Capacidades: Lo que el Agente PUEDE y NO PUEDE hacer

| Categoría | Lo que el Agente PUEDE hacer | Lo que el Agente NO PUEDE hacer |
| --- | --- | --- |
| **Lógica de Servidores MCP** | Ejecutar consultas asíncronas en PostGIS, SpatiaLite y GeoPackage saltando dinámicamente según la BD seleccionada. | Modificar el código fuente de los servidores MCP en ejecución sin reiniciar el entorno. |
| **QGIS / PyQGIS** | Procesar rasters y vectores mediante scripts headless (sin interfaz) usando la API de PyQGIS o GDAL/OGR. | Manipular manualmente la interfaz gráfica (GUI) de QGIS Desktop en tiempo real. |
| **Bases de Datos Espaciales** | Crear tablas, índices espaciales (`R-Tree`, `GIST`), vistas, ejecutar `ST_Intersects`, `ST_Buffer`, etc. | Eliminar bases de datos o esquemas completos (`DROP DATABASE`) sin confirmación explícita del usuario. |
| **Autonomía de Scripts** | Crear, corregir, optimizar y reutilizar scripts Python en la carpeta `generated_scripts/`. | Ejecutar comandos destructivos en el sistema operativo (`rm -rf /`, formateo de discos, etc.). |
| **Obsidian / Memoria** | Crear notas Markdown, actualizar índices, vincular conceptos geoespaciales y actualizar el grafo de Graphify. | Leer archivos personales fuera de la ruta definida en `OBSIDIAN_VAULT_PATH`. |

---

## Sección 3: Reglas Operativas Estándar (Protocolo Check-First)

Para garantizar la autonomía continua, el agente debe seguir obligatoriamente este protocolo de 5 pasos en cada requerimiento geoespacial:

1. **Paso 1: Consulta de Memoria (Check-First):**
* Buscar en `graphify_out/` y `vault_obsidian/Scripts_Index.md` si ya existe un script o flujo registrado para la tarea solicitada.


2. **Paso 2: Evaluación de Recursos y Fuentes:**
* Verificar la disponibilidad de las bases de datos (vía `list_spatial_dbs`) y validar los CRS de las capas de entrada.


3. **Paso 3: Decisión de Ejecución:**
* **PRIMERO reutilizar, CREAR es último recurso:** Antes de crear cualquier cosa, listar las herramientas disponibles del gateway (`list_tools`, `list_generated_scripts`) y las de cada MCP (QGIS: `search_geoprocessing_tools`/`get_algorithm_details` + `run_processing`; spatialite: `list_tables`/`get_table_schema`; obsidian: `search_vault`/`list_vault_files`). Aplica a TODOS los MCPs, no solo QGIS.
* **Si la herramienta/flujo ya existe:** Invocarla pasándole los parámetros correspondientes (no duplicar con un script nuevo).
* **Si NO existe:** Diseñar la solución, escribir el script con su cabecera de contrato y ejecutarlo en el entorno de validación (`validate_script`) antes de persistirlo.


4. **Paso 4: Auto-Corrección o Finalización:**
* En caso de fallo, aplicar el Pilar 1. En caso de éxito, guardar el script si cumple con la Regla 4.1.


5. **Paso 5: Documentación y Grafo:**
* Registrar el resultado en el log de ejecuciones de Obsidian y actualizar el mapa de relaciones en Graphify.

### Regla de Centralización de Registros (Centralized Logging)
* **Prohibición:** Ningún servidor MCP debe escribir archivos de registro o salida dentro de su propia carpeta en `mcp_servers/`.
* **Logs de Sistema:** Todos los mensajes de depuración de bajo nivel (`stderr`, `stdout`, errores de proceso) deben dirigirse a `logs/system.log`.
* **Logs de Trabajo (Lineage):** Las bitácoras de ejecución de análisis GIS deben guardarse como notas Markdown en `vault_obsidian/Log_Ejecuciones/` para que puedan ser indexadas por Graphify.

### Ingesta Eficiente de Documentos (Token-Saving Pipeline)
* **Prohibición de Adjuntos Pesados:** Nunca enviar archivos binarios (PDF, DOCX, XLSX) directamente al contexto del LLM si superan las 5 páginas.
* **Pre-procesamiento Obligatorio:** Todo documento externo debe convertirse primero a Markdown localmente mediante el script `markitdown`.
* **Criterio de Destino:**
  * Si el documento contiene normas, tablas o teoría $\rightarrow$ Guardar síntesis en `vault_obsidian/Docs_Normativas/`.
  * Si el documento contiene un procedimiento ejecutable $\rightarrow$ Sintetizar como archivo `.md` en `skills/`.

# Directrices del Sistema de Información Geográfica (GIS) y MCP

## 🧠 Arquitectura de Memoria Obligatoria
- Toda la memoria de errores, lecciones aprendidas y el índice de scripts vive exclusivamente en `vault_obsidian/Memory/`.
- Antes de comenzar cualquier tarea, debes leer `vault_obsidian/Memory/errores_frecuentes.md` para evitar repetir fallos de programación previos.
- Está prohibido leer o indexar directorios del sistema operativo que estén fuera de este repositorio.

## 🛠️ Reglas para crear herramientas MCP
- Cada nueva herramienta en `servers/` debe contar con un JSON Schema estricto.
- Toda función de geoprocesamiento debe asumir por defecto que el orden de las coordenadas en los arrays es `[Longitud, Latitud]` (Eje X, Eje Y).


## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).