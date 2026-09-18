# errores_frecuentes

> gateway, supervisor, reconexion, backoff, circuit breaker, orden de operaciones

**2026-09-16 — Los MCPs "builtin" pueden ser vendoring de terceros con licencia propia.**
`atlas_ai/builtin_mcps/arcgispro/` resultó ser `arcgis-mcp-bridge` de un autor
externo ("muend"), Apache-2.0, publicado en GitHub/PyPI/Glama/Smithery — no código
propio de AtlasAI. Antes de cualquier pedido de "quitar la atribución"/"que no se
parezca al original"/"hacerlo mío", hay que verificar `LICENSE`/`CITATION.cff`/
`pyproject.toml` (`authors=`) del directorio: si hay una licencia de terceros
(Apache/MIT/BSD/GPL) that exige conservar avisos de copyright, remover esa
atribución mientras se conserva el código es una violación de licencia y
equivale a plagio — no es una limpieza legítima de vendoring, sin importar quién
lo pida. La alternativa correcta y legal es (a) mantener la atribución y seguir
extendiendo el código (uso normal de open source), o (b) si de verdad se quiere
"sin nada de terceros", escribir una implementación 100% nueva desde cero, sin
leer/parafrasear el código original (ni siquiera vía `git log`/`git show` sobre
el historial borrado — hay que instruir explícitamente evitarlo si se delega a un
agente), basada solo en conocimiento público/factual (nombres de API del
fabricante, patrones de arquitectura genéricos) — ver
`obsidian/AtlasAI/Logs/20260916_arcgis_rewrite_workflow_view_y_limpieza.md`.

**2026-09-16 — `load_dotenv()` a nivel de módulo NO se re-ejecuta con un "reload".**
`atlas_ai/gateway/config.py` carga `.env` con `load_dotenv(repo_root() / ".env")` a
nivel de módulo (se ejecuta una sola vez, cuando Python importa el módulo por
primera vez — reimportarlo después no vuelve a correr ese código porque Python
cachea módulos en `sys.modules`). `Gateway.reload()` (la tool `atlas_reload`) volvía
a llamar `get_server_registry()` pero eso NO releía `.env` — solo lee `os.environ`,
que ya estaba "congelado" con el snapshot del arranque del proceso. Síntoma real:
el usuario corrió `atlas-ai install arcgis` (escribe `ARCPY_PYTHON_PATH` en `.env`)
con un gateway YA CONECTADO a su cliente LLM desde antes — el LLM reportó "ArcGIS
Pro no está activo" pese a que la app estaba abierta (irrelevante: el MCP no
depende de que la GUI esté abierta, depende de que el PROCESO del gateway haya
visto la variable de entorno al arrancar). **Lección:** cualquier función de
"recargar en caliente" que dependa de variables de entorno debe forzar
`load_dotenv(ruta, override=True)` explícitamente antes de re-leer la config —
nunca asumir que reimportar/re-llamar un módulo vuelve a ejecutar su código de
nivel de módulo.
**Segunda vuelta del mismo bug, más sutil:** arreglar solo el `load_dotenv` no
bastó. `ManagedProcess.start()` pasa a cada subproceso `{**os.environ.copy(),
**spec.env}` — el proceso hijo hereda TODO `os.environ`, no solo lo explícito en
`ServerSpec.env`. Variables como `ARCGIS_MCP_ALLOWED_ROOTS` nunca aparecen en
`spec.env` (solo viajan por herencia), así que comparar `ServerSpec` antes/después
de un reload NUNCA detecta que cambiaron — los specs son idénticos aunque el valor
real que heredaría el subproceso sea distinto. El fix correcto no es comparar
specs: hay que snapshot-ear `os.environ` para las claves de `.env` ANTES de
`load_dotenv(override=True)` y comparar después; si cualquiera cambió, reiniciar
TODOS los backends ya corriendo (no intentar adivinar cuál depende de qué
variable — es más simple y correcto que un mapeo variable→backend). **Lección
general:** cuando un valor viaja por herencia de entorno de proceso en vez de
por un campo explícito de configuración, comparar el objeto de configuración NO
sirve para detectar el cambio — hay que comparar el entorno mismo. Fix final en
`atlas_ai/main.py::Gateway.reload()`, verificado con el Gateway real: arranca
con un valor viejo/vacío, se cambia `.env`, se llama `reload()`, y el backend
(`arcgispro`) queda con el valor nuevo sin reiniciar el proceso.

**2026-09-16 — Callback de reconexión invocado ANTES de reiniciar el recurso (orden de operaciones).**
En `atlas_ai/gateway/process.py`, `ManagedProcess.supervise()` llamaba a `on_exit(rc)`
(que reconecta el `BackendClient` MCP) ANTES de reiniciar el subproceso con
`self.start()`. El intento de reconexión siempre golpeaba el proceso ya muerto
(stdout en EOF), fallaba de inmediato, y el error quedaba silenciado por un
`contextlib.suppress(Exception)` en la capa de arriba (`main.py`) — así que nunca se
veía el fallo en logs obvios. Resultado: cualquier backend MCP que crasheara UNA vez
quedaba huérfano del router para siempre, aunque el proceso subyacente se hubiera
reiniciado bien. Sin backoff/retry tampoco había una segunda oportunidad.
**Lección:** en cualquier bucle supervisor/reinicio (`while: esperar caída -> notificar
-> reiniciar`), el orden correcto es SIEMPRE reiniciar el recurso primero y notificar
después con una bandera explícita (`restarted: bool`) — nunca asumir que "notificar
tras la caída" es equivalente a "notificar tras el reinicio". Si un `except`/`suppress`
envuelve la reconexión, loguear el motivo del fallo aunque se suprima la excepción,
o el bug queda invisible en producción. Fix + backoff exponencial + circuit breaker en
`atlas_ai/gateway/client.py` y `atlas_ai/gateway/router.py` — ver
`obsidian/AtlasAI/Logs/20260916_resiliencia_gateway_y_multiplataforma.md`.

**2026-09-16 — La WebUI y el Gateway son procesos separados (sin memoria compartida).**
`atlas-ai ui` (FastAPI/uvicorn, lanzado por la CLI) y `atlas-gateway` (servidor MCP
stdio, lanzado por el cliente LLM) son DOS PROCESOS del sistema operativo distintos.
Un objeto en memoria del Gateway (p. ej. un `EventBus`) es invisible para la WebUI
por diseño — no hay Python compartido entre ellos. **Lección:** cualquier feature
que quiera que la WebUI muestre "en vivo" algo que pasa dentro del Gateway necesita
un puente explícito entre procesos (archivo/log tail, socket local, HTTP) — nunca
asumir que pasar una referencia de objeto entre módulos alcanza, aunque el código
compile y los tests unitarios pasen (los tests normalmente instancian todo en el
mismo proceso, así que no detectan este problema). El patrón ya usado y que SÍ
funciona en este repo: escribir al logger centralizado (`~/.atlasai/logs/gateway.log`)
y dejar que la WebUI lo tailee vía SSE (`_all_log_rows` en
`atlas_ai/views/webui/server.py`) — reutilízalo antes de inventar un canal nuevo.

**2026-09-16 — FastAPI rompe con anotaciones de retorno `Union[Response, Response]`.**
Un endpoint `@app.get(...)` con firma `async def f(...) -> FileResponse | JSONResponse`
falla al arrancar la app con `FastAPIError: Invalid args for response field` porque
FastAPI intenta construir un `response_model` Pydantic a partir de la anotación de
tipo, y una unión de dos clases `Response` de Starlette no es un tipo Pydantic válido.
**Lección:** cuando un endpoint puede devolver más de un tipo de `Response` (p. ej.
un archivo o un error JSON), añade `response_model=None` en el decorador
(`@app.get("/ruta", response_model=None)`) — la anotación de tipo en la función
puede quedar como está, el problema es que FastAPI la usa para inferir el schema
de OpenAPI a menos que se le diga explícitamente que no lo haga.

**2026-09-16 — Comillas sin escapar al interpolar un path en un comando PowerShell.**
`atlas_ai/tools/mcp_mgr.py::_kill_mcp_processes` interpolaba `root.lower()` (ruta de
carpeta) directamente dentro de un string PowerShell `-like '*{root}*'` sin escapar
comillas simples. Una carpeta con `'` en el nombre rompe la sintaxis del comando y, en
el peor caso, permite inyectar código PowerShell adicional. **Lección:** cualquier
valor dinámico (paths de usuario incluidos) que se interpole en un `-Command` de
PowerShell debe escaparse con `.replace("'", "''")` (el escape literal de PowerShell),
igual que se haría con SQL — nunca asumir que un path de filesystem es "seguro" solo
porque no viene de input de red.

**2026-09-16 — Patrón para exponer una tool MCP en la WebUI: refactor a función
plana + handler en console.py, nunca conectar la WebUI al gateway MCP.**
Al añadir `filter_points` al servidor LiDAR (`atlas_ai/builtin_mcps/lidar/server.py`)
y querer que la WebUI la ejecute, la lógica de cada tool (`las_info`,
`classify_ground`, `point_density`, `generate_dem`, `filter_points`) se extrajo a una
función síncrona `_xxx_impl(...) -> dict` sin `async`/`@mcp.tool()`; la tool MCP quedó
como wrapper delgado (`return await asyncio.to_thread(_xxx_impl, ...)`) y
`atlas_ai/tools/console.py` importa esas `_impl` directamente (`from
atlas_ai.builtin_mcps.lidar.server import _las_info_impl, ...`) dentro de handlers
`h_lidar_*` registrados en `HANDLERS`/`TITLES`. Es el mismo patrón ya documentado de
"WebUI y Gateway son procesos separados": nunca intentar una sesión MCP desde la
WebUI, solo reusar la lógica pura vía import de Python. **Lección adicional (filtro
SOR sin scipy):** `scipy` no es dependencia del proyecto; un filtro de outliers
estadístico (SOR) se puede aproximar con la misma técnica de grilla/binning que ya
usa `_grid_index` (ventana de celdas 3x3 ampliable, en vez de `cKDTree` exacto) —
documentar SIEMPRE la limitación en el docstring/salida (subestima distancias en
nubes muy irregulares) para que quien lo use sepa que no es un kNN exacto. Validado
con una nube sintética (suelo + edificio + 15 outliers aislados): `classify_ground`
clasifica erróneamente los outliers aislados como "suelo" (cada uno es el único punto
de su celda, diff de altura local = 0) — por eso `filter_points` combina
`keep_classifications=[2]` CON `statistical_outlier_removal=True` en la misma
llamada para terminar con solo el suelo real; usar `las[mask]` (indexado booleano de
`laspy.LasData`, no `las.points[mask]` a mano) para escribir el LAS filtrado, ya que
clona el header y llama a `update_header()` automáticamente.

**2026-09-18 — Un refactor de `AtlasConfig` borró métodos que los instaladores seguían llamando.**
El commit `8f77675` reemplazó `register_mcp/unregister_mcp/register_skill/unregister_skill/
set_mcp_active` por `set_mcp/remove_mcp/set_skill/remove_skill` en
`atlas_ai/tools/config_store.py`, pero `mcp_mgr.add_mcp`, `resources.add_skill*` y los
handlers de `console.py` siguieron llamando a los nombres viejos: instalar/quitar un MCP o
skill (CLI y WebUI) fallaba con `AttributeError`. Solo lo destapó un test que ya estaba
roto. **Lección:** al renombrar/eliminar métodos de una clase de configuración, busca
todos los llamadores (`grep` del nombre) y corre la suite completa antes de commitear;
un test rojo preexistente es una señal, no ruido. Se restauraron los métodos como
envoltorios de los nuevos.

**2026-09-18 — Un test que escribe en `logs_dir()` sin aislar el perfil pisa los logs REALES.**
`test_logs_endpoint_tail` hacía `write_text` sobre `~/.atlasai/logs/system.log` (el del
usuario) porque no fijaba `ATLAS_AI_HOME`. **Lección:** todo test que toque rutas del perfil
(`logs_dir`, `user_home`, `reports_dir`...) debe hacer
`monkeypatch.setenv("ATLAS_AI_HOME", str(tmp_path / "perfil"))` antes de importar/usar la ruta.

**2026-09-18 — `dict(DEFAULT_CONFIG)` es una copia SUPERFICIAL: los dicts anidados se comparten entre cargas.**
`AtlasConfig.load()` devolvía `dict(DEFAULT_CONFIG)` cuando `atlas_config.json` no existía (o en
las claves ausentes): `mcps`, `skills`, `spatial_dbs`... eran los MISMOS objetos del default
global, así que cualquier `register_mcp/set_*` mutaba `DEFAULT_CONFIG` y el estado se filtraba
entre cargas (y entre tests). **Lección:** un default con contenedores anidados se copia con
`copy.deepcopy`, nunca con `dict(...)`/`.copy()`. Síntoma típico: "aparecen datos de una
ejecución anterior en una config recién creada".

**2026-09-18 — PROJ_LIB/GDAL_DATA globales (PostgreSQL/QGIS/OSGeo4W) rompen rasterio.**
Con PostgreSQL instalado, `PROJ_LIB` apunta a su `proj.db` (versión antigua) y rasterio falla
con "The EPSG code is unknown ... proj.db contains DATABASE.LAYOUT.VERSION.MINOR = 2 whereas a
number >= 6 is expected". **Lección:** los servidores MCP que usan rasterio/pyproj deben llamar
`atlas_ai.builtin_mcps.geo_env.use_bundled_geo_data()` ANTES de importar rasterio; los tests
que abren GeoTIFF con CRS también (importan el servidor, que ya lo hace).

**2026-09-18 — Parches Python por heredoc del shell con `\n` en el texto se corrompen.**
Un `python - <<EOF ... "\n" ...` insertó saltos de línea reales dentro de f-strings y dejó el
archivo con `SyntaxError`, y otras ediciones "no aplicaron" en silencio. **Lección:** para
parchear archivos usa la herramienta Edit, o escribe el script de parche con Write y ejecútalo
(`assert old in s` siempre, para que un parche que no aplica falle en vez de pasar callado).

**2026-09-18 — Un `seq` en nanosegundos pierde precisión en JavaScript y reenvía nodos ya vistos.**
El cerebro (`atlas_ai/brain/store.py`) numeraba cada registro con `time.time_ns()` (~1.8e18); la
WebUI compara ese `seq` desde JS, donde los números son doubles (exactos solo hasta 2**53 ≈ 9e15).
El `since` que volvía redondeado quedaba por debajo del `seq` real y el servidor reenviaba el último
nodo en cada consulta (destello infinito). **Lección:** todo identificador/contador que cruce a
JavaScript debe caber en un entero seguro (usar microsegundos, no nanosegundos) — y probarlo en el
navegador real, no solo en Python.

**2026-09-18 — Un writer que escribe nodo→arista y un lector que lee nodos→aristas produce aristas huérfanas.**
`GraphStore.refresh()` leía `nodes.jsonl` y luego `edges.jsonl`; si otro proceso escribía entre ambas
lecturas, llegaba una arista sin su nodo y 3d-force-graph lanzaba "node not found" y dejaba el canvas
inservible. **Lección:** con dos archivos append-only, lee en el orden inverso al de escritura
(aristas antes que nodos) y en el cliente reintenta las aristas cuyo extremo aún no llegó; envuelve
`graphData()` en try/catch y reconstruye si la librería queda inconsistente.

**2026-09-18 — Un selector CSS global sobre `aside` afecta a cualquier `<aside>` nuevo.**
La barra lateral de la WebUI se estila con `aside{position:fixed;...}`; un `<aside class="brain-side">`
heredó ese estilo y tapó el menú. **Lección:** en vistas nuevas usa `<div>`/`<section>` con clase propia,
nunca elementos semánticos que ya tengan reglas globales.
