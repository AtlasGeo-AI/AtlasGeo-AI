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
atlas-ai install uv                  # instala uv (si falta)
atlas-ai install deps                # dependencias del repo (uv sync / pip install -e .)
atlas-ai install graphify            # graphify (binario + skill en clientes LLM)
atlas-ai install obsidian            # configura Obsidian (URL del plugin + API key)
atlas-ai install all --yes           # todo, sin preguntar
atlas-ai install all --no-obsidian   # todo excepto Obsidian
```

- **`uv | deps | graphify | obsidian | all`**: componente a instalar (default `all`).
- **`--yes`**: auto-aceptar confirmaciones.
- **`--no-obsidian`**: solo con `all`, omite la configuración de Obsidian.

### `init`
Asistente de inicialización por primera vez (obligatorio): perfil `~/.atlasai/`, graphify, clientes LLM, cerebros de conocimiento y Obsidian. Si omites algo, complétalo luego con `atlas-ai install <componente>`.

```bash
atlas-ai init                  # asistente guiado
atlas-ai init --yes            # valores por defecto (no interactivo)
atlas-ai init --no-obsidian    # sin preguntar por el vault de Obsidian
```

- **`--yes`**: modo no interactivo con valores por defecto.
- **`--no-obsidian`**: no pedir el vault de Obsidian.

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
- **`--yes`**: auto-confirmar.

### `skill list`
Muestra las skills de fábrica y las personalizadas.

```bash
atlas-ai skill list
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

### `postgis`
Gestiona conexiones PostGIS (host + credenciales).

```bash
atlas-ai postgis add --alias prod
atlas-ai postgis add --alias prod --host 10.0.0.5 --port 5432 --user postgres --password "clave" --dbname gis
atlas-ai postgis list
atlas-ai postgis remove prod
```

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
atlas-ai add-workspace mi_area "C:\proyectos\gis"                      # alias corto de 'workspace add'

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
atlas-ai brains export brain_base.zip           # empaqueta el cerebro BASE
atlas-ai brains import brain_base.zip           # importa un cerebro BASE entrenado
```

- **`status`**: estado de ambos cerebros y del modo de guardado.
- **`mode <modo>`**: `development` (guarda en BASE) | `production` (BASE solo lectura, guarda en APRENDIZAJE).
- **`list`**: scripts guardados en el cerebro de escritura.
- **`export <destino.zip>`**: empaqueta el cerebro BASE (para subir a producción).
- **`import <origen.zip>`**: importa un cerebro BASE entrenado.

---

## 7. Graphify (`graphify`)

Gestiona el frontend de conocimiento graphify (instala el skill en clientes LLM y actualiza el grafo).

```bash
atlas-ai graphify install                     # instala el skill en todos los clientes
atlas-ai graphify install claude opencode     # solo estas plataformas
atlas-ai graphify rm opencode                 # desinstala de una plataforma
atlas-ai graphify list                        # plataformas con graphify instalado
atlas-ai graphify update                      # actualiza el grafo (graphify update .)
```

- **`install [platforms...]`**: instala el skill de graphify (default: todos).
- **`rm [platforms...]`**: desinstala el skill.
- **`list`**: lista plataformas con graphify instalado.
- **`update`**: actualiza el grafo de conocimiento en `graphify-out/`.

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

El gateway es el servidor MCP unificado que expone TODAS las herramientas de los backends (qgis, spatialite, obsidian, postgis) a los clientes LLM a través de un solo punto.

```bash
python main.py
```

- **Parámetros:** ninguno (usa `.env` y el registro por defecto).
- Arranca los backends registrados, conecta sus clientes y supervisa/reinicia si un proceso muere.

Para ver las herramientas disponibles del gateway, pásale un cliente LLM (ej. opencode) y llama a `list_tools` / `list_generated_scripts`.

---

## Flujo de prueba recomendado

```bash
# 0. Si atlas-ai no está en el PATH, usa la ruta del venv:
.\.venv\Scripts\atlas-ai --help      # ver todos los comandos

# 1. Inicializar y ver qué hay
atlas-ai init --yes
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
```