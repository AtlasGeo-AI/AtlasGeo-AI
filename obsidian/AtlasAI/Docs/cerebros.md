# Cerebros de AtlasAI: guía de uso para el LLM

AtlasAI tiene **DOS cerebros** de conocimiento. El agente debe conocerlos,
respetar sus límites y saber gestionarlos en cada tarea.

## 1. Cerebro BASE (conocimiento del desarrollador)

- **Ruta:** `obsidian/AtlasAI/` (bóveda de Obsidian, en el repositorio).
- **Contenido:** reglas, plantillas, skills de fábrica, conocimiento técnico y
  scripts validados en desarrollo.
- **Naturaleza:** versionado. En **modo development** es el cerebro de ESCRITURA
  (se entrena con cada script validado). En **modo production** es SOLO LECTURA
  (sirve de base, no se escribe).
- **Estructura (usa los nombres de la bóveda):**
  - `Scripts/` — scripts validados en desarrollo y su índice (`_indice_scripts.json`).
  - `Memoria/` — lecciones aprendidas y errores frecuentes del desarrollador.
  - `Docs/` — documentos de referencia y normas (p.ej. este `cerebros.md`).
- **Uso:** leerlo como fuente de verdad y mejores prácticas.

## 2. Cerebro de APRENDIZAJE (conocimiento del usuario)

- **Ruta:** `~/.atlasai/brain_learning/` (perfil del usuario, NO versionado).
- **Subcarpetas:**
  - `scripts/` — scripts validados en el sandbox y promovidos por el LLM.
  - `memoria/` — lecciones aprendidas, errores frecuentes y reglas del usuario.
  - `docs/` — documentos ingeridos (MarkItDown) y síntesis.
- **Naturaleza:** dinámico, crece con cada tarea del usuario.
- **Uso:** cerebro de ESCRITURA en **modo production**; en development se
  mantiene vacío (todo va al BASE).

## 3. Modo de guardado (development | production)

AtlasAI tiene un **modo** que decide dónde se guarda lo aprendido:

- **development (default, tras `init`):** los scripts que el LLM valida en el
  sandbox (executor/generator) se guardan en el **cerebro BASE**
  (`obsidian/AtlasAI/Scripts/`). Así se entrena el conocimiento versionado que
  después se sube a producción.
- **production:** el cerebro BASE es SOLO LECTURA (no guarda nada). Todo lo que
  el agente aprende se guarda en el **cerebro de APRENDIZAJE**
  (`~/.atlasai/brain_learning/scripts/`).

El gateway registra automáticamente cada script persistido en el índice del
cerebro de escritura (`_indice_scripts.json`).

## 4. Reglas obligatorias

1. El cerebro BASE solo se escribe en **modo development** (lo valida/versiona
   el desarrollador). En **production** NUNCA se escribe en el BASE.
2. En **production**, todo lo aprendido (scripts, memoria, docs) va al cerebro
   de APRENDIZAJE.
3. Antes de escribir una lección nueva, busca si ya existe en `Memoria/`
   (no duplicar). Cuando se aprenda una lección, actualizar el índice.
4. La memoria de errores del usuario vive en `~/.atlasai/brain_learning/memoria/`.
5. El cerebro BASE vive EN la bóveda Obsidian (`obsidian/AtlasAI/`), así que su
   contenido se revisa directamente en Obsidian con grafos y enlaces.

## 5. Gestión desde el CLI

- `atlas-ai init` — configura ambos cerebros en modo development (paso 3 del asistente).
- `atlas-ai brains status` — estado de ambos cerebros, modo y cerebro de escritura.
- `atlas-ai brains mode development` — guarda lo aprendido en el cerebro BASE.
- `atlas-ai brains mode production` — BASE solo lectura; todo va al APRENDIZAJE.
- `atlas-ai brains list` — lista los scripts del cerebro de escritura.
- `atlas-ai brains export <destino.zip>` — empaqueta el **cerebro BASE entrenado**
  para subirlo a producción (desarrollo → despliegue). Excluye `Logs/` (linaje runtime).
- `atlas-ai brains import <origen.zip>` — fusiona el cerebro BASE entrenado en
  este entorno (en producción queda como base de solo lectura).
- Los cerebros y el modo se persisten en `~/.atlasai/atlas_config.json`
  (sección `brains`).
- Alternativa por entorno: `ATLAS_AI_MODE=dev|prod` fuerza el modo sin tocar la config.