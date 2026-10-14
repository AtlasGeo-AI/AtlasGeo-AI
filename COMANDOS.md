# AtlasAI - Guía rápida de comandos

CLI determinista del agente (sin LLM, no consume tokens). Ejecutar desde la raíz del repositorio:

```bash
# Instalado en el venv
.venv\Scripts\atlas-ai <comando> [parámetros]

# O sin instalar (idéntico)
python atlas-ai.py <comando> [parámetros]
```

> **IMPORTANTE (PATH):** El binario `atlas-ai` se instala según el caso de uso (este proyecto NO usa `pip`):
> - **Desarrollo** (editar el código del repo): `uv sync` → instala el paquete editable en `.venv` y el binario
>   queda en `.venv\Scripts\atlas-ai.exe` (actívelo con `.venv\Scripts\Activate.ps1` o use esa ruta explícita).
> - **Usuarios normales** (sin el repo, uso global): `uv tool install atlas-ai` → instala el paquete en un
>   entorno aislado y expone `atlas-ai`/`atlas-gateway` (entry points de `pyproject.toml`) en el PATH.
>
> Si `atlas-ai` da «no se reconoce el término», use la ruta explícita `.\.venv\Scripts\atlas-ai <comando>`
> desde la raíz del repo.

> Sin argumentos abre el **menú interactivo** (todas las opciones de abajo, guiado).

> **MULTIPLATAFORMA:** AtlasAI funciona igual en **Windows, Linux y macOS**. Todo lo que
> depende del SO se resuelve automáticamente: rutas del perfil (`~/.atlasai` vía
> `Path.home()`), instalación de uv (PowerShell en Windows, `curl | sh` en Unix),
> SpatiaLite (descarga de Gaia-SINS en Windows, gestor de paquetes del sistema en
> Linux/macOS), detección de PostgreSQL (PATH o rutas típicas de cada SO), instalador
> de Obsidian (`.exe`/`.dmg`/`.AppImage`) y apertura de archivos en la Web UI
> (`os.startfile`/`open`/`xdg-open`). Los binarios de ArcGIS Pro (MCP de fábrica) solo
> existen en Windows por ser producto ESRI.

---

## 1. Entorno y detección

### `detect`
Detecta clientes LLM instalados (claude, opencode, cursor, antigravity) y si tienen configuración.

```bash
atlas-ai detect
```

- **Parámetros:** ninguno.

### `install`
Instala un **componente suelto** para completar lo que omitiste en `init` (sin repetir el asistente completo).

```bash
atlas-ai install                     # = install all (todo)
atlas-ai install deps                # dependencias del repo (uv sync / pip install -e .)
atlas-ai install graphify            # graphify (binario + skill en clientes LLM)
atlas-ai install obsidian            # configura Obsidian (URL del plugin + API key)
atlas-ai install spatialite          # instala mod_spatialite (SpatiaLite) en ~/.atlasai/binarios/
atlas-ai install postgis             # activa PostGIS en un PostgreSQL local (pide credenciales)
atlas-ai install qgis                # copia el plugin MCP al perfil de QGIS (falta activarlo en QGIS)
atlas-ai install arcgis              # detecta ArcGIS Pro y configura ARCPY_PYTHON_PATH en .env
atlas-ai install all --yes           # todo, sin preguntar
atlas-ai install all --no-obsidian   # todo excepto Obsidian
```

- **`deps | graphify | obsidian | spatialite | postgis | qgis | arcgis | all`**: componente a instalar (default `all`).
- **`--yes`**: auto-aceptar confirmaciones.
- **`--no-obsidian`**: solo con `all`, omite la configuración de Obsidian.

### `init`
Asistente de inicialización por primera vez (obligatorio), en 6 pasos:

1. **1/6 Perfil** — crea `~/.atlasai/` y sus carpetas (generated_scripts, logs, brain_learning, ...).
2. **2/6 Clientes LLM** — detecta e inyecta el MCP `atlas-gateway` en cada cliente LLM **instalado** (no crea carpetas de clientes inexistentes).
3. **3/6 Cerebros** — crea los dos cerebros (BASE + APRENDIZAJE) y fija el modo de aprendizaje (development|production).
4. **4/6 Graphify** — instala el skill de graphify en los clientes LLM del Paso 2 (dentro de `~/.atlasai/graphify/`) y genera el grafo del perfil (`~/.atlasai/graphify/graphify-out`).
5. **5/6 SpatiaLite** — instala `mod_spatialite`: en Windows lo descarga a `~/.atlasai/binarios/`; en Linux/macOS lo detecta en rutas del sistema o lo instala con el gestor de paquetes (`apt-get`/`dnf`/`pacman`/`brew`...).
6. **6/6 PostGIS** — detecta PostgreSQL local (PATH o rutas típicas de cada SO) y activa PostGIS (pide credenciales); si no hay, avisa.

Al final guarda la configuración en `~/.atlasai/atlas_config.json` y deja un **mensaje recomendando instalar Obsidian** (https://obsidian.md) para la mejor memoria de Atlas (configúralo luego con `atlas-ai install obsidian`). Si omites algo, complétalo con `atlas-ai install <componente>`.

```bash
atlas-ai init                  # asistente guiado
atlas-ai init --default        # mismo orden, SIN preguntar (valores por defecto)
```

- **`--default`**: modo no interactivo con valores por defecto; configura TODOS los clientes LLM detectados y, al final, muestra el resumen de configuración manual pendiente (credenciales PostGIS si faltan) y la recomendación de instalar Obsidian.

### `setup`
Gestiona el cliente(s) LLM con el JSON MCP del gateway: muestra el JSON exacto por cliente (default), lista, escribe con `--auto` o lo quita con `--remove`.

```bash
atlas-ai setup                                  # muestra el JSON exacto de todos los clientes (no escribe)
atlas-ai setup --client opencode                # solo este cliente
atlas-ai setup --manual claude                  # igual que default, pero explícito y con cliente concreto
atlas-ai setup list                             # lista los clientes LLM configurados con atlas-gateway
atlas-ai setup --auto                           # ESCRIBE el MCP en la config de todos los clientes detectados
atlas-ai setup --auto --client gemini           # escribe solo en gemini
atlas-ai setup --client claude --runner uv      # muestra el JSON usando runner uv (venv por defecto)
atlas-ai setup --remove claude                  # QUITA atlas-gateway de la config de claude (con backup)
atlas-ai setup --auto --target "C:\ruta\config.json"  # escribe en un archivo concreto
```

- **`list`**: subcomando que lista los clientes LLM configurados (antes `llm list`).
- **`--client`**: `claude | opencode | cursor | antigravity | gemini | qwen | codex | cline | copilot | aider | hermes` (default: todos).
- **`--manual [cliente]`**: solo mostrar el JSON exacto por cliente (default); acepta un cliente concreto.
- **`--auto`**: escribir el MCP en el archivo detectado (sin pedir confirmación).
- **`--remove [cliente]`**: QUITAR el MCP atlas-gateway de la config del cliente (con backup). Antes `llm rm`.
- **`--runner`**: `venv | uv` (default `venv`). Cómo se lanza el gateway: `venv` = python del venv, `uv` = `uv run main.py`. Solo aplica si no hay entry point `atlas-gateway` instalado.
- **`--target`**: ruta concreta del archivo de configuración del cliente (solo con `--auto`/`--remove`).

---

## 2. Gestión de MCPs (`mcp`)

### `mcp add`
Instala y registra un MCP desde GitHub o desde una ruta local.

```bash
atlas-ai mcp add https://github.com/usuario/repo
atlas-ai mcp add https://github.com/usuario/repo --name miproceso --yes
atlas-ai mcp add "C:\ruta\local\mcp"
```

- **`source`** (posicional): URL `https://github.com/...` o `/ruta/local`.
- **`--name`**: nombre del MCP (default: derivado del origen).
- **`--yes`**: auto-confirmar (instala dependencias, activa).
- **`--allow-risky`**: instala aunque la revisión de seguridad detecte código de riesgo.
- **Recarga automática**: tras `mcp add`, `mcp update`, `mcp remove` y `use mcp`, Atlas ejecuta `gateway reload` solo si hay un daemon vivo (no hay nada que hacer a mano). Un MCP copiado a mano en `~/.atlasai/mcps/` o un `atlas_config.json` editado se aplica con `atlas-ai gateway reload`.

### `mcp list`
Muestra los MCPs de fábrica y los del usuario.

```bash
atlas-ai mcp list
```

### `mcp remove`
Des-registra un MCP y opcionalmente borra su carpeta.

```bash
atlas-ai mcp remove qgis
```

- **`name`** (posicional): nombre del MCP.

### `mcp update`
Actualiza el repositorio clonado del MCP (`git pull`).

```bash
atlas-ai mcp update qgis
```

- **`name`** (posicional): nombre del MCP.

### `use`
Activa MCPs en el gateway (determina a qué backends se conecta el LLM).

```bash
atlas-ai use mcp all                          # activa todos
atlas-ai use mcp qgis obsidian                # activa solo qgis y obsidian
```

- **`resource`** (posicional): fijo `mcp`.
- **`names`** (posicional, varios): nombres de MCPs o `all`.


### `mcp connect` / `mcp disconnect` / `mcp connections`
Conecta el **MCP oficial de Supabase** a un cliente LLM sin editar archivos a mano: pegas el JSON de conexión que muestra la guía de Supabase para tu cliente y Atlas lo valida, lo agrega a la configuración de ese cliente (sin tocar el resto, con copia `.bak`) y lo guarda en `atlas_config.json` junto a tus demás conexiones.

```bash
atlas-ai mcp connect cursor --file conexion.json                       # el JSON copiado de la guía de Supabase
atlas-ai mcp connect claude --json '{"mcpServers":{"supabase":{"url":"https://mcp.supabase.com/mcp?project_ref=TU_REF"}}}'
atlas-ai mcp connect opencode --file - < conexion.json                  # leer de la entrada estándar
atlas-ai mcp connections                                               # conexiones guardadas (sin secretos)
atlas-ai mcp disconnect supabase                                       # quita de todos los clientes y de Atlas
atlas-ai mcp disconnect supabase --client cursor                       # solo de un cliente
```

- **`client`** (posicional): `claude | cursor | opencode | gemini | qwen | antigravity | cline | copilot` (JSON). `codex`, `hermes` y `aider` usan TOML/YAML: Atlas avisa y no escribe (copia la configuración a mano).
- **`--json` / `--file`**: el JSON pegado (completo, con `mcpServers`/`mcp`/`servers`, o solo la entrada del servidor). Solo se admiten servidores de **Supabase**: URL `https://*.supabase.com|co` o `npx @supabase/mcp-server-supabase` con argumentos de una lista blanca; cualquier otro comando, URL o variable de entorno se rechaza.
- **`--name`**: nombre del servidor (por defecto el del JSON, p. ej. `supabase`).
- **Secretos**: un token en `headers`/`env`/URL se guarda en tu perfil local (archivo privado) y **nunca** se muestra de nuevo: `connections`, la WebUI y las respuestas lo enmascaran (`***`).
- **Misma función en la WebUI**: pestaña **Datos → Supabase**, apartado «Pega aquí la conexión del MCP y elige tu cliente LLM» (lista desplegable de clientes, cuadro para pegar el JSON y tabla de conexiones guardadas con «Quitar»).
- Tras conectar, reinicia o reconecta tu cliente LLM para que cargue el MCP. No afecta al gateway de Atlas (no hace falta `gateway reload`).
---

## 3. Skills (`skill`)

### `skill add`
Registra/copia un skill en `~/.atlasai/skills/`.

```bash
atlas-ai skill add mi_skill
atlas-ai skill add "C:\ruta\con\SKILL.md" --yes
atlas-ai skill add https://github.com/usuario/repo --yes
```

- **`source`** (posicional): URL `https://github.com/...`, carpeta con `SKILL.md` o archivo `.md`.
- **Sin recarga**: el gateway relee las skills en cada llamada (`list_skills` / `read_skill`); tras `skill add` quedan disponibles al instante, no hace falta `gateway reload` ni reiniciar.
- **`--yes`**: auto-confirmar.
- **`--allow-risky`**: permite skills con hallazgos sospechosos (prompt-injection, scripts).

### `skill list`
Muestra las skills de fábrica y las personalizadas.

```bash
atlas-ai skill list
```

### `skill validate` / `skill sync-brain`
Valida las skills de fábrica (fuentes, fechas, cifras citadas) y sube las válidas al cerebro (capa BASE en modo development).

```bash
atlas-ai skill validate                 # valida builtin_skills
atlas-ai skill validate "C:\ruta\skills"
atlas-ai skill sync-brain
```

### `skill remove`
Elimina la skill del perfil de usuario.

```bash
atlas-ai skill remove mi_skill
```

- **`name`** (posicional): nombre de la skill.

### `skill update`
Sincroniza/actualiza la skill (re-clona o recopia desde su origen).

```bash
atlas-ai skill update mi_skill
```

- **`name`** (posicional): nombre de la skill.

---

## 4. Bases de datos espaciales

### `spatialite`
Gestiona archivos SpatiaLite/GeoPackage.

```bash
atlas-ai spatialite add "C:\datos\catastro.sqlite" --alias catastro
atlas-ai spatialite list
atlas-ai spatialite remove catastro
```

- **`add <path> --alias <nombre>`**: valida el archivo `.sqlite/.sqlite3/.db/.gpkg/.spatialite` y lo registra.
- **`list`**: lista las BDs espaciales registradas.
- **`remove <alias>`**: des-registra un archivo.

### `supabase`
Conecta el **MCP alojado de Supabase a través de Atlas**: solo configuración (token con alcance + ID de proyecto), **sin Node ni `npx`** y sin tocar la configuración de tu cliente LLM. El LLM ve las herramientas con prefijo `supabase_` dentro del gateway, limitadas a **un proyecto** y en **solo lectura** salvo que habilites la escritura.

```bash
atlas-ai supabase connect --project-ref abcdefghijklmnopqrst                 # pide el token con prompt oculto
atlas-ai supabase connect --project-ref abcdefghijklmnopqrst --token-env SUPABASE_PAT   # token desde una variable de entorno
atlas-ai supabase connect --project-ref abcdefghijklmnopqrst --allow-write   # habilita apply_migration, edge functions, ramas
atlas-ai supabase connect --project-ref abcdefghijklmnopqrst --features database,docs
atlas-ai supabase status                                                     # proyecto, modo y si hay token (nunca lo muestra)
atlas-ai supabase test                                                       # prueba el token y cuenta las herramientas
atlas-ai supabase disconnect                                                 # borra token y proyecto de Atlas
```

- **`--project-ref`** (obligatorio): el ID de 20 caracteres del proyecto (Project Settings → General → Reference ID), no su nombre.
- **Token**: crea en Supabase (Account → Access Tokens) un token **con alcance** (solo ese proyecto y lo que necesites). `--token-env` evita dejarlo en el historial del shell; sin ninguno, `connect` lo pide por prompt oculto. Se guarda solo en tu perfil local y no vuelve a mostrarse.
- **`--allow-write`**: por defecto todo es **solo lectura** (`read_only=true` en el servidor). Con este permiso se agregan `supabase_apply_migration`, `supabase_deploy_edge_function` y ramas; nunca las tools de cuenta, costos ni creación/pausa de proyectos.
- **`--features`**: grupos de tools (`docs, account, database, debugging, development, functions, branching, storage`). Por defecto `database, docs, debugging, development`.
- **Qué cambia respecto a instalarlo en el cliente**: pasa por los controles de Atlas (circuit breaker, métricas, topes de tamaño de respuesta, token fuera del alcance del LLM) y funciona igual en todos los clientes. Una tool nueva de Supabase queda bloqueada hasta revisarla (lista blanca).
- Tras `connect`/`disconnect` el gateway se recarga solo si hay daemon vivo (`gateway reload`).
- **Misma función en la WebUI**: pestaña **Datos → Supabase**, tarjeta «Conectar Supabase a través de Atlas» (token, ID de proyecto, permiso de escritura, «Probar conexión»).
- Usa **una sola vía**: si además instalas el MCP oficial en tu cliente (`mcp connect`), el LLM verá las herramientas duplicadas.

### `migrate`
Migra una base espacial **registrada** (SpatiaLite/GeoPackage o PostGIS) a una conexión **PostGIS registrada**, p. ej. un proyecto Supabase. Python carga por lotes (COPY binario): las filas no pasan por el LLM ni por el contexto. Sin `--ejecutar` solo muestra el plan y **no escribe nada**.

```bash
atlas-ai migrate campo supabase                                  # PLAN: tablas, filas, SRID, avisos (no escribe)
atlas-ai migrate campo supabase --ejecutar                       # migra todo a un esquema nuevo atlas_campo
atlas-ai migrate campo supabase --tablas parcelas,vias --ejecutar
atlas-ai migrate campo supabase --esquema levantamiento_2026 --ejecutar
atlas-ai migrate pg_local supabase --origen-esquema gis --ejecutar          # origen PostGIS: esquema de origen
atlas-ai migrate campo supabase --if-exists append --ejecutar   # agrega filas a tablas ya existentes
atlas-ai migrate campo supabase --if-exists replace --confirmar-reemplazo --ejecutar   # BORRA esas tablas destino
atlas-ai migrate campo supabase --limite-filas 100 --ejecutar   # solo prueba: 100 filas por tabla
atlas-ai migrate campo supabase --instalar-postgis --ejecutar   # instala PostGIS en el destino si falta (requisito)
```

- **`origen`** (posicional): nombre de una BD espacial (`atlas-ai spatialite list`) o de una conexión PostGIS (`atlas-ai postgis list`).
- **`destino`** (posicional): nombre de una conexión PostGIS (tu proyecto Supabase registrado).
- **`--tablas`**: lista separada por comas (por defecto todas). **`--esquema`**: esquema destino (por defecto `atlas_<origen>`; los del sistema como `auth`, `storage` o `extensions` están vetados). **`--origen-esquema`**: esquema de origen si es PostGIS (default `public`).
- **`--if-exists`**: `fail` (default), `append` o `replace`; `replace` exige `--confirmar-reemplazo`.
- **`--sin-rls`**: no activa Row Level Security en las tablas nuevas (por defecto sí). **`--limite-filas N`**: solo para pruebas.
- **PostGIS es un requisito**: el plan avisa si el destino no lo tiene y la ejecución **se detiene** (no lo instala en silencio). Instálalo antes con `atlas-ai postgis enable <destino>` o pásalo explícitamente con **`--instalar-postgis`**.
- Habilita la extensión `postgis` en el destino, crea un índice GIST por tabla y conserva el SRID de origen. Termina con código 1 si alguna tabla falló.
- La contraseña del destino se configura **solo** en la WebUI o con `postgis add`; no se pasa por este comando ni la ve el LLM.

**Mismo motor en los tres canales:**

| Canal | Cómo |
| --- | --- |
| CLI | `atlas-ai migrate <origen> <destino> [--ejecutar]` |
| WebUI | pestaña **Datos → Supabase**: «Ver plan» y «Migrar» (solo se habilita tras ver el plan) |
| LLM | tool `db_migrate` (primero `dry_run=true`, con tu confirmación `dry_run=false`) |

**Flujo con Supabase:**
1. (Opcional) Instala el MCP oficial de Supabase en tu cliente LLM: en la pestaña **Supabase** de la WebUI, botón «Abrir la guía de instalación», elige tu cliente, copia y pega. Sirve para docs, `get_advisors` y SQL; la carga masiva no pasa por él.
2. Registra el proyecto como conexión PostGIS: **Session pooler** de Supabase (host `aws-0-<región>.pooler.supabase.com`, usuario `postgres.<ref>`, base `postgres`).
   ```bash
   atlas-ai postgis add --alias supabase --host aws-0-us-east-1.pooler.supabase.com --user postgres.<ref> --dbname postgres --password "..."
   ```
3. `atlas-ai migrate <origen> supabase` (plan) y luego con `--ejecutar`.

**Qué cubre hoy:** SpatiaLite/GeoPackage → PostGIS/Supabase, PostGIS → PostGIS/Supabase y Supabase → PostGIS. **No cubre aún:** destino GeoPackage/SpatiaLite ni leer un File Geodatabase (`.gdb`) directamente; para una `.gdb` expórtala primero a GeoPackage con QGIS o ArcGIS.

### `postgis`
Gestiona conexiones PostGIS (host + credenciales).

```bash
atlas-ai postgis add --alias prod
atlas-ai postgis add --alias prod --host 10.0.0.5 --port 5432 --user postgres --password "clave" --dbname gis
atlas-ai postgis list
atlas-ai postgis remove prod
atlas-ai postgis enable supabase --check    # ¿tiene PostGIS el servidor? (no instala nada)
atlas-ai postgis enable supabase            # instala la extensión PostGIS en el servidor (escritura, a pedido)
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
- **`remove <alias>`**: elimina el registro de una conexión.

---

## 5. Workspaces y Proyectos (`workspace` / `project`)

Gestión unificada de carpetas de proyecto: crear, mapear, re-escanear, listar y des-registrar. Cada workspace guarda su catálogo DENTRO de la propia carpeta en `.atlas/catalog.json` + el mapa `.atlas/ATLAS.md` (rastreo portable). El registro maestro vive en `~/.atlasai/workspace/workspaces.json`.

Existen alias cortos globales para comodidad (`add-workspace`, `list-workspaces`, `rescan-workspace`, `rm-workspace`) y el comando estructurado `atlas-ai workspace <acción>`.

```bash
# Crear o mapear
atlas-ai workspace create mi_proyecto                                  # crea carpeta en ~/.atlasai/workspace/<nombre>
atlas-ai workspace create mi_proyecto --path "D:\"                     # crea carpeta D:\mi_proyecto
atlas-ai workspace add "C:\proyectos\gis"                              # mapea carpeta externa (alias = nombre carpeta)
atlas-ai workspace add "C:\proyectos\gis" --alias mi_area              # mapea con alias propio
atlas-ai workspace create mi_proyecto --utm 18S                        # fija la zona UTM de trabajo (18S, 17N o EPSG:32718)
atlas-ai workspace add "C:\proyectos\gis" --utm EPSG:32718             # idem al mapear una carpeta
atlas-ai add-workspace mi_area "C:\proyectos\gis" --utm 18S            # alias corto de 'workspace add'
atlas-ai add-workspace mi_area "C:\proyectos\nuevo" --create --utm 18S # --create: crea la carpeta (+ .atlas/) si no existe

# Re-escanear y listar
atlas-ai workspace rescan mi_proyecto                                  # re-escanea el indicado
atlas-ai rescan-workspace mi_proyecto                                  # alias corto de 'workspace rescan'
atlas-ai workspace list                                                # creados y mapeados con estado (* = activo)
atlas-ai list-workspaces                                               # alias corto de 'workspace list'

# Des-registrar o eliminar
atlas-ai workspace remove mi_proyecto                                  # des-registra del sistema (NO borra carpetas/archivos)
atlas-ai rm-workspace mi_proyecto                                      # alias corto de 'workspace remove'
atlas-ai workspace remove mi_proyecto --delete                         # des-registra Y elimina la carpeta física SOLO si Atlas la creó
atlas-ai project rm mi_proyecto                                        # alias exacto de 'workspace remove'
```

### Diferencias clave entre los comandos de eliminación:

| Comando | Acción en el Registro (`workspaces.json`) | Acción en Disco (Física) | Seguridad / Restricciones |
| :--- | :--- | :--- | :--- |
| **`atlas-ai workspace remove <alias>`** | Quita el registro del workspace. | **No borra nada.** Conserva la carpeta física y los archivos `.atlas/`. | 100% Seguro. Vuelve a importar con `workspace add`. |
| **`atlas-ai rm-workspace <alias>`** | Quita el registro del workspace. | **No borra nada.** (Es un alias directo de `workspace remove`). | 100% Seguro. |
| **`atlas-ai project rm <alias>`** | Quita el registro del proyecto. | **No borra nada.** (Es un alias directo de `workspace remove`). | 100% Seguro. |
| **`atlas-ai workspace remove <alias> --delete`** | Quita el registro del workspace. | **Borra la carpeta física**, pero **SOLO si fue creada por Atlas** (`origen: "creado"`). | Si la carpeta fue mapeada externamente (`origen: "mapeado"`), **RECHAZA borrarla** para evitar pérdida de datos del usuario. |

---

### `project`
Proyectos registrados (= workspaces con ficha `.atlas/ATLAS.md`) para retomar sin recargar.

```bash
atlas-ai project list
atlas-ai project resume mi_proyecto
atlas-ai project rm mi_proyecto
```

- **`list`**: lista los proyectos registrados.
- **`resume <name>`**: muestra la ficha y el mapa `.atlas/ATLAS.md` del proyecto.
- **`rm <name>`**: des-registra el proyecto (alias de `workspace remove`, sin borrar archivos físicos).

---

## 6. Cerebros de conocimiento (`brains`)

Gestiona los dos cerebros: BASE (conocimiento del desarrollador, versionado) y APRENDIZAJE (perfil del usuario, no versionado).

```bash
atlas-ai brains status
atlas-ai brains mode production                 # BASE solo lectura, guarda en APRENDIZAJE
atlas-ai brains list
atlas-ai brains stats                           # scripts creados vs reutilizados
atlas-ai brains import-obsidian "C:\notas"      # migra notas .md (Obsidian) al cerebro (--capa learning|base)
atlas-ai brains export brain_base.zip           # empaqueta el cerebro BASE
atlas-ai brains import brain_base.zip           # importa un cerebro BASE entrenado
```

- **`status`**: estado de ambos cerebros y del modo de guardado.
- **`mode <modo>`**: `development` (guarda en BASE) | `production` (BASE solo lectura, guarda en APRENDIZAJE).
- **`list`**: scripts guardados en el cerebro de escritura.
- **`stats`**: métrica de aprendizaje (scripts creados vs reutilizados).
- **`import-obsidian <ruta> [--capa learning|base]`**: migra una carpeta de notas `.md` al cerebro (default `learning`; `base` solo en modo development).
- **`export <destino.zip>`**: empaqueta el cerebro BASE (para subir a producción).
- **`import <origen.zip>`**: importa un cerebro BASE entrenado.

---

## 7. Graphify (`graphify`)

Gestiona el frontend de conocimiento graphify (instala el skill en clientes LLM y actualiza el grafo).

El grafo de conocimiento del perfil vive en `~/.atlasai/graphify/graphify-out/` (runtime, no versionado); el del repo (`graphify-out/`) es solo para desarrollo. Los skills por cliente LLM (`graphify install`) también se crean en `~/.atlasai/graphify/`, al mismo nivel que `graphify-out/`, mediante `graphify install --project` (NO en las carpetas globales de cada LLM). Un `.graphifyignore` en `~/.atlasai/` limita el rastreo a `generated_scripts/`, `mcps/` y `skills/`.

```bash
atlas-ai graphify install                     # instala el skill en todos los clientes
atlas-ai graphify install claude opencode     # solo estas plataformas
atlas-ai graphify rm opencode                 # desinstala de una plataforma
atlas-ai graphify list                        # plataformas con graphify instalado
atlas-ai graphify update                      # actualiza el grafo del perfil (~/.atlasai/graphify/graphify-out)
```

- **`install [platforms...]`**: instala el skill de graphify (default: todos) en `~/.atlasai/graphify/` (alcance del perfil).
- **`rm [platforms...]`**: desinstala el skill (alcance del perfil).
- **`list`**: lista plataformas con graphify instalado.
- **`update`**: actualiza el grafo de conocimiento en `~/.atlasai/graphify/graphify-out/` (indexa el perfil `~/.atlasai`).

### `update`
Actualiza el grafo de conocimiento de graphify para la ruta indicada (o el perfil `~/.atlasai` por defecto).

```bash
atlas-ai update                 # grafo del perfil (~/.atlasai/graphify/graphify-out) — default, también '.'
atlas-ai update C:\ruta         # grafo para una ruta/proyecto concreto
```

- **`path`** (opcional): ruta a indexar (default: `.`/sin path = perfil `~/.atlasai`).

---

## 8. Interfaz web (`ui`)

Abre el panel FastAPI de administración (dashboard + consola en vivo).

```bash
atlas-ai ui
atlas-ai ui --port 9000
```

- **`--port`**: puerto del servidor web (default `8787`).

---

## 9. Gateway (servidor MCP)

El gateway es el servidor MCP unificado que expone TODAS las herramientas de los backends (qgis, spatialite, postgis, arcgis, lidar, etc.) a los clientes LLM a través de un solo punto. Normalmente **no lo lanzas a mano**: el cliente LLM lo arranca con el comando `atlas-gateway` que `atlas-ai setup --auto` escribe en su config.

Todas las ventanas/clientes comparten **un único daemon** (TCP local) y un solo árbol de backends.

```bash
atlas-gateway                  # arranca el gateway (lo que ejecuta el cliente LLM; entry point de pyproject)
python main.py                 # equivalente sin instalar

atlas-ai gateway status        # daemon compartido (vivo, pid, clientes) + backends up/down + en ejecución + jobs + últimas llamadas
atlas-ai gateway start         # levanta el daemon compartido si no hay uno (desacoplado de la consola)
atlas-ai gateway reload        # recarga EN CALIENTE: MCPs nuevos/quitados/cambiados y .env, sin cortar ventanas
atlas-ai gateway restart       # stop + start: recarga código, config y backends
atlas-ai gateway stop          # apaga el daemon compartido y todos sus backends
atlas-ai gateway stop --all    # además cierra los procesos atlas-gateway que lanzaron los clientes LLM
```

- **`gateway status`**: sonda en vivo al daemon + lectura del registro de actividad. Si no hay daemon: «Sin daemon compartido vivo» (se arranca solo con la próxima ventana que conecte).
- **`gateway start`**: si ya hay un daemon activo no hace nada; si no, lo lanza en segundo plano y espera a que responda (hasta 45 s).
- **`gateway reload`**: pide al daemon la misma recarga en caliente que la tool `atlas_reload`: arranca los MCPs nuevos, detiene los quitados y reconecta los que cambiaron de config o `.env`; **no corta** las ventanas conectadas ni reinicia lo que no cambió. Imprime qué se inició/reinició/detuvo. Sin daemon vivo avisa y no falla. Si tu cliente LLM no ve las tools nuevas, reconecta su MCP o abre una conversación nueva (cachea la lista al conectar). No recarga **código Python** del gateway: para eso usa `restart`.
- **`gateway restart`**: apaga el daemon (misma lógica que `stop`), espera a que libere el puerto y lo vuelve a lanzar. Útil tras `git pull`, tras editar `atlas_config.json` o al actualizar un MCP. Las ventanas conectadas reconectan solas en su siguiente llamada.
- **`gateway stop`**: envía la orden de apagado al puerto de control; si no responde, cierra el PID del lock file. Afecta a **todas** las ventanas conectadas: sus relays relanzan el daemon en la siguiente llamada a una tool.
- **Por qué «el proceso sigue vivo» tras `stop`**: `stop` solo controla el **daemon compartido**. Los procesos `atlas-gateway.exe` que ves en el administrador de tareas los lanza **cada ventana de tu cliente LLM** (relays, o gateways autónomos con sus propios backends) y le pertenecen al cliente, no al daemon. Si no hay daemon (lock obsoleto o puerto libre), `stop` dice «No hay ningún daemon» y lista los `atlas-gateway` que quedan. Para cerrarlos usa `stop --all`, o cierra/reinicia el MCP en tu cliente; el cliente los relanza al abrir una ventana nueva.
- **`stop --all`**: cierra cada árbol `atlas-gateway` con sus backends (`taskkill /T` en Windows, `SIGTERM` en POSIX). El cliente LLM los verá desconectados hasta que reinicie su MCP. No toca `atlas-ai ui`.
- Para ver las herramientas disponibles desde un cliente LLM: `list_tools` / `list_generated_scripts`.

---

## 10. Diagnóstico y utilidades

```bash
atlas-ai doctor                                   # salud del sistema (servidores, deps, binarios, vault)
atlas-ai memory search "reproyeccion UTM" --limit 5 --sources scripts,learning
atlas-ai memory save "nota" --topic titulo --tags gis,crs
atlas-ai ingest informe.pdf norma.docx            # a Markdown con MarkItDown (sin LLM); --destino auto|docs|skill, --nombre
atlas-ai capabilities "calcular ndvi"             # qué tool cubre la tarea; sin texto = resumen; --gaps = lo que falta
atlas-ai report latest --formato pdf              # reporte de un job (id | latest | list); --plantilla default|cartographic
atlas-ai experts list                             # plantel de agentes expertos
atlas-ai experts show atlas-lidar
atlas-ai experts install --client claude --scope project   # --only id1,id2
atlas-ai workspace put mi_proyecto nube.laz capa.shp       # copia archivos al workspace (--force, --no-ingest)
atlas-ai workspace files mi_proyecto --categoria rasters
```

---

## Flujo de prueba recomendado

```bash
# 0. Si atlas-ai no está en el PATH, usa la ruta del venv:
.\.venv\Scripts\atlas-ai --help      # ver todos los comandos

# 1. Inicializar y ver qué hay
atlas-ai init --default          # todo con valores por defecto (o 'atlas-ai init' guiado)
atlas-ai detect
atlas-ai mcp list
atlas-ai skill list

# 2. Activar backends
atlas-ai use mcp all

# 3. Registrar datos espaciales
atlas-ai spatialite add atlas_spatial.sqlite --alias atlas
atlas-ai spatialite list
atlas-ai postgis add --alias prod --host localhost --user postgres --password "clave"
atlas-ai postgis list

# 4. Cargar un proyecto (workspace)
atlas-ai workspace create demo --path "C:\mis\datos"
atlas-ai workspace list
atlas-ai workspace rescan demo

# 5. Configurar el cliente LLM (ej. opencode)
atlas-ai setup --client opencode          # primero ver el JSON exacto de opencode
atlas-ai setup --auto --client opencode   # luego escribirlo

# 6. Panel web
atlas-ai ui

# 7. Estado del gateway
atlas-ai gateway status
```

## Google Earth Engine (`gee`)

Procesa en la nube de Google (composites sin nubes, índices, series de tiempo) y descarga solo el resultado.
Dependencia incluida en Atlas (`earthengine-api`); si falta: `uv pip install "earthengine-api>=1.0"`.

| Comando | Qué hace |
|---|---|
| `atlas-ai gee status` | Muestra si hay paquete, sesión de Google, proyecto y verificación, y el siguiente paso |
| `atlas-ai gee login [--force]` | Abre la página de Google para iniciar sesión (la primera vez); `--force` cambia de cuenta |
| `atlas-ai gee project <id>` | Guarda el ID del proyecto de Google Cloud (registrado en Earth Engine, uso no comercial) |
| `atlas-ai gee verify [--project <id>]` | Comprueba la conexión con una operación mínima en los servidores de Google |
| `atlas-ai gee logout` | Borra el token local (no toca tu cuenta de Google) |

En la WebUI: pestaña **Google Earth Engine** (conectar, proyecto, «Procesar en GEE»). Si pulsas procesar sin sesión,
se abre la página de Google. La región puede ser un rectángulo o los polígonos de tu archivo (.shp/.geojson/.gpkg/.kml/.zip, con filtro
por nombre); «Vista previa» muestra el resultado en un mapa **antes** de descargar, con estadísticas y el código (JavaScript del Code Editor
y Python), y cada análisis queda como receta en `~/.atlasai/gee/recipes`. Herramientas del LLM: `gee_status`, `gee_search`,
`gee_preview`, `gee_composite`, `gee_timeseries`, `gee_script`, `gee_list_recipes`, `gee_task_status`.
Configuración en `~/.atlasai/gee.json`; variable `ATLAS_GEE_PROJECT` la sobrescribe.

## ArcGIS Pro: puente en vivo

```
atlas-ai arcgis install-addin     # instala el add-in "Atlas AI Bridge" (elige la variante segun tu Pro; reinicia Pro)
atlas-ai arcgis status            # version de Pro, add-in instalado y si el puente esta activo
atlas-ai arcgis uninstall-addin
```

Con el puente activo, `load_layers_in_arcgis` carga las capas en el mapa activo de tu sesion, sin crear proyectos.
Sin puente, escribe un `.aprx` y lo abre en Pro.

## LiDAR: clasificación con machine learning (`lidar`)

Requiere el extra: `uv pip install "atlas-ai[lidar-ml]"` (scikit-learn + scipy + laspy).

```
atlas-ai lidar classify nube.laz                      # ML "auto": aprende de la propia nube, sin calibrar nada -> nube_ml.laz
atlas-ai lidar classify nube.laz --preview            # no toca el workspace: queda en la vista previa (abrir en WebUI > LiDAR)
atlas-ai lidar classify nube.laz --save-model zona    # guarda el modelo para reutilizarlo en otras hojas
atlas-ai lidar classify hoja2.laz --model zona        # aplica el modelo guardado (misma clasificación entre hojas)
atlas-ai lidar train oficial1.laz oficial2.laz --name zona   # supervisado: aprende de nubes YA clasificadas
atlas-ai lidar models                                 # modelos guardados (~/.atlasai/lidar/models)
atlas-ai lidar classify nube.laz --method ground|noise|vegetation   # métodos clásicos (SMRF/PMF, ruido, altura)
atlas-ai lidar classify nube.laz -o salida.laz         # --output: salida (default <nube>_ml.las junto al original)
atlas-ai lidar classify nube.laz --min-building-height 3   # altura mínima de un edificio en m (default 2.5)
atlas-ai lidar classify nube.laz --no-smooth           # sin suavizado por vecinos
atlas-ai lidar classify nube.laz --only-unclassified   # solo toca los puntos sin clasificar (clases 0/1)
atlas-ai lidar classify nube.laz --device cpu          # auto (default): GPU si funciona, si no CPU/RAM; también gpu | cpu
atlas-ai lidar train oficial1.laz --name zona --replace   # reemplaza el modelo existente desde cero (default: acumula)
atlas-ai lidar train oficial1.laz --name zona --device cpu
atlas-ai lidar info nube.laz
```

En la WebUI (pestaña LiDAR) los botones de clasificar muestran el resultado en el visor ANTES de guardarlo;
la barra "Vista previa · sin guardar" ofrece Guardar en el workspace (nunca sobrescribe), Descargar o Descartar.

Nubes grandes (memoria acotada): botón **Zonas** del visor. Pasa a planta, arrastra para dibujar rectángulos
(nombres automáticos «Zona 1», «Zona 2»…, editables) y **Procesar zonas** los clasifica con ML uno tras otro en
un solo trabajo, leyendo del archivo solo cada rectángulo (RAM = una zona, con 15 m de margen para los bordes;
los solapes no se duplican). **Detener** (en el panel o en la consola) para tras la etapa en curso y conserva
las zonas ya terminadas. La vista previa también se lee por bloques, sin cargar la nube entera.
