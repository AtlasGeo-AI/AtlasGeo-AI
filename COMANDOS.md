# AtlasGeo AI - Guía rápida de comandos

CLI de AtlasGeo: sin LLM y sin tokens. `atlasgeo --help` lista los comandos, `atlasgeo <comando> --help` sus opciones
y `atlasgeo --version` la versión.

| Instalación | Cómo se llama |
|---|---|
| Usuario (`uv tool install atlasgeo-ai`) | `atlasgeo <comando>` |
| Desarrollo (`uv sync` en el repo) | `.venv\Scripts\atlasgeo <comando>` o `python atlasgeo.py <comando>` |

Windows 10/11 es el entorno completo; Linux está en progreso y macOS planeado. ArcGIS Pro solo existe en Windows.

| Sección | Comandos |
|---|---|
| [1. Entorno](#1-entorno-y-detección) | `detect` · `install` · `init` · `setup` |
| [2. MCPs](#2-gestión-de-mcps-mcp) | `mcp` |
| [3. Skills](#3-skills-skill) | `skill` |
| [4. Bases de datos](#4-bases-de-datos-espaciales) | `spatialite` · `supabase` · `migrate` · `postgis` · `preflight` |
| [5. Workspaces](#5-workspaces-y-proyectos-workspace--project) | `workspace` · `biblioteca` · `tools` · `workflow` · `vigilante` · `confirmacion` · `project` |
| [6. Cerebros](#6-cerebros-de-conocimiento-brains) | `brains` |
| [7. Panel web](#7-interfaz-web-ui) · [8. Gateway](#8-gateway-servidor-mcp) | `ui` · `gateway` |
| [9. Utilidades](#9-diagnóstico-y-utilidades) | `doctor` · `memory` · `ingest` · `capabilities` · `experts` |
| [Earth Engine](#google-earth-engine-gee) · [Colab](#google-colab-colab) | `gee` · `colab` |
| [Puentes de escritorio](#arcgis-pro-puente-en-vivo) · [LiDAR](#lidar-clasificación-con-machine-learning-lidar) | `arcgis` · `envi` · `rustgis` · `metashape` · `lidar` |
| [Extras](#dependencias-opcionales-install-extras) · [Desinstalar](#desinstalar) | `install extras` · `uninstall` |

---

## 1. Entorno y detección

### `detect`
Detecta los clientes LLM (`claude`, `opencode`, `cursor`, `antigravity`, `gemini`, `qwen`, `codex`, `cline`, `copilot`, `aider`, `hermes`) y si tienen AtlasGeo configurado, con la ruta de su archivo de configuración.

```bash
atlasgeo detect
```

- **Parámetros:** ninguno.

### `install`
Instala un **componente suelto** para completar lo que omitiste en `init` (sin repetir el asistente completo).

```bash
atlasgeo install                     # = install all (todo)
atlasgeo install deps                # dependencias del repo (uv sync / pip install -e .)
atlasgeo install extras              # lista las dependencias opcionales y qué falta (ver abajo)
atlasgeo install extras lidar geo    # instala uno o varios extras a la vez (también: lidar,geo)
atlasgeo install extras --list       # solo lista los extras y qué falta (no instala nada)
atlasgeo install extras --all        # todos los extras, excepto lidar-pdal
atlasgeo install spatialite          # instala mod_spatialite (SpatiaLite) en ~/.atlasgeo/binarios/
atlasgeo install postgis             # activa PostGIS en un PostgreSQL local (pide credenciales)
atlasgeo install arcgis              # detecta ArcGIS Pro y configura ARCPY_PYTHON_PATH en .env
atlasgeo install rustgis             # detecta rustgis-cli y guarda RUSTGIS_CLI_PATH en .env (no instala RustGIS)
atlasgeo install all --yes           # todo, sin preguntar
```

- **`deps | spatialite | postgis | arcgis | rustgis | all`**: componente a instalar (default `all`). El plugin de QGIS se instala desde QGIS (*Complementos → «AtlasGeo AI»*).
- **`--yes`**: auto-aceptar confirmaciones.

### `init`
Asistente de instalación por primera vez. **Todo lo que pide el usuario es opcional**: Enter lo omite y se termina en la WebUI (`atlasgeo ui`).

**Escaneo (solo lectura, por secciones):**
1. **Software GIS** — QGIS, ArcGIS Pro, ENVI/IDL, Agisoft Metashape, PDAL, PostgreSQL local (qué habilita cada uno).
2. **Clientes LLM** — cuáles están instalados y cuáles ya tienen AtlasGeo conectado.
3. **Herramientas necesarias** — Python, uv, git, SpatiaLite, `earthengine-api`, conversor de documentos, GPU.
4. **Nube y servicios** — Google Earth Engine y Supabase (si ya hay sesión/proyecto).
5. **Piezas de AtlasGeo** — perfil `~/.atlasgeo`, add-in de ArcGIS Pro, extensión de ENVI.

Leyenda: ✓ listo · ⚠ falta y es necesario (lo instala el asistente o indica cómo) · · opcional / no aplica.

**Luego:**
- **Qué instalar** — checklist con lo detectado ya marcado (números para alternar, `todo`, `nada`): SpatiaLite, PostGIS local, ArcGIS Pro (arcpy **+ add-in del puente**), extensión de ENVI (**puente en vivo**), Metashape, Supabase y Google Earth Engine.
- **Tus datos (opcional)** — clientes LLM donde inyectar AtlasGeo; PostgreSQL local; Supabase (ID del proyecto + token con alcance); Earth Engine (ID del proyecto y abrir el inicio de sesión de Google). Tokens y contraseñas con entrada oculta, solo se guardan en tu perfil local y nunca se imprimen.
- **Instalación** — con progreso; un componente que falla no corta el resto. Siempre se crean perfil `~/.atlasgeo/`, cerebros BASE y APRENDIZAJE y la conexión con tus clientes LLM.
- **Resumen** — qué quedó listo y los **pendientes con su comando exacto**.

Obsidian ya no forma parte de AtlasGeo (el cerebro es propio): si traes notas, súbelas como carpeta con `atlasgeo ingest <carpeta>` o en la WebUI (**Documentos › Elegir carpeta**).

```bash
atlasgeo init                  # asistente guiado
atlasgeo init --default        # sin preguntas
```

- **`--default`**: instala perfil, cerebros, clientes LLM detectados, SpatiaLite y, si están detectados, ArcGIS Pro (arcpy + add-in), la extensión de ENVI y Metashape. PostGIS, Supabase y GEE quedan como pendientes con su comando. **QGIS**: el plugin «AtlasGeo AI» se instala desde QGIS (Complementos → Administrar e instalar → buscar «AtlasGeo AI»); AtlasGeo ya no lo copia.
- En el **Workflow** de la WebUI todos los backends (incluidos Supabase, PostGIS, Metashape y las herramientas locales) aparecen desde el inicio: los que faltan por configurar figuran como «sin configurar»; no hace falta `atlasgeo gateway start`.

### `setup`
Gestiona el cliente(s) LLM con el JSON MCP del gateway: muestra el JSON exacto por cliente (default), lista, escribe con `--auto` o lo quita con `--remove`.

> `setup` sabe escribir la configuración de 11 clientes, pero solo se ha probado con Claude (escritorio y Claude Code), Codex, opencode y Antigravity (IDE y CLI). Con los demás puede haber diferencias.

```bash
atlasgeo setup                                  # muestra el JSON exacto de todos los clientes (no escribe)
atlasgeo setup --client opencode                # solo este cliente
atlasgeo setup --manual claude                  # igual que default, pero explícito y con cliente concreto
atlasgeo setup list                             # lista los clientes LLM configurados con atlasgeo-gateway
atlasgeo setup --auto                           # ESCRIBE el MCP en la config de todos los clientes detectados
atlasgeo setup --auto --client gemini           # escribe solo en gemini
atlasgeo setup --client claude --runner uv      # muestra el JSON usando runner uv (venv por defecto)
atlasgeo setup --remove claude                  # QUITA atlasgeo-gateway de la config de claude (con backup)
atlasgeo setup --remove --all                   # QUITA atlasgeo-gateway de la config de TODOS los clientes a la vez
atlasgeo setup --auto --target "C:\ruta\config.json"  # escribe en un archivo concreto
```

- **`list`**: subcomando que lista los clientes LLM configurados (antes `llm list`).
- **`--client`**: `claude | opencode | cursor | antigravity | gemini | qwen | codex | cline | copilot | aider | hermes` (default: todos).
- **`--manual [cliente]`**: solo mostrar el JSON exacto por cliente (default); acepta un cliente concreto.
- **`--auto`**: escribir el MCP en el archivo detectado (sin pedir confirmación). Claude Desktop se detecta aunque no esté en el PATH y su config cambia según la versión: `%APPDATA%\Claude\claude_desktop_config.json` (clásica) o `%LOCALAPPDATA%\Claude-Data\claude_<id>\claude_desktop_config.json` (nueva); si la máquina tiene las dos, se escribe (y `--remove` quita) en ambas.
- **`--remove [cliente]`**: QUITAR el MCP atlasgeo-gateway de la config del cliente (con backup). Antes `llm rm`.
- **`--runner`**: `venv | uv` (default `venv`). Cómo se lanza el gateway: `venv` = python del venv, `uv` = `uv run main.py`. Solo aplica si no hay entry point `atlasgeo-gateway` instalado.
- **`--target`**: ruta concreta del archivo de configuración del cliente (solo con `--auto`/`--remove`).

---

## 2. Gestión de MCPs (`mcp`)

### `mcp list`
Muestra los MCPs de fábrica.

```bash
atlasgeo mcp list
```

### `mcp connect` / `mcp disconnect` / `mcp connections`
Conecta el **MCP oficial de Supabase** a un cliente LLM sin editar archivos a mano: pegas el JSON de conexión que muestra la guía de Supabase para tu cliente y AtlasGeo lo valida, lo agrega a la configuración de ese cliente (sin tocar el resto, con copia `.bak`) y lo guarda en `atlasgeo_config.json` junto a tus demás conexiones.

```bash
atlasgeo mcp connect cursor --file conexion.json                       # el JSON copiado de la guía de Supabase
atlasgeo mcp connect claude --json '{"mcpServers":{"supabase":{"url":"https://mcp.supabase.com/mcp?project_ref=TU_REF"}}}'
atlasgeo mcp connect opencode --file - < conexion.json                  # leer de la entrada estándar
atlasgeo mcp connections                                               # conexiones guardadas (sin secretos)
atlasgeo mcp disconnect supabase                                       # quita de todos los clientes y de AtlasGeo
atlasgeo mcp disconnect supabase --client cursor                       # solo de un cliente
```

- **`client`** (posicional): `claude | cursor | opencode | gemini | qwen | antigravity | cline | copilot` (JSON). `codex`, `hermes` y `aider` usan TOML/YAML: AtlasGeo avisa y no escribe (copia la configuración a mano).
- **`--json` / `--file`**: el JSON pegado (completo, con `mcpServers`/`mcp`/`servers`, o solo la entrada del servidor). Solo se admiten servidores de **Supabase**: URL `https://*.supabase.com|co` o `npx @supabase/mcp-server-supabase` con argumentos de una lista blanca; cualquier otro comando, URL o variable de entorno se rechaza.
- **`--name`**: nombre del servidor (por defecto el del JSON, p. ej. `supabase`).
- **Secretos**: un token en `headers`/`env`/URL se guarda en tu perfil local (archivo privado) y **nunca** se muestra de nuevo: `connections`, la WebUI y las respuestas lo enmascaran (`***`).
- **Misma función en la WebUI**: pestaña **Sistema › Configuración**, sección Supabase, apartado «Avanzado: usar el MCP de Supabase en tu cliente LLM» (lista desplegable de clientes, cuadro para pegar el JSON y tabla de conexiones guardadas con «Quitar»).
- Tras conectar, reinicia o reconecta tu cliente LLM para que cargue el MCP. No afecta al gateway de AtlasGeo (no hace falta `gateway reload`).
---

## 3. Skills (`skill`)

### `skill list`
Muestra las skills de fábrica y las personalizadas.

```bash
atlasgeo skill list
```

### `skill validate` / `skill sync-brain`
Valida las skills de fábrica (fuentes, fechas, cifras citadas) y sube las válidas al cerebro BASE (solo desde un checkout del código).

```bash
atlasgeo skill validate                 # valida builtin_skills
atlasgeo skill validate "C:\ruta\skills"
atlasgeo skill sync-brain
```

### `skill remove`
Quita una skill personalizada: la desregistra, borra su carpeta de `~/.atlasgeo/skills/` y su nodo del cerebro de APRENDIZAJE.

```bash
atlasgeo skill remove mi_skill
```

- **`name`** (posicional): nombre de la skill.
- **Agregar una skill**: se sube como documento con destino skill: `atlasgeo ingest mi_procedimiento.md --destino skill` (o en la WebUI, **Documentos** con destino *Skill*). Pasa la misma revisión de seguridad y entra al cerebro, donde `find_tool_for_task` la recomienda. No se instalan skills desde git: una skill de terceros se usa desde tu cliente LLM.
- **Misma función en la WebUI**: pestaña **Skills** (botón «Quitar»).

---

## 4. Bases de datos espaciales

### `spatialite`
Gestiona archivos SpatiaLite/SQLite, GeoPackage y Geodatabase (`.gdb`).

```bash
atlasgeo spatialite add "C:\datos\catastro.sqlite" --alias catastro
atlasgeo spatialite add "C:\datos\catastro.gdb" --alias catastro_gdb   # Geodatabase de ESRI: la CARPETA .gdb
atlasgeo spatialite list
atlasgeo spatialite tables catastro                                   # qué tablas tiene (útil antes de migrar)
atlasgeo spatialite create resultados --formato gdb --workspace prueba5     # base nueva: gpkg, spatialite o gdb (en outputs/)
atlasgeo spatialite save resultados --capa outputs/ndvi.gpkg=ndvi_clases --capa outputs/nbr.gpkg --workspace prueba5
  # guarda capas como tablas de una base del workspace (--reemplazar para tablas que ya existen)
atlasgeo spatialite extract vectores --tabla distritos --where "NOMBDIST = 'OXAPAMPA'" --workspace prueba5 --nombre oxapampa
  # subconjunto filtrado -> outputs/oxapampa.gpkg del workspace, en su UTM (--intersects aoi.geojson = filtro espacial;
  # si el .gpkg ya existe, --reemplazar para pisarlo)
atlasgeo spatialite remove catastro
```

**Geodatabase (`.gdb`)**: es de **solo lectura** y se lee **directamente** con GDAL (`pyogrio`), sin copias. Consultas
SQL (con las funciones `ST_*` de SpatiaLite), esquema, extent, `geometry_preflight` y `db_migrate` (a PostGIS/Supabase o
a `.gpkg`) funcionan con su nombre como con cualquier otra base. No se puede adjuntar (`attach`) a otra base en la misma
consulta ni escribir en ella: para eso, migra la capa a un GeoPackage.

- **`add <path> --alias <nombre>`**: valida el archivo `.sqlite/.sqlite3/.db/.spatialite/.gpkg` (o la carpeta `.gdb`) y lo registra. La base puede estar en **cualquier carpeta**: no necesita un workspace.
- **`list`**: lista las BDs espaciales registradas.
- **`tables <alias>`**: lista las tablas de la base registrada.
- **`remove <alias>`**: des-registra un archivo (tu archivo no se borra).

### `supabase`
Conecta el **MCP alojado de Supabase a través de AtlasGeo**: solo configuración (token con alcance + ID de proyecto), **sin Node ni `npx`** y sin tocar la configuración de tu cliente LLM. El LLM ve las herramientas con prefijo `supabase_` dentro del gateway, limitadas a **un proyecto** y en **solo lectura** salvo que habilites la escritura.

```bash
atlasgeo supabase connect --project-ref abcdefghijklmnopqrst                 # pide el token con prompt oculto
atlasgeo supabase connect --project-ref abcdefghijklmnopqrst --token-env SUPABASE_PAT   # token desde una variable de entorno
atlasgeo supabase connect --project-ref abcdefghijklmnopqrst --allow-write   # habilita apply_migration, edge functions, ramas
atlasgeo supabase connect --project-ref abcdefghijklmnopqrst --features database,docs
atlasgeo supabase status                                                     # proyecto, modo y si hay token (nunca lo muestra)
atlasgeo supabase test                                                       # prueba el token y cuenta las herramientas
atlasgeo supabase disconnect                                                 # borra token y proyecto de AtlasGeo
```

- **`--project-ref`** (obligatorio): el ID de 20 caracteres del proyecto (Project Settings → General → Reference ID), no su nombre.
- **Token**: crea en Supabase (Account → Access Tokens) un token **con alcance** (solo ese proyecto y lo que necesites). `--token-env` evita dejarlo en el historial del shell; sin ninguno, `connect` lo pide por prompt oculto. Se guarda solo en tu perfil local y no vuelve a mostrarse.
- **`--token`**: pasa el token directamente en la línea de comandos. No se recomienda porque queda en el historial del shell; prefiere `--token-env` o el prompt oculto.
- **`--allow-write`**: por defecto todo es **solo lectura** (`read_only=true` en el servidor). Con este permiso se agregan `supabase_apply_migration`, `supabase_deploy_edge_function` y ramas; nunca las tools de cuenta, costos ni creación/pausa de proyectos.
- **`--features`**: grupos de tools (`docs, account, database, debugging, development, functions, branching, storage`). Por defecto `database, docs, debugging, development`.
- **Qué cambia respecto a instalarlo en el cliente**: pasa por los controles de AtlasGeo (circuit breaker, métricas, topes de tamaño de respuesta, token fuera del alcance del LLM) y funciona igual en todos los clientes. Una tool nueva de Supabase queda bloqueada hasta revisarla (lista blanca).
- Tras `connect`/`disconnect` el gateway se recarga solo si hay daemon vivo (`gateway reload`).
- **Misma función en la WebUI**: pestaña **Sistema › Configuración**, sección Supabase (token, ID de proyecto, permiso de escritura y «Probar»).
- Usa **una sola vía**: si además instalas el MCP oficial en tu cliente (`mcp connect`), el LLM verá las herramientas duplicadas.

### `migrate`
Migra una base espacial **registrada** (SpatiaLite/GeoPackage/Geodatabase o PostGIS) a una conexión **PostGIS registrada** (p. ej. un proyecto Supabase) o a un archivo **GeoPackage** (`.gpkg`). Python carga por lotes (COPY binario hacia PostGIS): las filas no pasan por el LLM ni por el contexto. Sin `--ejecutar` solo muestra el plan y **no escribe nada**.

```bash
atlasgeo migrate campo supabase                                  # PLAN: tablas, filas, SRID, avisos (no escribe)
atlasgeo migrate campo supabase --ejecutar                       # migra todo a un esquema nuevo atlasgeo_campo
atlasgeo migrate campo supabase --tablas parcelas,vias --ejecutar
atlasgeo migrate campo supabase --esquema levantamiento_2026 --ejecutar
atlasgeo migrate pg_local supabase --origen-esquema gis --ejecutar          # origen PostGIS: esquema de origen
atlasgeo migrate campo supabase --donde "parcelas=area > 500" --columnas "parcelas=id,nombre,geom" --ejecutar   # solo una parte
atlasgeo migrate campo supabase --if-exists append --ejecutar   # agrega filas a tablas ya existentes
atlasgeo migrate campo supabase --if-exists replace --confirmar-reemplazo --ejecutar   # BORRA esas tablas destino
atlasgeo migrate campo supabase --limite-filas 100 --ejecutar   # solo prueba: 100 filas por tabla
atlasgeo migrate campo supabase --instalar-postgis --ejecutar   # instala PostGIS en el destino si falta (requisito)
atlasgeo migrate supabase "D:\salidas\oxapampa.gpkg" --origen-esquema atlasgeo_desde_postgis --tablas distritos --ejecutar   # a un GeoPackage
```

- **`origen`** (posicional): nombre de una BD espacial (`atlasgeo spatialite list`) o de una conexión PostGIS (`atlasgeo postgis list`). Para ver qué contiene: `atlasgeo spatialite tables <alias>`, `atlasgeo postgis schemas <alias>` y `atlasgeo postgis tables <alias> --esquema <esquema>`.
- **`destino`** (posicional): nombre de una conexión PostGIS (tu proyecto Supabase registrado) **o** la ruta de un GeoPackage (`.gpkg`).
- **`--tablas`**: lista separada por comas (por defecto todas). **`--esquema`**: esquema destino (por defecto `atlasgeo_<origen>`; los del sistema como `auth`, `storage` o `extensions` están vetados). **`--origen-esquema`**: esquema de origen si es PostGIS (default `public`).
- **`--donde TABLA=CONDICION`** (repetible): migra solo las filas que cumplan la condición SQL. **`--columnas TABLA=col1,col2`** (repetible): migra solo esas columnas; incluye la columna de geometría si la quieres.
- **`--if-exists`**: `fail` (default), `append` o `replace`; `replace` exige `--confirmar-reemplazo`.
- **`--sin-rls`**: no activa Row Level Security en las tablas nuevas (por defecto sí). **`--limite-filas N`**: solo para pruebas.
- **PostGIS es un requisito**: el plan avisa si el destino no lo tiene y la ejecución **se detiene** (no lo instala en silencio). Instálalo antes con `atlasgeo postgis enable <destino>` o pásalo explícitamente con **`--instalar-postgis`**.
- Habilita la extensión `postgis` en el destino, crea un índice GIST por tabla y conserva el SRID de origen. Termina con código 1 si alguna tabla falló.
- La contraseña del destino se configura **solo** en la WebUI o con `postgis add`; no se pasa por este comando ni la ve el LLM.
- **Destino GeoPackage**: una capa por tabla, con sus nombres y columnas originales. El archivo puede estar en **cualquier carpeta** (una base de datos no necesita un workspace) y se crea si no existe; si ya existe debe ser un GeoPackage válido (nunca se escribe encima de otro tipo de archivo). `--esquema`, `--sin-rls` e `--instalar-postgis` no aplican; `--if-exists` actúa sobre las capas.

**Mismo motor en los tres canales:**

| Canal | Cómo |
| --- | --- |
| CLI | `atlasgeo migrate <origen> <destino> [--ejecutar]` |
| WebUI | pestaña **Datos → Migrar**: origen (con su esquema si es un servidor), destino (servidor, GeoPackage registrado o uno nuevo en la carpeta que elijas), «Ver plan» y «Migrar» (solo se habilita tras ver el plan). También el botón «Migrar…» de cada fila |
| LLM | tool `db_migrate` (primero `dry_run=true`, con tu confirmación `dry_run=false`). Como destino `.gpkg` acepta una base registrada o una ruta dentro de un workspace; otra carpeta solo la eliges tú, desde la CLI o la WebUI |

**Flujo con Supabase:**
1. (Opcional) Instala el MCP oficial de Supabase en tu cliente LLM: en **Sistema › Configuración**, sección Supabase, apartado «Avanzado», elige tu cliente, copia y pega la conexión. Sirve para docs, `get_advisors` y SQL; la carga masiva no pasa por él.
2. Registra el proyecto como conexión PostGIS: **Session pooler** de Supabase (host `aws-0-<región>.pooler.supabase.com`, usuario `postgres.<ref>`, base `postgres`). En la WebUI, **Datos → Remoto → + Nueva conexión** tiene una guía por servidor.
   ```bash
   atlasgeo postgis add --alias supabase --host aws-0-us-east-1.pooler.supabase.com --user postgres.<ref> --dbname postgres --password "..."
   ```
3. `atlasgeo migrate <origen> supabase` (plan) y luego con `--ejecutar`.

**Qué cubre hoy:** SpatiaLite/GeoPackage/Geodatabase → PostGIS/Supabase/GeoPackage, PostGIS → PostGIS/Supabase/GeoPackage y Supabase → PostGIS/GeoPackage. **No cubre aún:** destino SpatiaLite (`.sqlite`) ni Geodatabase (`.gdb`, que es de solo lectura).

### `postgis`
Gestiona conexiones PostGIS (host + credenciales).

```bash
atlasgeo postgis add --alias prod
atlasgeo postgis add --alias prod --host 10.0.0.5 --port 5432 --user postgres --password "clave" --dbname gis
atlasgeo postgis list
atlasgeo postgis remove prod
atlasgeo postgis schemas supabase             # esquemas con tablas espaciales (origen de `migrate --origen-esquema`)
atlasgeo postgis tables supabase --esquema atlasgeo_vectores   # tablas con geometría de ese esquema
atlasgeo postgis extract supabase --esquema public --tabla predios --where "zona = 'A'" --intersects C:/ws/aoi.geojson --workspace prueba5
  # igual que spatialite extract, desde PostGIS/Supabase (solo lectura en la base; --nombre del .gpkg, por defecto el
  # de la tabla; --reemplazar si el .gpkg ya existe)
atlasgeo postgis enable supabase --check    # ¿tiene PostGIS el servidor? (no instala nada)
atlasgeo postgis enable supabase            # instala la extensión PostGIS en el servidor (escritura, a pedido)
atlasgeo postgis extensions mi_conexion     # extensiones espaciales: lista el estado y deja MARCAR cuáles instalar (pide confirmación)
atlasgeo postgis extensions mi_conexion --check              # solo el estado
atlasgeo postgis extensions mi_conexion --install pgrouting  # instala sin preguntar (lista cerrada, repetible)
# Lista cerrada: postgis_raster, postgis_topology, postgis_sfcgal, pgrouting, h3, h3_postgis.
# En la WebUI: Bases de datos > botón «Extensiones» de la conexión. Al LLM le llega como la tool enable_extension
# (muestra el plan; instala solo con confirm_install=true tras tu confirmación). CREATE EXTENSION por SQL sigue bloqueado.
```

- **`enable <alias>`**: instala la extensión **PostGIS** en el servidor de esa conexión. Es un **requisito** para migrar a Supabase. En Supabase ejecuta `CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA extensions;`; en otros servidores `CREATE EXTENSION IF NOT EXISTS postgis`. Es idempotente y solo escribe cuando lo invocas (la WebUI lo ofrece al registrar un proyecto de Supabase y con el botón **PostGIS** de cada conexión). **`--check`** solo comprueba. Si el usuario no tiene permiso para crear extensiones, el mensaje indica cómo activarla desde el panel de Supabase (Database → Extensions).
- **`add`**: almacena credenciales de una conexión.
  - **`--alias`** (obligatorio): nombre corto (lo verá el LLM).
  - **`--host`**: host del servidor PostgreSQL (default `localhost`).
  - **`--port`**: puerto (default `5432`).
  - **`--user`**: usuario (default `postgres`).
  - **`--password`**: contraseña (si se omite, se registra sin ella).
  - **`--dbname`**: base de datos (default `postgis_db`).
- **`list`**: muestra las conexiones (oculta contraseñas).
- **`schemas <alias>`** y **`tables <alias> [--esquema S]`**: qué esquemas y tablas espaciales tiene el servidor.
- **`remove <alias>`**: elimina el registro de una conexión.

### `preflight`
Antes de un análisis que combina geometrías (intersección, unión, disolver, buffer): valida las geometrías **del subconjunto que vas a usar** e informa si la tabla tiene índice espacial. **Solo lectura**: no repara ni crea nada. Funciona con cualquier base registrada: un archivo (SpatiaLite/GeoPackage/Geodatabase) o una conexión PostGIS/Supabase.

```bash
atlasgeo preflight campo parcelas --donde "distrito = 'Yanacancha'"                  # base en archivo, solo ese subconjunto
atlasgeo preflight supabase cobveg --esquema atlasgeo_vectores --donde "uso = 'bosque'"   # conexión PostGIS: esquema + filtro
atlasgeo preflight campo parcelas --tabla-completa                                    # valida TODA la tabla (solo si la vas a usar entera)
```

- **`base`** y **`tabla`** (posicionales): la base o conexión registrada y la tabla/capa que vas a usar.
- **`--donde`**: condición SQL del subconjunto (lo que va después de `WHERE`). Se valida solo esa parte, no la base completa.
- **`--tabla-completa`**: valida la tabla entera. En una tabla de más de ~10 000 filas, sin `--donde` ni este flag el comando se niega y pide el filtro. Las tablas pequeñas se validan enteras.
- **`--esquema`** (default `public`, solo PostGIS) y **`--geom`** (default `geom`).
- **Qué informa**: filas del subconjunto, cuántas son inválidas y por qué, vértices del polígono más pesado, índices existentes y recomendaciones (reparar con `ST_MakeValid`/`MakeValid` **dentro de la consulta**, sin tocar el original; proponer el índice si falta en una tabla grande).
- **Código de salida**: `0` todo bien, `1` hay geometrías inválidas o no se pudo validar (p. ej. tiempo de espera del servidor), `2` falta el filtro en una tabla grande. Útil en scripts.
- **Mismo motor**: la WebUI no lo tiene como botón; el LLM lo recibe como la tool `geometry_preflight` y la usa antes de operar sobre geometrías.

---

## 5. Workspaces y Proyectos (`workspace` / `project`)

Gestión unificada de carpetas de proyecto: crear, mapear, re-escanear, listar y des-registrar. Cada workspace guarda su catálogo DENTRO de la propia carpeta en `.atlasgeo/catalog.json` + el mapa `.atlasgeo/ATLASGEO.md` (rastreo portable). El registro maestro vive en `~/.atlasgeo/workspace/workspaces.json`.

Existen alias cortos globales para comodidad (`add-workspace`, `list-workspaces`, `rescan-workspace`, `rm-workspace`) y el comando estructurado `atlasgeo workspace <acción>`.

```bash
# Crear o mapear
atlasgeo workspace create mi_proyecto --path "D:\\"                     # crea carpeta D:\mi_proyecto (--path obligatorio; nunca en ~/.atlasgeo)
atlasgeo workspace add "C:\proyectos\gis"                              # mapea carpeta externa (alias = nombre carpeta)
atlasgeo workspace add "C:\proyectos\gis" --alias mi_area              # mapea con alias propio
atlasgeo workspace create mi_proyecto --path "D:\\" --utm 18S         # fija la zona UTM de trabajo (18S, 17N o EPSG:32718)
atlasgeo workspace add "C:\proyectos\gis" --utm EPSG:32718             # idem al mapear una carpeta
atlasgeo add-workspace mi_area "C:\proyectos\gis" --utm 18S            # alias corto de 'workspace add'
atlasgeo add-workspace mi_area "C:\proyectos\nuevo" --create --utm 18S # con --create es alias de 'workspace create' (crea la carpeta)

# Re-escanear y listar
atlasgeo workspace rescan mi_proyecto                                  # re-escanea el indicado
atlasgeo rescan-workspace mi_proyecto                                  # alias corto de 'workspace rescan'
atlasgeo workspace list                                                # creados y mapeados con estado (* = activo)
atlasgeo list-workspaces                                               # alias corto de 'workspace list'

# Des-registrar o eliminar
atlasgeo workspace remove mi_proyecto                                  # des-registra del sistema (NO borra carpetas/archivos)
atlasgeo rm-workspace mi_proyecto                                      # alias corto de 'workspace remove'
atlasgeo workspace remove mi_proyecto --delete                         # des-registra Y elimina la carpeta física SOLO si AtlasGeo la creó
atlasgeo project rm mi_proyecto                                        # alias exacto de 'workspace remove'
```

### Diferencias clave entre los comandos de eliminación:

| Comando | Acción en el Registro (`workspaces.json`) | Acción en Disco (Física) | Seguridad / Restricciones |
| :--- | :--- | :--- | :--- |
| **`atlasgeo workspace remove <alias>`** | Quita el registro del workspace. | **No borra nada.** Conserva la carpeta física y los archivos `.atlasgeo/`. | 100% Seguro. Vuelve a importar con `workspace add`. |
| **`atlasgeo rm-workspace <alias>`** | Quita el registro del workspace. | **No borra nada.** (Es un alias directo de `workspace remove`). | 100% Seguro. |
| **`atlasgeo project rm <alias>`** | Quita el registro del proyecto. | **No borra nada.** (Es un alias directo de `workspace remove`). | 100% Seguro. |
| **`atlasgeo workspace remove <alias> --delete`** | Quita el registro del workspace. | **Borra la carpeta física**, pero **SOLO si fue creada por AtlasGeo** (`origen: "creado"`). | Si la carpeta fue mapeada externamente (`origen: "mapeado"`), **RECHAZA borrarla** para evitar pérdida de datos del usuario. |

### Biblioteca global (`biblioteca`)

Datos que sirven a **cualquier** workspace: rasters (imágenes satelitales, DEM), nubes de puntos, fotos de dron,
scripts y documentos. Registras carpetas con un **alias** (por lugar o proyecto, p. ej. "Oxapampa"; por defecto el
nombre de la carpeta) y su **sistema de coordenadas** (EPSG:4326 o una zona UTM). AtlasGeo las escanea y anota de cada
archivo su tipo, CRS, extensión (WGS84) y resolución, para que el LLM encuentre datos **por lugar**
(`biblioteca_find` con un AOI) desde cualquier workspace. Los archivos en un CRS distinto del de la carpeta quedan
marcados (`crs_distinto`). Los datos no se copian y para el LLM son de **solo lectura**: los productos van al
workspace. Una carpeta no puede estar dentro de un workspace (ni contenerlo).

**No van en la Biblioteca** (se omiten al escanear y se cuentan): bases de datos espaciales y vectores (sección
*Bases de datos*), proyectos de QGIS/ArcGIS Pro/Metashape y workflows (sección *Workflows*).

```bash
atlasgeo biblioteca add "D:\Datos\Oxapampa" --crs 18S       # alias = nombre de la carpeta ("Oxapampa")
atlasgeo biblioteca add "D:\Descargas\S2_export" --nombre Oxapampa --crs EPSG:4326
                                             # --nombre: alias propio (no renombra la carpeta)
atlasgeo biblioteca list                     # carpetas con CRS y contenido por tipo (avisa si el disco no esta conectado)
atlasgeo biblioteca rescan Oxapampa          # tras agregar o quitar archivos
atlasgeo biblioteca remove Oxapampa          # solo la quita del registro: NO borra archivos
atlasgeo biblioteca scripts Scripts          # marca esa carpeta como carpeta de scripts
atlasgeo biblioteca scripts                  # muestra la carpeta de scripts actual
atlasgeo biblioteca scripts --quitar         # deja de usarla (no borra nada)
```

**Carpeta de scripts.** Los scripts de servidores sin toolbox AtlasGeo-AI (ENVI, LiDAR, STAC…) se guardan **solo si se
lo pides al LLM**, en la carpeta de la Biblioteca que marques (WebUI: botón *Usar para scripts*), una subcarpeta por
servidor (`<carpeta>/envi/`, `<carpeta>/lidar/`…). Ahí los editas o borras. Sin carpeta marcada, el LLM te pide elegirla.

Registro en `~/.atlasgeo/biblioteca/registro.json` y un catálogo por carpeta (`<alias>.json`). Qué anota de las fotos:

| Dato | De dónde | Para qué |
|---|---|---|
| Ubicación (`foto_gps`) | GPS del EXIF (dron o celular) | Encontrar fotos por área |
| Vuelo (`grupo_fotos`, 3+ fotos por carpeta) | EXIF | Zona cubierta, cámara, fechas, altitud y si es un dron: `biblioteca_find(tipo="grupo_fotos", bbox=AOI)` |
| Altitud sobre el despegue, gimbal (fotos oblicuas), velocidad | XMP de DJI, MicaSense, Parrot… | Planificar el procesamiento |
| Estado RTK y su precisión (fijo/flotante/simple) | XMP | ¿Hacen falta GCP? |
| Banda, longitud de onda, sensor de sol | XMP de cámaras multiespectrales | ¿Calibrar reflectancia? |

Los bloques internos de proyectos (`<proyecto>.files`) se ignoran.

### Tools del toolbox AtlasGeo-AI (`tools`)

Cuando un proceso se va a repetir, el LLM lo guarda como **tool con parámetros** en la caja de herramientas de su
programa, dentro del grupo **AtlasGeo-AI**, y AtlasGeo la revisa antes de programar algo nuevo:

| Programa | Dónde la ves | Cómo se ejecuta |
|---|---|---|
| QGIS | *Caja de herramientas de Processing → AtlasGeo-AI* | `run_processing('atlasgeoai:<nombre>', {...})` |
| ArcGIS Pro | *Catálogo → Cajas de herramientas → AtlasGeo-AI.pyt* (el add-in la añade a cada proyecto que abres) | `run_arcpy_tool(toolbox='atlasgeoai', tool_name='<nombre>', params={...})` |
| Metashape | Menú *AtlasGeo-AI → Tools* (Metashape no tiene caja de herramientas; pide los parámetros al usarla) | `run_metashape_tool(tool='<nombre>', params={...}, project=..., chunk=...)` |
| RustGIS | *Caja de herramientas → Plugins → AtlasGeo-AI* (una tool nueva aparece al reiniciar RustGIS; plugin: `atlasgeo rustgis install-plugin`) | `run_rustgis_tool(tool='<nombre>', params={...}, output_dir=...)` |

Con el programa abierto la tool corre dentro de él y su resultado aparece en el mapa; con el programa cerrado corre
sin ventana. El código vive en `~/.atlasgeo/tools/<programa>/` junto a su ficha `<nombre>.json` (descripción,
parámetros y cómo ejecutarla); en el cerebro queda la ficha, no el código. Las tools de un paso van aquí; los
modelos y flujos de varios pasos, a **Workflows**.

Una tool puede ir en un **grupo** dentro de AtlasGeo-AI, de un solo nivel (*AtlasGeo-AI › Tema*): en QGIS con
`group()` y `groupId()` del algoritmo; en ArcGIS Pro y Metashape con el atributo `group = "Tema"` (conjunto de
herramientas en ArcGIS Pro, submenú en Metashape). RustGIS no anida grupos en la caja de un plugin: sus tools van
todas en *Plugins › AtlasGeo-AI*. Sin grupo, la tool va directamente bajo AtlasGeo-AI. `atlasgeo tools list` muestra
el grupo de cada tool.

```bash
atlasgeo tools list [--server qgis]              # tools instaladas
atlasgeo tools show <nombre> [--server qgis]     # qué hace, parámetros y cómo ejecutarla
atlasgeo tools remove <nombre> [--server qgis] [--yes]   # la quita del toolbox (pide confirmación)
atlasgeo tools nativos [--server qgis]           # algoritmos nativos que usas (los frecuentes, en el cerebro)
atlasgeo tools nativos --server qgis --quitar native:dissolve   # quita uno de la lista y del cerebro
atlasgeo tools import <archivo.py> --test clave=valor [--test ...] [--server rustgis] [--overwrite] [--yes]
                                                  # importa una tool que te pasaron o que escribiste
```

- **`tools nativos`**: AtlasGeo anota solo los algoritmos nativos que funcionan (QGIS `run_processing`, ArcGIS Pro
  `run_arcpy_tool`, ENVI `run_envi_task`, Metashape `call_metashape_method`). Con 3 corridas exitosas suben al cerebro
  (programa › Nativos) con su nombre, descripción y parámetros en inglés (AtlasGeo los pide a su programa al subirlo)
  y cómo ejecutarlo: el LLM los encuentra con
  `find_tool_for_task(nativo='dissolve')` sin volver a buscarlos, y sus errores y lecciones quedan conectados a ellos.
  No compiten con tus tools ni salen solos: se quitan con `--quitar`.
- **`tools remove`** no borra el código: lo archiva en `~/.atlasgeo/tools/<programa>/_versions/` y elimina la
  ficha. El programa deja de mostrarla al recargar su toolbox (en QGIS, al reiniciarlo o cuando AtlasGeo guarde otra).
- Crear o corregir una tool se hace desde el chat (`validate_script(save=true)`): AtlasGeo la ejecuta con datos de
  prueba antes de instalarla, y una que falla no se instala.
- **Estándar de parámetros:** AtlasGeo lee los parámetros del código sin ejecutarlo (QGIS: `QgsProcessingParameterX`
  en `initAlgorithm` con el nombre como texto o constante; ArcGIS Pro: `arcpy.Parameter(name=...)` en
  `getParameterInfo`; Metashape y RustGIS: la lista literal `parameters`). Una tool que no lo sigue no se guarda.
- **Ficha de la tool:** descripción corta (QGIS `shortHelpString()`; ArcGIS Pro `self.description`; Metashape y
  RustGIS `description`), tags con la operación y sus sinónimos, sin capas, lugares ni valores (QGIS `tags()`; ArcGIS
  Pro `self.tags`; Metashape y RustGIS `tags`), versión opcional y la descripción de cada parámetro. El cerebro la
  reutiliza si cubre el 75 % de la tarea y la muestra como parecida desde el 60 %. Lo que edites a mano se toma al
  sincronizar y no se reescribe; sin tags, AtlasGeo deduce los algoritmos que llama.
- **`tools import`** hace lo mismo sin el LLM: reconoce el programa por la forma del código (o `--server`), toma el
  nombre del archivo (`area_por_clase.py` -> tool `area_por_clase`), muestra sus clases e imports, pide confirmación
  y el gateway la prueba con los `--test` (una capa = la ruta de un archivo) antes de guardarla. El valor de
  `--test` se lee como JSON si lo es (`--test n=2`, `--test ok=true`). Necesita el gateway en marcha (`atlasgeo
  gateway start`); el programa se usa abierto o sin ventana, como al crearla desde el chat. Es código que corre
  en tu PC: importa solo tools de confianza.
- En la **WebUI**, *Sistema › Tools AtlasGeo-AI* hace lo mismo: lista las tools por programa y grupo (con sus
  parámetros y cómo ejecutarlas), importa un `.py` (lo eliges con el selector de archivos; en Metashape y RustGIS
  propone sus parámetros como datos de prueba) y quita tools.

### Workflows (`workflow`)

Recetas de procesamiento del usuario, **independientes** de la Biblioteca y de los workspaces: *Batch Process* de
Metashape (`.xml`, *Workflow → Batch Process → Save*), modelos de QGIS (`.model3`, Diseñador de modelos), cajas de
herramientas de ArcGIS Pro (`.atbx` con modelos de ModelBuilder o scripts; la `.tbx` antigua se ejecuta pero no se
leen sus pasos), modelos de ENVI Modeler (`.model`) y **recetas de AtlasGeo** (`.atlas.json`, ver más abajo). Se
registra el archivo con un alias; **el archivo sigue en su lugar** y se edita en su programa: si cambia, AtlasGeo
vuelve a leer sus pasos y sube la versión. El LLM los ve con `workflow_list` / `workflow_info` y debe usarlos tal cual.
Las tools de workflows del LLM usan argumentos en inglés (`name`, `parameters`, `from_step`, `validate_only`, `force`,
`fixed_calibration`, `action`...); los nombres anteriores en español se siguen aceptando.

**Carpeta de workflows.** Eliges una carpeta tuya, que ya tengas o nueva (WebUI: *Workflows → Archivo → Carpeta de workflows*; puede estar
en OneDrive, Drive o un repositorio git), y AtlasGeo crea una subcarpeta por programa: `atlas`, `qgis`, `arcgis`,
`metashape` y `envi`. Las recetas que el LLM había guardado en tu perfil se mueven ahí solas. Lo que guardes ahí se registra solo, sin
`workflow add`, y ahí guarda el LLM las recetas que arma (`atlas`). Si aún no elegiste carpeta, el LLM no puede guardar
recetas. Si quitas del registro un workflow que está en la carpeta, no se vuelve a registrar solo. Para editar,
`workflow abrir` abre las recetas de AtlasGeo con el editor que elijas (`workflow editor`) y los modelos de cada
programa con su aplicación asociada; al guardar, AtlasGeo los vuelve a leer solo.

```bash
atlasgeo workflow carpeta "D:\Mis workflows"            # elige la carpeta y crea sus subcarpetas
atlasgeo workflow carpeta "D:\Mis workflows" --mover    # y mueve ahi tambien lo de la carpeta anterior
atlasgeo workflow carpeta                               # muestra la carpeta y sus subcarpetas
atlasgeo workflow editor code                           # abrir las recetas con VS Code (o antigravity, cursor...)
atlasgeo workflow editor --sistema                      # volver a la aplicacion asociada del sistema
atlasgeo workflow editor                                # editor actual y editores instalados
atlasgeo workflow abrir "NDVI agosto"                   # abre el workflow para editarlo
atlasgeo workflow abrir "NDVI agosto" --carpeta         # lo muestra en su carpeta
atlasgeo workflow abrir --carpeta                       # abre la carpeta de workflows
atlasgeo workflow add "D:\Descargas\cuencas.model3" --copiar   # lo copia a qgis\ de tu carpeta y registra la copia
```

```bash
atlasgeo workflow add "D:\Recetas\dron_rgb.xml" --nombre "Dron RGB estandar"
atlasgeo workflow add "D:\Recetas\clasificar.model"            # modelo de ENVI Modeler
atlasgeo workflow list                       # programa, version, estado (ok / actualizado / no_encontrado) y pasos
atlasgeo workflow show "Dron RGB estandar"   # pasos en orden con sus parametros (y entradas que pide el modelo)
atlasgeo workflow remove "Dron RGB estandar" # solo lo quita del registro: NO borra el archivo
atlasgeo workflow validate "Dron RGB estandar"  # orden y dependencias (p. ej. textura sin malla) ANTES de ejecutar
atlasgeo workflow validate cuencas --param DEM="D:\dem.tif"          # QGIS/ENVI: entradas obligatorias que faltan
atlasgeo workflow validate MiCaja --herramienta Inundacion           # ArcGIS: herramienta de la caja
atlasgeo workflow run "Dron RGB estandar" --project "D:\Obra\vuelo.psx"            # job fase por fase (headless)
atlasgeo workflow run "Dron RGB estandar" --project "D:\Obra\vuelo.psx" --target live   # en tu ventana de Metashape (auto|live|headless)
atlasgeo workflow run "Dron RGB estandar" --project "D:\Obra\vuelo.psx" --desde-paso 3   # retomar tras un error
atlasgeo workflow run clasificar --param INPUT_RASTER="D:\s2.dat" --output-dir "D:\salidas"   # modelo de ENVI
atlasgeo workflow template "D:\Recetas\dem_pendiente.atlas.json"   # receta de AtlasGeo de ejemplo para editar
atlasgeo workflow job                        # ultimas corridas de recetas de AtlasGeo (estado y paso en curso)
atlasgeo workflow job 3f9a1c2e               # pasos de una corrida, error y productos
atlasgeo workflow job 3f9a1c2e --cancelar    # la detiene en el siguiente control
```

`workflow job` consulta y cancela corridas de recetas AtlasGeo (`.atlas.json`). Para procesos largos ejecutados
desde un MCP, el seguimiento del vigilante se hace con `job_watch` y los avisos pendientes se consultan con
`job_events` (tools del LLM, no subcomandos de la CLI).

**QGIS y ArcGIS Pro** se ejecutan desde el LLM (`workflow_run`), que usa el programa conectado al gateway: QGIS con
su complemento abierto (`qgis_run_model`) y ArcGIS Pro con su worker de arcpy (`arcgis_run_model`). ENVI corre
también desde la CLI (`envi_run_model`): sus tareas en orden, pasando la salida de cada una a la siguiente; las
salidas finales van a `--output-dir` (por defecto `envi_outputs` junto a la entrada). Las salidas de QGIS y ArcGIS
deben quedar dentro de un workspace.

**Ejecucion** (Metashape): cada `<job>` del Batch Process es una fase; los pasos compuestos del GUI se traducen a la
API (*AlignPhotos* = MatchPhotos + AlignCameras; la nube densa genera antes los mapas de profundidad) y los parametros
del `.xml` se aplican tal cual (los que una tarea no conoce se informan como `parametros_ignorados`). Se guarda el
proyecto tras cada fase y, si una falla, el job indica `paso_fallido` para retomar desde ahi. Al terminar quedan junto
al `.psx` el reporte PDF de Metashape (`<proyecto>_reporte_metashape.pdf`) y el resumen de AtlasGeo
(`<proyecto>_reporte_atlasgeo.md/.json`: pasos, tiempos, calidad), y la corrida se registra en el cerebro enlazada a la
ficha del workflow. El LLM usa `workflow_validate` y `workflow_run`.

#### Recetas de AtlasGeo (`.atlas.json`)

Una automatización propia de AtlasGeo: encadena tools del gateway de **uno o varios programas** (Metashape, QGIS,
ArcGIS Pro, bases espaciales, Metashape...) y se repite siempre igual. La ejecuta el gateway paso a paso **sin el LLM**
(cero tokens por paso), como un job en segundo plano. Hay dos formas de crearla:

- **Que la arme el LLM**: con el editor de workflows abierto, la crea o edita **en vivo** (`workflow_canvas`): ves
  cada caja que agrega y solo guarda cuando lo apruebas; si el editor está cerrado, te pide abrirlo. Tras un
  procesamiento que salió bien en el chat, sin el editor abierto, "guarda esto como receta" usa `workflow_save` con
  las tools y argumentos exactos que funcionaron y la deja en la subcarpeta `atlas`, ya registrada.
- **Escribirla a mano**: `atlasgeo workflow template <archivo>` crea un ejemplo; edítalo. Si lo creas en la
  subcarpeta `atlas` de tu carpeta de workflows se registra solo; si no, regístralo con `atlasgeo workflow add`.

Todas las llaves van en inglés (la guía completa y ejemplos: [WORKFLOWS.md](WORKFLOWS.md); los parámetros
de cada herramienta para `arguments`: [HERRAMIENTAS.md](HERRAMIENTAS.md)):

```json
{
  "atlasgeo_workflow": 1,
  "name": "DEM clip and slope",
  "description": "Recorta el DEM por el AOI y calcula la pendiente",
  "inputs": {
    "dem":  {"type": "path", "description": "DEM de entrada"},
    "aoi":  {"type": "path"},
    "epsg": {"type": "integer", "default": 32718}
  },
  "steps": [
    {"id": "clip", "tool": "run_processing", "server": "qgis",
     "arguments": {"algorithm": "gdal:cliprasterbymasklayer",
                   "parameter": {"INPUT": "${inputs.dem}", "MASK": "${inputs.aoi}",
                                 "OUTPUT": "${workspace.path}/outputs/dem_aoi.tif"}}},
    {"id": "slope", "tool": "run_processing", "server": "qgis",
     "arguments": {"algorithm": "native:slope",
                   "parameter": {"INPUT": "${steps.clip.output.OUTPUT}", "OUTPUT": "${workspace.path}/outputs/slope.tif"}}}
  ],
  "outputs": {"slope": "${steps.slope.output.OUTPUT}"}
}
```

- **`inputs`**: lo que cambia entre corridas. `type` = `string`, `path`, `number`, `integer`, `boolean`, `object` o
  `array`; con `default` la entrada es opcional (o `"required": false`). Se pasan en `workflow_run(parameters=...)`.
- **`steps`**: `id` (minúsculas y `_`), `tool` (nombre de la tool del gateway), `server` (opcional: comprueba que la
  tool sea de ese programa), `arguments`, `wait` (por defecto `true`: si la tool lanza un job largo de Metashape o una
  exportación de Earth Engine, espera a que termine) y `timeout_min` (tope del paso). Un paso puede llamar a un workflow ya
  registrado de un programa con `"tool": "workflow_run"` y `"arguments": {"name": "<alias>"}`.
- **Referencias**: `${inputs.<nombre>}`, `${steps.<id>.<campo>}` (campo de la respuesta JSON de esa tool, ver
  [HERRAMIENTAS.md](HERRAMIENTAS.md); una respuesta en lista queda en `items`; si el paso
  esperó un job, su estado final queda en `${steps.<id>.job...}`) y `${workspace.path}` / `${workspace.name}`. Una
  cadena que es solo una referencia conserva el tipo del valor (número, lista...). Si el campo no existe, el paso falla
  y dice qué campos tenía la respuesta.
- **`outputs`**: productos finales; aparecen en el estado del job al terminar.
- **Pasos de código** (`gee_run_code`, `run_qgis_code`, `run_arcpy_code`, `run_idl_code`, `run_metashape_code`): el código va escrito en
  `code`, en un archivo (`code_file`, p. ej. el script que te pasó un colega; se lee al ejecutar, así siempre se usa su
  versión actual) o, en `gee_run_code`, como script guardado (`script_id`); una sola de las tres. Cada programa lo
  sigue inspeccionando al ejecutarlo.
- **No se permite** en una receta: borrar, cambiar de workspace, validar scripts (`validate_script`) ni poner
  confirmaciones (`confirm_destructive`, `confirm_global_write`...). Si un paso
  reemplazaría una salida que ya existe, el LLM te pregunta y relanza con `confirm_overwrite=true`.

La validación (`workflow validate` y `workflow_validate`) revisa las llaves, las referencias entre pasos y las
entradas; el gateway además comprueba que cada tool exista y que su programa esté conectado. La receta necesita un
workspace en foco: su avance queda en `<workspace>/.atlasgeo/workflow_jobs/<job_id>/` (`progress.json` y
`results.json`), el vigilante la sigue igual que un job de Metashape (`atlasgeo vigilante <job_id>`) y, si un paso
falla, se retoma con `from_step` reutilizando los resultados de los pasos anteriores. La corrida queda en el cerebro
enlazada a la ficha del workflow. Desde la CLI se consulta y se cancela (`workflow job`); se lanza desde el LLM
(`workflow_run`), porque usa los programas conectados al gateway.

### Configuracion del workspace: automatizacion, fotogrametria y modo vigilante (`workspace config`, `vigilante`)

Cada workspace decide como actua el LLM en los procesos largos y como se procesan sus fotos de dron; se guarda en
`<workspace>/.atlasgeo/settings.json` (tambien desde la WebUI: boton *Configuración* de cada workspace):

```bash
atlasgeo workspace config Prueba3                                   # ver la configuracion
atlasgeo workspace config Prueba3 --errores resolver --vigilante on # el LLM corrige solo + vigilante activo
atlasgeo workspace config Prueba3 --errores confirmar --vigilante off   # (por defecto)
atlasgeo workspace config Prueba3 --geoide EGM2008                 # fotos con altura elipsoidal -> s.n.m.
atlasgeo workspace config Prueba3 --geoide ninguno                  # solo UTM: alturas como vienen (por defecto)
atlasgeo workspace config Prueba3 --calibracion-fija on             # vuelos solo nadir sin puntos de control
atlasgeo vigilante f85dedd2                  # vigila un job: termina solo ante error, atasco o fin
atlasgeo vigilante f85dedd2 --intervalo 30 --atascado-min 60
atlasgeo vigilante --confirmacion 3fa2c1d0 --workspace Prueba3   # espera tu decision sobre una propuesta
atlasgeo confirmacion list                   # propuestas del LLM que esperan tu decision (--workspace para filtrar)
atlasgeo confirmacion aprobar 3fa2c1d0 --workspace Prueba3      # el LLM puede relanzar con su arreglo
atlasgeo confirmacion rechazar 3fa2c1d0 --workspace Prueba3     # el workflow no se relanza
```

- **`--errores resolver`**: ante un fallo el LLM corrige (max. 3 intentos) y retoma desde el paso fallido;
  **`confirmar`**: explica el error y deja su arreglo como **propuesta** (`job_confirmation`), que queda
  `esperando_confirmacion` en `<workspace>/.atlasgeo/confirmaciones.json`. Mientras no la apruebes (WebUI:
  *Workspaces → Confirmaciones*; CLI `confirmacion`; o diciéndoselo en el chat) `workflow_run` no relanza ese
  workflow. El LLM espera tu decisión con el vigilante (`--confirmacion`), sin gastar tokens.
- **Fotogrametria** (Metashape la usa por defecto al cargar fotos, alinear y en los workflows; lo pedido en el chat
  manda): `--geoide EGM2008` = las fotos traen altura elipsoidal y los productos salen en UTM + EGM2008
  (cualquier zona), sobre el nivel del mar; `--geoide ninguno` = solo UTM, las alturas quedan como vienen (elige
  esto si tu dron ya guarda la altura sobre el nivel del mar: con un geoide se corregiria dos veces);
  `--calibracion-fija on` = fija la camara del EXIF al alinear.
- **Modo vigilante**: un script de Python (cero tokens) lee el progreso del job; las fases terminadas solo se anotan.
  Ante un error, un job atascado o el fin deja el evento en `<workspace>/.atlasgeo/eventos.jsonl`, muestra una
  notificacion de Windows y **termina**, lo que reactiva al LLM que lo dejo en segundo plano (`job_watch` le da el
  comando). Si la sesion estaba cerrada, el LLM lo ve con `job_events` al volver.

---

### `project`
Proyectos registrados (= workspaces con ficha `.atlasgeo/ATLASGEO.md`) para retomar sin recargar.

```bash
atlasgeo project list
atlasgeo project resume mi_proyecto
atlasgeo project rm mi_proyecto
```

- **`list`**: lista los proyectos registrados.
- **`resume <name>`**: muestra la ficha y el mapa `.atlasgeo/ATLASGEO.md` del proyecto.
- **`rm <name>`**: des-registra el proyecto (alias de `workspace remove`, sin borrar archivos físicos).

---

## 6. Cerebros de conocimiento (`brains`)

Gestiona los dos cerebros: BASE (conocimiento del desarrollador, versionado) y APRENDIZAJE (perfil del usuario, no versionado).

```bash
atlasgeo brains status
atlasgeo brains list                            # tools, scripts, analisis y workflows que conoce el cerebro
atlasgeo brains stats                           # scripts creados vs reutilizados
atlasgeo brains sync                            # registra tools, scripts y workflows; marca lo borrado por fuera
atlasgeo brains compact                         # reescribe el cerebro de APRENDIZAJE sin versiones viejas ni borrados
atlasgeo brains compact --base                  # idem con el BASE (desarrollador, desde el repo, antes de commitearlo)
atlasgeo brains reindex                         # muestra que quitaria la migracion a referencias (--aplicar la hace)
atlasgeo brains export brain_base.zip           # empaqueta el cerebro BASE
atlasgeo brains import brain_base.zip           # importa un cerebro BASE entrenado
```

- **`status`**: estado de ambos cerebros (BASE y APRENDIZAJE).
- **`list`**: las tools, scripts, análisis y workflows que conoce el cerebro (son referencias: qué hacen y cómo se ejecutan, sin el código).
- **`stats`**: métrica de aprendizaje (scripts creados vs reutilizados).
- **`sync`**: pone el cerebro al día con las tools de las cajas AtlasGeo-AI, los scripts de la carpeta de scripts de la Biblioteca y los workflows registrados; lo borrado por fuera sale del cerebro (sus lecciones y errores quedan conectados a su programa). El gateway lo hace solo al arrancar. Earth Engine se mantiene con `atlasgeo gee sync`.
- **`compact [--base]`**: el grafo guarda cada cambio como una línea nueva (versiones de un nodo, borrados), así que crece con el uso. `compact` lo reescribe con solo lo vigente: mismos nodos y conexiones, menos espacio. Sin `--base` compacta el cerebro de APRENDIZAJE; con `--base`, el BASE (solo desde un checkout del código; conviene hacerlo antes de commitearlo).
- **`reindex [--aplicar]`**: migra un cerebro viejo a referencias. Sin `--aplicar` solo informa; con `--aplicar` sincroniza, quita los nodos de scripts y workflows sin referencia (los que guardaban código o tenían el id sin servidor) y borra las copias de código de `~/.atlasgeo/brain_learning/scripts/`.
- **`export <destino.zip>`**: empaqueta el cerebro BASE (para subir a producción).
- **`import <origen.zip>`**: reemplaza el grafo BASE por el del `.zip` (de `brains export`); del zip solo se leen los archivos `graph/*.jsonl`. Si el grafo trae algo que no sea skill o documento, no importa nada.

Para traer notas `.md` (por ejemplo de Obsidian) usa `atlasgeo ingest <carpeta>`: sus `[[enlaces]]` quedan como conexiones del cerebro.

---

## 7. Interfaz web (`ui`)

Abre el panel FastAPI de administración (dashboard + consola en vivo).

```bash
atlasgeo ui
atlasgeo ui --port 9000
```

- **`--port`**: puerto del servidor web (default `8787`).
- **Sesion**: `atlasgeo ui` no abre el navegador: muestra en la consola el enlace de sesion
  (`http://127.0.0.1:8787/?t=...`) para abrirlo a mano. El navegador guarda la sesion en una cookie y despues basta con `http://127.0.0.1:8787/`. Sin sesion, la
  pagina pide abrirla con `atlasgeo ui`: otra cuenta del mismo equipo no puede usar tu WebUI. El token vive en
  `~/.atlasgeo/gateway/webui_token` (solo tu usuario puede leerlo).

---

## 8. Gateway (servidor MCP)

El gateway es el servidor MCP unificado que expone TODAS las herramientas de los backends (qgis, spatialite, postgis, arcgis, lidar, etc.) a los clientes LLM a través de un solo punto. Normalmente **no lo lanzas a mano**: el cliente LLM lo arranca con el comando `atlasgeo-gateway` que `atlasgeo setup --auto` escribe en su config.

Todas las ventanas/clientes comparten **un único daemon** (TCP local) y un solo árbol de backends.

```bash
atlasgeo-gateway                  # arranca el gateway (lo que ejecuta el cliente LLM; entry point de pyproject)
python main.py                 # equivalente sin instalar

atlasgeo gateway status        # daemon compartido (vivo, pid, clientes) + backends up/down + en ejecución + jobs + últimas llamadas
atlasgeo gateway start         # levanta el daemon compartido si no hay uno (desacoplado de la consola)
atlasgeo gateway reload        # recarga EN CALIENTE: MCPs nuevos/quitados/cambiados y .env, sin cortar ventanas
atlasgeo gateway restart       # stop + start: recarga código, config y backends
atlasgeo gateway stop          # apaga el daemon compartido y todos sus backends
atlasgeo gateway stop --all    # además cierra relays, daemon y backends huérfanos: todo proceso que corre desde la instalación
atlasgeo gateway logs --lines 200 --server qgis -f   # registro centralizado (como la consola de la WebUI); -f sigue en vivo
atlasgeo gateway running       # llamadas a tools en ejecución, con su id
atlasgeo gateway cancel        # descarta las llamadas que quedaron «en ejecución» (un id, --server <srv> o todas)
atlasgeo gateway kill envi     # cierra el programa trabado que abrió AtlasGeo y descarta sus llamadas (--todas, --yes)
```

- **`gateway status`**: sonda en vivo al daemon + lectura del registro de actividad. Si no hay daemon: «Sin daemon compartido vivo» (se arranca solo con la próxima ventana que conecte).
- **`gateway start`**: si ya hay un daemon activo no hace nada; si no, lo lanza en segundo plano y espera a que responda (hasta 45 s).
- **`gateway reload`**: pide al daemon la misma recarga en caliente que la tool `atlasgeo_reload`: arranca los MCPs nuevos, detiene los quitados y reconecta los que cambiaron de config o `.env`; **no corta** las ventanas conectadas ni reinicia lo que no cambió. Imprime qué se inició/reinició/detuvo. Sin daemon vivo avisa y no falla. Si tu cliente LLM no ve las tools nuevas, reconecta su MCP o abre una conversación nueva (cachea la lista al conectar). No recarga **código Python** del gateway: para eso usa `restart`.
- **`gateway restart`**: apaga el daemon (misma lógica que `stop`), espera a que libere el puerto y lo vuelve a lanzar. Útil tras `git pull`, tras editar `atlasgeo_config.json` o al actualizar un MCP. Las ventanas conectadas reconectan solas en su siguiente llamada.
- **`gateway stop`**: envía la orden de apagado al puerto de control; si no responde, cierra el PID del lock file. Afecta a **todas** las ventanas conectadas: sus relays relanzan el daemon en la siguiente llamada a una tool.
- **Por qué «el proceso sigue vivo» tras `stop`**: `stop` solo controla el **daemon compartido**. Los procesos `atlasgeo-gateway.exe` que ves en el administrador de tareas los lanza **cada ventana de tu cliente LLM** (relays, o gateways autónomos con sus propios backends) y le pertenecen al cliente, no al daemon. Si no hay daemon (lock obsoleto o puerto libre), `stop` dice «No hay ningún daemon» y lista los `atlasgeo-gateway` que quedan. Para cerrarlos usa `stop --all`, o cierra/reinicia el MCP en tu cliente; el cliente los relanza al abrir una ventana nueva.
- **`gateway logs [--lines N] [--server <srv>] [-f|--follow]`**: las últimas líneas de todos los logs del perfil (`system`, `gateway` y el de cada servidor) en una sola cola ordenada por hora, igual que la consola de la WebUI. `--server` muestra solo uno (el nombre del archivo en `~/.atlasgeo/logs/`); `--follow` sigue mostrando lo nuevo hasta Ctrl+C.
- **`gateway running` / `gateway cancel [id] [--server <srv>]`**: lo mismo que destrabar la vista **Workflow** de la WebUI. `cancel` solo quita de la vista las llamadas que quedaron «en ejecución» (sin id, todas; con `--server`, las de ese servidor); no toca el proceso real.
- **`gateway kill <envi|qgis|metashape|arcgispro> [--todas] [--yes]`**: cierra el programa con sus procesos hijos y descarta sus llamadas. Por defecto solo cierra lo que abrió AtlasGeo; si el programa abierto es tuyo lo dice y no lo toca, y `--todas` lo cierra igual. Pide confirmación (se pierde lo que no esté guardado).
- **`stop --all`**: cierra cada árbol `atlasgeo-gateway` con sus backends (`taskkill /T` en Windows, `SIGTERM` en POSIX). El cliente LLM los verá desconectados hasta que reinicie su MCP. No toca `atlasgeo ui`.
- Para ver las herramientas disponibles desde un cliente LLM: `list_tools` / `list_generated_scripts`.

---

## 9. Diagnóstico y utilidades

```bash
atlasgeo doctor                                   # salud del sistema (servidores, deps, binarios, cerebro)
atlasgeo limpiar                                  # borra temporales y papelera con mas de 24 h (--horas N)
atlasgeo memory search "reproyeccion UTM" --limit 5 --sources scripts,learning
atlasgeo memory save "nota" --topic titulo --tags gis,crs
atlasgeo memory save "la banda es swir, no swir1" --sobre gee
atlasgeo ingest informe.pdf norma.docx            # a Markdown con MarkItDown (sin LLM); --destino auto|docs|skill, --nombre
atlasgeo ingest "C:\notas\espectral"            # una carpeta entera (recursivo); sus [[enlaces]] quedan conectados en el cerebro
atlasgeo ingest informe.pdf --modo convertir      # solo el Markdown, en la Biblioteca (documentos); no toca el cerebro
atlasgeo ingest norma.pdf --modo destilar --foco "retiros, pendientes"   # solo lo relevante, al cerebro de APRENDIZAJE
atlasgeo capabilities "calcular ndvi"             # qué tool cubre la tarea; sin texto = resumen; --gaps = lo que falta
atlasgeo experts list                             # plantel de agentes expertos
atlasgeo experts show atlasgeo-lidar
atlasgeo experts install --client claude --scope project   # --only id1,id2
atlasgeo workspace put mi_proyecto nube.laz capa.shp       # copia archivos al workspace (--force, --no-ingest)
atlasgeo workspace files mi_proyecto --categoria rasters
```

- **`limpiar [--horas N]`**: borra lo que AtlasGeo dejo en la carpeta temporal del sistema (`atlasgeo*`: sandbox, salidas de QGIS sin ventana, vistas previas de LiDAR, ENVI...) y lo que lleva mas de N horas en la papelera (`~/.atlasgeo/cache/trash`, archivos borrados desde la WebUI). Por defecto 24 h. El gateway y la WebUI hacen el mismo barrido al arrancar; lo que esta en uso se conserva.
- **`memory search <consulta>`**: consulta el cerebro. `--limit N` limita los resultados (default 10) y `--sources` filtra las fuentes: `scripts,logs,memoria,docs,skills,learning` (default: todas).
- **`memory save <nota>`**: guarda una lección en el cerebro de APRENDIZAJE. `--topic` pone el título y `--tags a,b` las etiquetas. `--sobre` la conecta a la tool, script, análisis, workflow o programa (`gee`, `qgis`...) del que trata.
- **`ingest <archivos o carpetas...>`**: convierte Word/PDF/Excel/PPT/HTML/Markdown a Markdown. Una carpeta se recorre entera (sin carpetas ocultas como `.obsidian` ni formatos que MarkItDown no lee); los `[[enlaces]]` entre sus notas quedan como conexiones del cerebro y dos archivos con el mismo nombre en subcarpetas distintas no se pisan. `--destino auto|docs|skill` elige dónde queda y `--nombre` el nombre (solo con un archivo). **Revisión de seguridad**: cada documento se revisa antes de guardarse; si trae frases que el LLM leería como órdenes (prompt-injection) no se guarda y se muestra el hallazgo; `--allow-risky` lo guarda igual (solo si confías en el origen). **Misma función en la WebUI**: pestaña **Documentos**. **Sin `--base` (lo normal), el documento va a tu cerebro de APRENDIZAJE** (`~/.atlasgeo/brain_learning/`), que sobrevive a las actualizaciones de AtlasGeo.
- **`ingest --modo convertir|destilar`**: los otros dos modos de la pestaña **Documentos**. `convertir` solo deja el Markdown en la carpeta `documentos` de la Biblioteca (no toca el cerebro; `--nombre` con un archivo). `destilar` conserva solo lo relevante (cifras, requisitos, definiciones, procedimientos; `--foco` = temas de interés) y lo guarda en el cerebro de APRENDIZAJE. Los dos pasan por la misma revisión de seguridad (`--allow-risky`). `--destino` y `--base` son solo del modo `cerebro`.
- **`ingest --base`** (solo mantenedores): guarda el documento en el cerebro BASE, que se distribuye dentro del paquete. Solo funciona desde un checkout del código; en una instalación con `uv tool install` el BASE es de solo lectura y el comando se rechaza. Los usuarios no deben usarlo.
- **`capabilities [consulta]`**: sin texto muestra el resumen de lo que cubren las herramientas; `--gaps` lista lo que falta.
- **`experts`**: `list` muestra el plantel (`atlasgeo-lidar`, `atlasgeo-teledeteccion`, `atlasgeo-sig`, `atlasgeo-datos`, `atlasgeo-fotogrametria`, `atlasgeo-documentalista`, `atlasgeo-conocimiento` y el coordinador `atlasgeo-coordinador`); `show <id>` detalla uno; `install` los instala como agentes del cliente con `--client claude|generic`, `--scope project|user` y `--only id1,id2`.
- **`workspace put <alias> <archivos...>`**: copia archivos dentro del workspace. `--force` sobrescribe los existentes y `--no-ingest` no convierte los documentos (Word/PDF) a Markdown. **`workspace files <alias> [--categoria C]`** lista lo catalogado.

---

## Flujo de prueba recomendado

```bash
# 0. Si atlasgeo no está en el PATH, usa la ruta del venv:
.\.venv\Scripts\atlasgeo --help      # ver todos los comandos

# 1. Inicializar y ver qué hay
atlasgeo init --default          # todo con valores por defecto (o 'atlasgeo init' guiado)
atlasgeo detect
atlasgeo mcp list
atlasgeo skill list

# 2. Registrar datos espaciales
atlasgeo spatialite add atlasgeo_spatial.sqlite --alias atlas
atlasgeo spatialite list
atlasgeo postgis add --alias prod --host localhost --user postgres --password "clave"
atlasgeo postgis list

# 3. Cargar un proyecto (workspace)
atlasgeo workspace create demo --path "C:\mis\datos"
atlasgeo workspace list
atlasgeo workspace rescan demo

# 4. Configurar el cliente LLM (ej. opencode)
atlasgeo setup --client opencode          # primero ver el JSON exacto de opencode
atlasgeo setup --auto --client opencode   # luego escribirlo

# 5. Panel web
atlasgeo ui

# 6. Estado del gateway
atlasgeo gateway status
```

## Google Earth Engine (`gee`)

Procesa en la nube de Google (composites sin nubes, índices, series de tiempo) y descarga solo el resultado.
Dependencia incluida en AtlasGeo (`earthengine-api`); si falta, reinstala AtlasGeo.

| Comando | Qué hace |
|---|---|
| `atlasgeo gee status` | Muestra si hay paquete, sesión de Google, proyecto y verificación, y el siguiente paso |
| `atlasgeo gee login [--force]` | Abre la página de Google para iniciar sesión (la primera vez); `--force` cambia de cuenta |
| `atlasgeo gee project <id>` | Guarda el ID del proyecto de Google Cloud (registrado en Earth Engine, uso no comercial) |
| `atlasgeo gee verify [--project <id>]` | Comprueba la conexión con una operación mínima en los servidores de Google |
| `atlasgeo gee logout` | Borra el token local (no toca tu cuenta de Google) |
| `atlasgeo gee install-js` | Instala el cliente JavaScript (`@google/earthengine`) para las recetas en JS; requiere Node |
| `atlasgeo gee tools` | Sube o actualiza las tools de AtlasGeo-AI en tu repositorio de tools del Code Editor y muestra cómo importarlas con `require` |
| `atlasgeo gee scripts [ruta]` | Sin ruta, tus repositorios; con `<repo>` o `<repo>/<carpeta>`, sus scripts; con un script, su código |
| `atlasgeo gee move <origen> <destino> [--overwrite]` | Mueve o renombra un script (`<repo>/<carpeta>/<nombre>`), también a otra carpeta o repositorio |
| `atlasgeo gee delete <ruta> [--yes]` | Borra un script del Code Editor (queda en el historial git; pide confirmación) |
| `atlasgeo gee sync [--force]` | Rastrea tus repositorios (y los que sigues) y registra en el cerebro los scripts y tools nuevos o cambiados; corre solo cada 10 min mientras el servidor de GEE está activo |
| `atlasgeo gee follow [repo] [--write]` | Registra un repositorio que un colega te compartió (`users/<u>/<repo>` o el enlace `accept_repo`) con su modo: lectura, o escritura con `--write` (AtlasGeo puede guardar ahí); sin argumento, lista los registrados. También en *Sistema › Configuración › Earth Engine* |
| `atlasgeo gee unfollow <repo>` | Lo quita y borra sus referencias del cerebro |
| `atlasgeo gee assets list [--parent <id>]` | Tus assets de Earth Engine (2 niveles de carpetas desde tus raíces; `--parent` lista solo esa carpeta) |
| `atlasgeo gee assets upload <archivo> [--nombre] [--bucket]` | Sube un vector (`.geojson`, `.shp` con sus `.dbf/.shx/.prj`, `.gpkg`, `.kml`, `.csv`) o un GeoTIFF como asset (GeoTIFF: `--bucket` de Cloud Storage). Nunca sobrescribe; la ingestión corre en Google |
| `atlasgeo gee assets delete <id> [--yes]` | Borra un asset tuyo (imagen, tabla o colección; las carpetas no). Pide confirmación |
| `atlasgeo gee aoi show --workspace <ws>` | Área activa del workspace: la región que usa el LLM |
| `atlasgeo gee aoi set <archivo> --workspace <ws> [--filtro <texto>]` | Usa un archivo de polígonos del workspace como área activa; `--filtro` se queda con los polígonos cuyo atributo contiene ese texto |
| `atlasgeo gee aoi clear --workspace <ws>` | Quita el área activa (el archivo no se borra) |

En la WebUI: pestaña **Google Earth Engine** (conectar, proyecto, área de interés, assets, editor de scripts y
exportaciones). La región puede ser un rectángulo o los polígonos de tu archivo (.shp/.geojson/.gpkg/.kml/.zip, con
filtro por nombre). El código que escribe el LLM no se guarda en local: se sube a tus repositorios del Code Editor,
donde tú digas (`<repo>/<carpeta>/<nombre>`; la carpeta se crea si no existe), y se vuelve a ejecutar desde ahí
cambiando solo el área, las fechas, las nubes o los umbrales.

**Repositorios del Code Editor**

| Qué | Cómo |
|---|---|
| Tu usuario | En *Sistema › Configuración › Earth Engine* indicas `users/<usuario>`: AtlasGeo lista tus repositorios |
| Repositorio de tools | Crea una vez **`AtlasGeo-AI`** (*Scripts › NEW › Repository*): solo tools reutilizables, en carpetas de primer nivel (`preproceso/nubes`, `escenas/buscar`, `mosaicos/cobertura`) |
| Tus análisis | En tus demás repositorios, como quieras. AtlasGeo los lista, ejecuta, guarda, mueve y borra (con confirmación) por su ruta `<repo>/<carpeta>/<nombre>` |
| Repositorios de un colega | Google no permite listarlos: regístralos con `atlasgeo gee follow <enlace> [--write]`. Solo guarda en los de escritura |
| Cerebro | Cada script queda referenciado (ruta, descripción, `PARAMS`, salidas, tools que usa; nunca el código). Se actualiza al guardar, mover o borrar y cada 10 min mientras el servidor de GEE está activo (`atlasgeo gee sync` lo hace en el momento) |

- **Descripción y tags:** las escribes en el encabezado y mandan; si faltan, AtlasGeo las deduce del código.
- Un módulo con `exports.` y sin `EXPORT` se reconoce como tool, esté donde esté.
- **Estándar de todo script:** `var aoi = AOI;` (en el Code Editor cámbiala por tu geometría), lo variable en `PARAMS` y el
  resultado en `EXPORT` (uno, o `{nombre: resultado}` para varios archivos).
La resolución va en `PARAMS.scale` (metros): las bandas se llevan a esa resolución (bilineal si es más fina, promedio
si es más gruesa) y se exporta a esa misma salvo que indiques otra.

En JavaScript, la máscara de nubes, la búsqueda de escenas y el mosaico no se reescriben en cada script: se importan
del repositorio de tools (AtlasGeo las sube solas al guardar un script que las usa, o con `atlasgeo gee tools`):

| Módulo | Qué hace |
|---|---|
| `preproceso/nubes` | Una función por sensor (`sentinel2`, `landsat89`, `landsat457`): `preparar(img)` quita nubes, sombras y cirros con su banda de calidad, pasa a reflectancia y nombra las bandas `blue`, `green`, `red`, `nir`, `swir`, `swir2`; `preparar_estricto(img)` además quita un margen alrededor de cada nube (60 m en Sentinel-2, 90 m en Landsat) |
| `escenas/buscar` | `escenas(sensor, aoi, inicio, fin, max_nubes)`: filtra por las nubes de la escena y, si no queda ninguna, por las nubes sobre tu área |
| `mosaicos/cobertura` | `mosaico(escenas, sensor, aoi)`: imagen de UNA fecha, la escena con menos nubes sobre el área; si no la cubre entera, rellena solo con tiles del mismo día (máscara estricta). Si el hueco que queda es menor al 15 % del área se completa con la escena base sin máscara (queda su nube); si no, queda sin dato. Relleno con fechas anteriores solo si lo pides: `{fechas_anteriores: true, max_dias: 5, inicio: PARAMS.date_start}`. Trae las bandas `calidad` (0 base, 1 mismo día, 2 fecha anterior, 3 nube que se dejó) y `fecha` por píxel, y `cobertura_pct` y `composicion_pct`. `mediana(...)` para un compuesto del periodo |

```javascript
var nubes = require('users/<usuario>/<repo de tools>:preproceso/nubes');
var buscar = require('users/<usuario>/<repo de tools>:escenas/buscar');
var cobertura = require('users/<usuario>/<repo de tools>:mosaicos/cobertura');
var aoi = AOI;
var s2 = nubes.sentinel2;
var escenas = buscar.escenas(s2, aoi, PARAMS.date_start, PARAMS.date_end, PARAMS.cloud_max);
var img = cobertura.mosaico(escenas, s2, aoi, {scale: PARAMS.scale});      // resolucion de tus productos (m)
var EXPORT = {ndvi: img.normalizedDifference(['nir', 'red']).rename('ndvi')};
```

Herramientas del LLM: `gee_status`, `gee_catalog` (busca en todo el catálogo de
GEE y da la ficha de cada colección), `gee_search`, `gee_run_code` (con los helpers `gee.*`: colección, máscara de
nubes y exportación; los índices y análisis se escriben en el script), `gee_preview` (mapa y estadísticas antes de exportar), `gee_export` (imagen o tabla al
workspace, Drive, Cloud Storage o asset: tif, cog, shp, geojson, csv, kml, gpkg…),
`gee_task_status`, `gee_download_export` (baja una exportación de Drive al workspace) y `gee_validate_output` (comprueba
un GeoTIFF o un vector). Un script de tu Code Editor se vuelve a correr con `gee_run_code` (`script_id` y `params`; su
sección `export_*` baja el resultado) y se previsualiza con `gee_preview`.
Configuración en la sección `gee` de `~/.atlasgeo/atlasgeo_config.json`; variable `ATLASGEO_GEE_PROJECT` la sobrescribe.

## Google Colab (`colab`)

Ejecuta Python en **tu** máquina de Google Colab (la cuenta gratuita basta) en vez de en tu equipo: análisis espacial,
estadística espacial, entrenamiento de modelos y Earth Engine en Python. Usa la API pública oficial de Colab. La
máquina y el kernel se comparten entre la CLI, la pestaña **Teledetección › Colab** de la WebUI y el LLM: lo que
ejecuta cualquiera de los tres aparece en la pestaña con sus gráficos, tablas y mapas. Dependencia incluida en
AtlasGeo (`google-colab-cli`).

**Primera vez:** `atlasgeo colab login` (con la cuenta dueña de tu proyecto de Google Cloud; es un inicio de sesión
distinto al de Earth Engine) y `atlasgeo colab enable-api` (habilita sin costo las APIs de Colab y Drive en ese
proyecto). El proyecto de cuota es el de Earth Engine salvo que indiques otro.

| Comando | Qué hace |
|---|---|
| `atlasgeo colab status` | Sesión de Google, proyecto de cuota, máquina encendida, apagado automático y siguiente paso |
| `atlasgeo colab login [--force]` | Abre la página de Google para iniciar sesión en Colab; `--force` cambia de cuenta |
| `atlasgeo colab logout` | Revoca el token y lo borra del almacén de credenciales del sistema |
| `atlasgeo colab enable-api` | Habilita las APIs de Colab y Drive en el proyecto de cuota |
| `atlasgeo colab config [--project <id>] [--idle-minutes N] [--llm-accelerators si\|no] [--drive-autosave si\|no] [--geo-checks si\|no]` | Sin opciones muestra los ajustes; `--project` cambia el proyecto de cuota (vacío = el de Earth Engine), `--idle-minutes` los minutos sin uso antes de apagar la máquina (5–720, por defecto 30), `--llm-accelerators` si el LLM puede pedir GPU/TPU, `--drive-autosave` si se guarda la carpeta de trabajo en Drive antes de apagar la máquina (por defecto no) y `--geo-checks` los avisos geoespaciales al terminar cada celda: capas con distinto CRS en una misma operación, capas sin CRS, áreas o distancias en grados y geometrías inválidas (por defecto sí) |
| `atlasgeo colab machines` | Máquinas que tu cuenta puede usar (CPU, T4, V5E1…) y tu suscripción |
| `atlasgeo colab connect [--accelerator CPU]` | Enciende la máquina (o reutiliza la encendida); `--accelerator` T4, V5E1… según `colab machines` |
| `atlasgeo colab stop` | Apaga y borra la máquina: deja de gastar cuota (se pierden variables y archivos no bajados) |
| `atlasgeo colab interrupt` | Interrumpe la ejecución en curso (las variables se conservan) |
| `atlasgeo colab restart` | Reinicia el kernel: se pierden todas las variables |
| `atlasgeo colab run <archivo> [--timeout N]` | Ejecuta un `.py` (o todas las celdas de código de un `.ipynb`) e imprime la salida; `--timeout` = segundos máximos sin mensajes del kernel (0 = sin límite). Las figuras se ven en la pestaña Colab |
| `atlasgeo colab history [--limit N]` | Últimas ejecuciones: id, quién (tú, el LLM, un workflow), estado y primera línea |
| `atlasgeo colab files [ruta]` | Lista la carpeta de trabajo de la máquina (`/content/atlasgeo`) o una subcarpeta |
| `atlasgeo colab upload <archivo> [--remote <ruta>]` | Sube un archivo a la carpeta de trabajo (por trozos si es grande) |
| `atlasgeo colab download <remoto> --workspace <ws>` | Baja un archivo a `<workspace>/outputs/colab/` sin sobrescribir (hasta 1 GB; las carpetas, comprímelas antes) |
| `atlasgeo colab drive list` | Archivos guardados en `Mi unidad/AtlasGeo-AI/colab` (solo los que guardó AtlasGeo) |
| `atlasgeo colab drive save [rutas…]` | Guarda en Drive archivos o carpetas de la máquina (sin rutas, toda `/content/atlasgeo`); pasan directo de la máquina a Drive, lo que no cambió no se vuelve a subir y lo que cambió queda como nueva versión |
| `atlasgeo colab drive load <rutas…>` | Trae archivos de Drive a la máquina encendida, a la misma ruta (sin sobrescribir: agrega `_2`) |
| `atlasgeo colab drive download <ruta> --workspace <ws>` | Baja un archivo de Drive a `<workspace>/outputs/colab/` sin encender la máquina |
| `atlasgeo colab drive hide <carpeta>` | Oculta una carpeta de la carpeta de Drive de AtlasGeo en la pestaña Colab y en `colab drive list` (en Drive no cambia nada) |
| `atlasgeo colab drive show <carpeta>` | Vuelve a mostrar una carpeta oculta |
| `atlasgeo colab notebook <nombre> [--ids …] [--ultimas N]` | Guarda en `Mi unidad/AtlasGeo-AI/colab` un cuaderno `.ipynb` con las ejecuciones elegidas (`--ids`) o las últimas N terminadas (`--ultimas`, 10 por defecto), con sus salidas, y da el enlace para abrirlo en Colab. Con el mismo nombre lo actualiza (Drive guarda la versión anterior) |
| `atlasgeo colab layer send <spatial_db\|postgis\|file> [--name <base>] [--table <tabla>] [--schema <esquema>] [--path <archivo>] [--where <filtro>] [--workspace <ws>] [--variable <nombre>] [--sheet <hoja>] [--x <col> --y <col> --crs <EPSG>]` | Abre una capa o una tabla en el kernel como variable, como celda del cuaderno con su linaje: una capa llega como GeoDataFrame (o raster con rasterio), una tabla como DataFrame de pandas. De una base registrada (SpatiaLite/GeoPackage, PostGIS o Supabase) solo viaja el subconjunto `--where`; las tablas sin geometría también. De un workspace o de la biblioteca: capas, CSV (detecta separador y codificación), Excel (`--sheet`) y Parquet/GeoParquet. Con `--x`, `--y` y `--crs`, una tabla con coordenadas llega como GeoDataFrame de puntos. Con `--workspace` llega reproyectada a su UTM |
| `atlasgeo colab layer tables <spatial_db\|postgis> --name <base> [--schema <esquema>]` | Tablas de una base registrada, con su tipo de geometría o «sin geometría» (llegan a Colab como DataFrame). En PostGIS y Supabase lista todos tus esquemas (sin los del sistema: auth, storage, extensions…); `--schema` limita a uno |
| `atlasgeo colab layer list` | Capas del kernel (con su CRS) y archivos espaciales de la carpeta de trabajo |
| `atlasgeo colab layer get --workspace <ws> [--variable <capa>] [--path <archivo>] [--open qgis\|arcgispro]` | Baja a `<workspace>/outputs/colab/` una capa del kernel (como GeoPackage) o un archivo espacial de la máquina (un shapefile con sus compañeros); `--open` además la carga en QGIS o ArcGIS Pro (necesita el gateway en ejecución) |
| `atlasgeo colab report <titulo> --workspace <ws> [--ids …] [--ultimas N] [--no-code]` | Informe HTML autónomo en `<workspace>/outputs/colab/informes/` con el código (salvo `--no-code`), los resultados (texto, tablas, gráficos, mapas) y el linaje de los datos (capas enviadas y scripts usados) |
| `atlasgeo colab script list` | Tools reutilizables de Colab (`~/.atlasgeo/tools/colab/`) con sus parámetros |
| `atlasgeo colab script save <script_id> --description <frase> [--ids …] [--ultimas N]` | Guarda el código de ejecuciones que funcionaron como tool reutilizable en `~/.atlasgeo/tools/colab/` (código y ficha, junto a las tools de los demás programas; el cerebro guarda solo su referencia). Lo que cambia entre corridas va en un diccionario literal `PARAMS = {...}`. Con el mismo nombre la reemplaza (la anterior queda en `_versions/`) |
| `atlasgeo colab script run <script_id> [--param clave=valor …]` | Ejecuta un script guardado en la máquina reemplazando solo los valores de `PARAMS` indicados (el valor se lee como JSON si puede: números, listas, `true`) |
| `atlasgeo colab script remove <script_id>` | Quita una tool de Colab: su código se archiva en `_versions/`, su ficha se borra y su referencia sale del cerebro. Borrar el cuaderno o las celdas no la quita: es una copia independiente |

**La máquina.** Una por usuario, compartida. Se apaga sola tras los minutos sin uso configurados (lo revisan el
servidor MCP y la pestaña abierta) y Google la puede apagar antes por los límites de la cuenta gratuita: AtlasGeo lo
detecta y lo dice. La carpeta de trabajo es `/content/atlasgeo`. Si tienes Earth Engine configurado, cada kernel nuevo
trae `ee` inicializado con tu proyecto (solo viaja un token de acceso temporal, se renueva cada 45 min). Los widgets
(`geemap.Map`, ipyleaflet, ipywidgets) se muestran embebidos: zoom, capas y controles funcionan, los callbacks de
Python no.

Herramientas del LLM: `colab_status`, `colab_connect` (solo CPU salvo que permitas GPU/TPU), `colab_run_code` (al LLM
vuelven el texto, el error y las rutas de las figuras), `colab_files`, `colab_upload` (solo archivos de un workspace o
de la biblioteca global), `colab_download`, `colab_interrupt`, `colab_restart` y `colab_stop`. En un workflow,
`colab_run_code` es una caja de código con un archivo `.py`.
Ajustes en la sección `colab` de `~/.atlasgeo/atlasgeo_config.json`; el token de Google, en el almacén de credenciales del sistema.

## ArcGIS Pro: puente en vivo

```
atlasgeo arcgis install-addin     # instala el add-in "AtlasGeo AI Bridge" (elige la variante segun tu Pro; reinicia Pro)
atlasgeo arcgis status            # version de Pro, add-in instalado y si el puente esta activo
atlasgeo arcgis uninstall-addin
```

Con el puente activo, `load_layers_in_arcgis` carga las capas en el mapa activo de tu sesion, sin crear proyectos.
Sin puente, escribe un `.aprx` y lo abre en Pro.

## ENVI: puente en vivo

```
atlasgeo envi install-extension     # instala la extension "AtlasGeo Bridge" (.sav) en ~/.idl/envi/extensions5_6 (reinicia ENVI)
atlasgeo envi status                # version de ENVI, extension instalada y si el puente esta activo
atlasgeo envi uninstall-extension
```

También se instala sola en `atlasgeo init` si se detecta ENVI, y desde la WebUI (Sistema → Configuración →
"Puentes en vivo", junto al add-in de ArcGIS Pro, con su estado: sin instalar, versión antigua, instalado, conectado).

Con la extension, las tools de ENVI (`run_envi_task`, `envi_display`, `run_idl_code`...) trabajan en **tu ventana de
ENVI abierta**, igual que el add-in de ArcGIS Pro. En el menu de extensiones de ENVI, "AtlasGeo Bridge
(conectar/desconectar)" deja de prestarle la ventana a AtlasGeo y la vuelve a conectar. Si no hay ningun ENVI abierto,
AtlasGeo abre uno (sin el editor IDL Workbench) y `envi_close_session` puede cerrarlo; tu ventana nunca la cierra.
Cada pedido corre en el hilo de la ventana de ENVI: mientras dura, ENVI no responde.
ENVI corre en modo runtime (no compila `.pro`): `run_idl_code` ejecuta una sentencia por linea (bloques en una sola
linea: `if c then begin & a = 1 & endif`). La extension se distribuye compilada; si cambias
`envi/bridge/atlasgeo_bridge.pro`, recompilala con `python atlasgeo_ai/builtin_mcps/envi/bridge/build.py`.
Variables opcionales del `.env`: `ENVI_HOME`, `ENVI_IDL_EXE` (cualquier ejecutable de `IDL88\bin\bin.x86_64`),
`ENVI_USER_EXTENSIONS_DIR` (si tu ENVI usa otra carpeta de extensiones) y `ENVI_PERSISTENT=0` (sin ventana, un ENVI
por llamada).

## RustGIS: plugin AtlasGeo-AI

```
atlasgeo rustgis install-plugin      # registra el plugin AtlasGeo-AI en RustGIS (una vez)
atlasgeo rustgis status              # instalado, desde que carpeta y con que tools
atlasgeo rustgis uninstall-plugin    # lo quita de RustGIS (tus tools siguen en su carpeta)
```

El plugin es la carpeta `~/.atlasgeo/tools/rustgis/`: un `main.py` que corre con el Python de AtlasGeo, el
`plugin.json` que AtlasGeo regenera y un `.py` por tool. Las tools aparecen en la caja de herramientas de RustGIS,
grupo Plugins > AtlasGeo-AI. RustGIS carga sus plugins al arrancar: una tool nueva aparece al reiniciar RustGIS
(el cambio de codigo de una tool existente se aplica al momento). Sin ventana, `rustgis-cli` siempre usa el
`plugin.json` actual.

## Metashape: puente en vivo y catalogo de la API

```
atlasgeo metashape install-bridge    # copia "AtlasGeo Bridge" a %LOCALAPPDATA%\Agisoft\Metashape Pro\scripts (reinicia Metashape)
atlasgeo metashape status            # ejecutable, puente instalado y si tu ventana esta conectada
atlasgeo metashape uninstall-bridge
atlasgeo metashape catalog           # regenera el catalogo de la API instalada (lo usa search_metashape_api)
```

Metashape se autodetecta en `Program Files\Agisoft\Metashape*`; `METASHAPE_EXE` en `~/.atlasgeo/.env` lo fuerza.
El `python.exe` que trae la instalacion NO sirve como `METASHAPE_PYTHON_PATH` (el modulo `Metashape` solo existe dentro
de `metashape.exe`): esa variable es solo para un Python aparte con la rueda oficial `Metashape-*.whl`.

También se instala en `atlasgeo init` si se detecta Metashape, desde la WebUI (Sistema → Configuración → "Puentes en
vivo") y solo cuando AtlasGeo abre Metashape. Con el puente, las tools (`metashape_project_info`,
`metashape_run_stage`, `metashape_import_raster`, `call_metashape_method`...) trabajan en **tu ventana abierta**: el menu
"AtlasGeo-AI" de Metashape tiene Conectar / Desconectar / Estado y el submenú Tools con tus tools guardadas. Sin ventana conectada trabajan headless (un Metashape
invisible por pedido) sobre el `.psx` que indiques; `target` en cada tool fuerza `live` o `headless`. Los procesos
largos (etapas, pipeline, exportaciones) son jobs: `get_job_status` / `cancel_job`. Variables opcionales:
`METASHAPE_SCRIPTS_DIR` (si tu Metashape usa otra carpeta de scripts).

## Dependencias opcionales (`install extras`)

El paquete base es ligero. Lo que solo necesitan algunas funciones va en **extras**; no se instalan solos.
Si usas una herramienta cuyo extra falta, AtlasGeo responde con el comando exacto que lo instala,
y `atlasgeo doctor` muestra qué extras faltan.

| Extra | Desbloquea | Sin él |
|---|---|---|
| `lidar` | Nubes `.las`/`.laz`: clasificación, MDT/MDS/CHM y ML acelerado en GPU NVIDIA (laspy, lazrs, xgboost) | Las tools de LiDAR devuelven «Falta 'laspy'…» con el comando para instalarlo |
| `lidar-pdal` | PDAL nativo (SMRF/PMF). Necesita `libpdal`, mejor con conda | LiDAR usa laspy (más lento) |
| `geo` | Scripts del LLM con geopandas, fiona, pyogrio, scipy, psycopg | Esos scripts fallan al importar |
| `remote_sensing` | Búsqueda STAC (pystac-client) y rasters (rasterio) | `search_stac` y las descargas no funcionan |

```bash
atlasgeo install extras                 # lista los extras y qué falta en este entorno
atlasgeo install extras lidar geo       # instala varios a la vez (se acumulan con los ya instalados)
atlasgeo install extras lidar,geo       # equivalente
atlasgeo install extras --all           # todos, excepto lidar-pdal
atlasgeo install extras lidar --dry-run # solo muestra el comando, no instala
```

El comando instala **en el mismo entorno donde corre AtlasGeo**, así que funciona con `uv tool install`, donde un
`pip install` suelto no llegaría a AtlasGeo:

- **Instalado con `uv tool install`:** reinstala la herramienta con `--with <paquetes>`, sumando lo que ya tenías registrado.
  Los extras quedan en el registro de uv y **sobreviven a `uv tool upgrade atlasgeo-ai`**.
  Si se instaló desde un `.whl`, reinstala desde ese mismo archivo; si lo moviste o borraste, el error indica el comando
  para reinstalar con el extra incluido (`uv tool install "<ruta>.whl[lidar]" --force`).
- **Checkout del repo:** `uv sync --inexact --extra …` (no borra lo que ya hay).
- **Otro entorno (venv):** `uv pip install --python …`.

Usa `--dry-run` para ver el comando exacto que se ejecutaría en tu caso.

## Desinstalar

Un solo comando hace todo, en el orden correcto:

```bash
atlasgeo uninstall
```

Equivale a:

```bash
atlasgeo setup --remove --all      # 1. quita atlasgeo-gateway de la config de TODOS los clientes LLM (con backup)
atlasgeo gateway stop --all        # 2. cierra daemon, gateways y backends (si siguen vivos bloquean la carpeta)
uv tool uninstall atlasgeo-ai      # 3. quita el programa
```

`atlasgeo uninstall` lanza el paso 3 en segundo plano al terminar, porque en Windows no se puede borrar un `.exe` en
uso. No ejecutes `uv tool uninstall` con el gateway aún vivo: falla con "el proceso no tiene acceso al archivo" y deja
la instalación a medias. Si una instalación vieja no tiene `atlasgeo uninstall`, usa los tres pasos a mano.
Para **actualizar** no hace falta quitar los clientes: `atlasgeo gateway stop --all` y luego `uv tool install --force <.whl>`.

Tus datos (cerebro de aprendizaje, workspaces, skills, `.env`, logs, modelos de LiDAR) viven en `~/.atlasgeo` y
**no se borran** al desinstalar ni al actualizar. Si ya no los quieres, borra esa carpeta a mano.
Si desinstalaste sin quitar los clientes, cada cliente mostrará el MCP como fallido hasta que borres su entrada.

## LiDAR: clasificación con machine learning (`lidar`)

Requiere el extra `lidar` (laspy + xgboost; scikit-learn y scipy vienen de serie): `atlasgeo install extras lidar`.

```
atlasgeo lidar classify nube.laz                      # ML "auto": aprende de la propia nube, sin calibrar nada -> nube_ml.laz
atlasgeo lidar classify nube.laz --preview            # queda en vista_previa_lidar/ junto a la nube (WebUI > LiDAR: guardar o descartar)
atlasgeo lidar commit vista_previa_lidar/nube_ml.las --nombre final   # lo guarda junto a la nube original (nunca sobrescribe)
atlasgeo lidar discard vista_previa_lidar/nube_ml.las # lo borra de la vista previa (el original no se toca)
atlasgeo lidar classify nube.laz --save-model zona    # guarda el modelo para reutilizarlo en otras hojas
atlasgeo lidar classify hoja2.laz --model zona        # aplica el modelo guardado (misma clasificación entre hojas)
atlasgeo lidar train oficial1.laz oficial2.laz --name zona   # supervisado: aprende de nubes YA clasificadas
atlasgeo lidar models                                 # modelos guardados (~/.atlasgeo/biblioteca/modelos/lidar)
atlasgeo lidar classify nube.laz --method ground|noise|vegetation   # métodos clásicos (SMRF/PMF, ruido, altura)
atlasgeo lidar classify nube.laz -o salida.laz         # --output: salida (default <nube>_ml.las junto al original)
atlasgeo lidar classify nube.laz --min-building-height 3   # altura mínima de un edificio en m (default 2.5)
atlasgeo lidar classify nube.laz --no-smooth           # sin suavizado por vecinos
atlasgeo lidar classify nube.laz --only-unclassified   # solo toca los puntos sin clasificar (clases 0/1)
atlasgeo lidar classify nube.laz --device cpu          # auto (default): GPU si funciona, si no CPU/RAM; también gpu | cpu
atlasgeo lidar train oficial1.laz --name zona --replace   # reemplaza el modelo existente desde cero (default: acumula)
atlasgeo lidar train oficial1.laz --name zona --device cpu
atlasgeo lidar info nube.laz
atlasgeo lidar classify nube_suelo.laz --method complete   # con el suelo hecho: ruido 7, edificios 6, vegetación 3/4/5, resto 1
atlasgeo lidar dem nube_suelo.laz --resolution 0.5    # MDT GeoTIFF: malla TIN; huecos sin suelo en suave; fuera de cobertura sin dato
atlasgeo lidar dem nube_suelo.laz -o mdt.tif          # --output: salida (default <nube>_dtm.tif, nunca pisa un archivo existente)
atlasgeo lidar dem nube_suelo.laz --surface dsm       # DSM (superficie superior: techos y copas)
atlasgeo lidar dem nube_suelo.laz --sin-relleno       # deja los planos del TIN en los huecos sin suelo
atlasgeo lidar dem nube_suelo.laz --sin-huellas       # no alisa las huellas de edificios
```

**Resolución del MDT:** debe ser al menos igual a la separación media de los puntos de suelo (el comando y la WebUI la
informan). Más fina, entre punto y punto solo hay triángulos y el relieve sale facetado.

En la WebUI (pestaña LiDAR) los botones de clasificar muestran el resultado en el visor ANTES de guardarlo;
la barra "Vista previa · sin guardar" ofrece Guardar en el workspace (nunca sobrescribe), Descargar o Descartar.

Nubes grandes (memoria acotada): botón **Zonas** del visor. Pasa a planta, arrastra para dibujar rectángulos
(nombres automáticos «Zona 1», «Zona 2»…, editables) y **Procesar zonas** los clasifica con ML uno tras otro en
un solo trabajo, leyendo del archivo solo cada rectángulo (RAM = una zona, con 15 m de margen para los bordes;
los solapes no se duplican). **Detener** (en el panel o en la consola) para tras la etapa en curso y conserva
las zonas ya terminadas. La vista previa también se lee por bloques, sin cargar la nube entera.
