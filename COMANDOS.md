# AtlasAI - Guía rápida de comandos

CLI determinista del agente (sin LLM, no consume tokens). Ejecutar desde la raíz del repositorio:

```bash
# Instalado en el venv
.venv\Scripts\atlas-ai <comando> [parámetros]

# O sin instalar (idéntico)
python atlas-ai.py <comando> [parámetros]
```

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
Instala `uv`, dependencias del proyecto y configura Obsidian (pide URL/token).

```bash
atlas-ai install --yes            # acepta todo sin preguntar
atlas-ai install --no-obsidian    # omite la configuración de Obsidian
```

- **`--yes`**: auto-aceptar confirmaciones.
- **`--no-obsidian`**: no pedir URL/token del plugin Obsidian.

### `setup`
Configura el cliente(s) LLM con el JSON MCP del gateway (escribe en el archivo de config del cliente o muestra el JSON para copiar/pegar).

```bash
atlas-ai setup                               # escribe en todos los clientes detectados (pide confirmación)
atlas-ai setup --auto                        # escribe sin preguntar
atlas-ai setup --manual                      # solo muestra el JSON (nada se escribe)
atlas-ai setup --client opencode             # solo este cliente
atlas-ai setup --client claude --runner uv   # runner uv en vez de venv
atlas-ai setup --target "C:\ruta\config.json"  # archivo concreto
```

- **`--client`**: `claude | opencode | cursor | antigravity` (default: todos los detectados).
- **`--runner`**: `venv | uv` (default `venv`).
- **`--target`**: ruta concreta del archivo de configuración del cliente.
- **`--auto`**: escribir en el archivo detectado sin confirmar.
- **`--manual`**: solo mostrar el JSON (o generar `atlas_config.json`).

---

## 2. Gestión de MCPs

### `add-mcp`
Instala y registra un MCP desde GitHub o desde una ruta local.

```bash
atlas-ai add-mcp https://github.com/usuario/repo
atlas-ai add-mcp https://github.com/usuario/repo --name miproceso --yes
atlas-ai add-mcp "C:\ruta\local\mcp"
```

- **`source`** (posicional): URL `https://github.com/...` o `/ruta/local`.
- **`--name`**: nombre del MCP (default: derivado del origen).
- **`--yes`**: auto-confirmar (instala dependencias, activa).

### `rm-mcp`
Des-registra un MCP y opcionalmente borra su carpeta.

```bash
atlas-ai rm-mcp qgis --yes
atlas-ai rm-mcp qgis --delete --yes
```

- **`name`** (posicional): nombre del MCP.
- **`--delete`**: borrar también la carpeta en `mcp_servers/`.
- **`--yes`**: auto-confirmar.

### `update-mcp`
Actualiza un MCP instalado (`git pull`).

```bash
atlas-ai update-mcp qgis
```

- **`name`** (posicional): nombre del MCP.

### `list-mcps`
Lista los MCPs instalados y registrados.

```bash
atlas-ai list-mcps
```

- **Parámetros:** ninguno.

### `use`
Activa MCPs en el gateway (determina a qué backends se conecta el LLM).

```bash
atlas-ai use mcp all                          # activa todos
atlas-ai use mcp qgis obsidian                # activa solo qgis y obsidian
```

- **`resource`** (posicional): fijo `mcp`.
- **`names`** (posicional, varios): nombres de MCPs o `all`.

---

## 3. Proveedores, skills y agentes

### `add-provider`
Registra un proveedor LLM y su API key (modo seguro si no se pasa la key).

```bash
atlas-ai add-provider deepseek
atlas-ai add-provider groq --api-key "sk-..."
atlas-ai add-provider openai --api-key "sk-..." --base-url "https://api.openai.com/v1"
```

- **`name`** (posicional): nombre del proveedor.
- **`--api-key`**: clave (si se omite, se pide por consola segura).
- **`--base-url`**: URL base opcional.

### `add-skill`
Registra/copia un skill en el catálogo.

```bash
atlas-ai add-skill mi_skill --yes
atlas-ai add-skill "C:\ruta\con\SKILL.md" --yes
```

- **`name_or_path`** (posicional): nombre (de `skills/`) o ruta con `SKILL.md`.
- **`--yes`**: auto-confirmar.

### `add-agent`
Registra un agente (opcional con modelo local Ollama o proveedor LLM).

```bash
atlas-ai add-agent mi_agente
atlas-ai add-agent mi_agente --model llama3.2 --yes
atlas-ai add-agent mi_agente --ruta "C:\carpeta\agente" --model gpt-4o
```

- **`name`** (posicional): nombre del agente.
- **`--ruta`**: carpeta origen del agente.
- **`--model`**: modelo (local Ollama o proveedor LLM).
- **`--yes`**: auto-confirmar.

### `list`
Lista skills, agents, providers o mcps.

```bash
atlas-ai list skills
atlas-ai list agents
atlas-ai list providers
atlas-ai list mcps
atlas-ai list providers --reveal     # muestra las API keys (¡cuidado!)
```

- **`what`** (posicional): `skills | agents | providers | mcps`.
- **`--reveal`**: mostrar claves de proveedores (no recomendado).

### `rm`
Elimina skill, agent o provider.

```bash
atlas-ai rm skill mi_skill --yes
atlas-ai rm agent mi_agente --yes
atlas-ai rm provider deepseek --yes
```

- **`what`** (posicional): `skill | agent | provider`.
- **`name`** (posicional): nombre del recurso.
- **`--yes`**: auto-confirmar.

---

## 4. Bases de datos espaciales

### `add-spatial-db`
Registra una BD espacial (SpatiaLite/GeoPackage) para que el LLM la use.

```bash
atlas-ai add-spatial-db catastro "C:\datos\catastro.sqlite"
atlas-ai add-spatial-db atlas atlas_spatial.sqlite
```

- **`name`** (posicional): nombre corto (el que verá el LLM).
- **`path`** (posicional): ruta al archivo `.sqlite/.db/.gpkg` (absoluta o relativa al repo).

### `list-spatial-dbs`
Lista las BDs espaciales registradas.

```bash
atlas-ai list-spatial-dbs
```

- **Parámetros:** ninguno.

### `rm-spatial-db`
Des-registra una BD espacial.

```bash
atlas-ai rm-spatial-db catastro
```

- **`name`** (posicional): nombre de la BD.

---

## 5. Workspaces

### `add-workspace`
Carga una carpeta de proyecto: escanea y cataloga BDs, vectores y rasters.

```bash
atlas-ai add-workspace mi_proyecto "C:\proyectos\gis"
```

- **`name`** (posicional): nombre del workspace (lo verá el LLM).
- **`path`** (posicional): ruta de la carpeta de trabajo.

### `list-workspaces`
Lista los workspaces cargados con su catálogo resumido.

```bash
atlas-ai list-workspaces
```

- **Parámetros:** ninguno.

### `rescan-workspace`
Re-escanea una carpeta de proyecto (actualiza el catálogo).

```bash
atlas-ai rescan-workspace mi_proyecto
```

- **`name`** (posicional): nombre del workspace.

### `rm-workspace`
Des-registra un workspace.

```bash
atlas-ai rm-workspace mi_proyecto
```

- **`name`** (posicional): nombre del workspace.

---

## 6. Interfaz web

### `ui`
Abre la página local de administración.

```bash
atlas-ai ui
atlas-ai ui --port 9000
```

- **`--port`**: puerto del servidor web (default `8787`).

---

## 7. Gateway (servidor MCP)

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
# 1. Ver qué hay instalado
atlas-ai detect
atlas-ai list-mcps
atlas-ai list skills

# 2. Activar backends
atlas-ai use mcp all

# 3. Registrar datos espaciales
atlas-ai add-spatial-db atlas atlas_spatial.sqlite
atlas-ai list-spatial-dbs

# 4. Cargar un proyecto
atlas-ai add-workspace demo "C:\mis\datos"
atlas-ai list-workspaces

# 5. Configurar el cliente LLM (ej. opencode)
atlas-ai setup --client opencode --manual   # primero ver el JSON
atlas-ai setup --client opencode --auto     # luego escribirlo

# 6. Panel web
atlas-ai ui
```
