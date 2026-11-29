# Plan: editor visual de workflows (recetas de AtlasGeo)

Objetivo: armar una receta `.atlas.json` arrastrando cajas y uniéndolas, sin escribir JSON, como el ModelBuilder de
QGIS o ArcGIS. El editor es otra vista del MISMO archivo: lo que se dibuja se guarda como receta y una receta escrita
a mano o por el LLM se abre como diagrama.

## Decisiones

- **Librería:** Drawflow 0.0.60 (MIT, sin dependencias), vendorizada en `static/js/vendor/drawflow/`. La WebUI no usa
  framework, así que se descartan React Flow, Rete y similares.
- **Catálogo:** solo las herramientas de procesamiento de `HERRAMIENTAS.md`. Sus esquemas vienen del gateway en vivo
  (comando `catalog` del daemon) y lo que devuelve cada una, de `tools/tool_outputs.py`. Con el gateway apagado se
  usa la última copia guardada (`~/.atlasgeo/workflows/catalog_cache.json`).
- **Dibujo:** cada paso es una caja. Una línea de A a B significa que B va después de A. Al conectar, el editor ofrece
  los campos que devuelve A para los parámetros de B y escribe `${steps.A.<campo>}`.
- **Posiciones:** llave opcional nueva `layout` en la receta (en inglés): `{"nodes": {id: {"x", "y"}}, "links": [[a, b]]}`.
  El ejecutor la ignora.
- **Orden de los pasos al guardar:** dependencias (referencias + líneas dibujadas) y, a igualdad, de izquierda a
  derecha y de arriba abajo.
- **Guardar:** en la subcarpeta `atlas` de la carpeta de workflows (una receta existente, en su mismo archivo). Se
  puede guardar un borrador con problemas: la lista de workflows lo marca.

## Fases

1. **Ver y editar** — hecho
   - La pestaña *Workflows* es una aplicación de dibujo al estilo draw.io: menús (Archivo, Editar, Ver, Receta) y
     barra de iconos arriba, herramientas por servidor a la izquierda (fichas que se arrastran o se agregan con
     clic), lienzo al centro, panel de propiedades a la derecha (pestañas Receta y Paso) y barra de estado. Mis
     workflows, registrar y la carpeta se abren en ventanas emergentes desde Archivo. Una receta sin posiciones se
     acomoda por niveles (de izquierda a derecha) y se encuadra en la vista.
   - Panel *Paso* al seleccionar una caja (o clic derecho → Configurar; el menú también duplica y elimina): id,
     descripción, esperar jobs, tope de tiempo y un formulario de parámetros desde el esquema (valor, entrada de la
     receta o resultado de un paso anterior; JSON para los objetos, con insertor de referencias).
   - Entradas, salidas y problemas en el panel *Receta*; cada problema lleva a su caja.
   - Validación en vivo (cajas con problemas en rojo) y guardado. Si la vista se vuelve a pintar (al terminar un job),
     el lienzo se recupera.
2. **Parámetros dinámicos** — hecho: los de cada algoritmo de QGIS (`get_algorithm_details`), tarea de ENVI
   (`get_envi_task_details`) y herramienta de GeoLibre (`rustgis_describe_tool`) como formulario dentro del objeto de
   parámetros (`parameter` / `params`), consultados al programa conectado con el comando `describe` del daemon (solo
   lectura) y normalizados a un mismo formato (`gateway/workflow_catalog.py`). Sin el programa abierto queda el JSON.
3. **Ejecutar desde el diagrama** — hecho: ▶ Ejecutar (workspace y entradas en una ventana) lanza la receta en el
   gateway con el comando `run_recipe` del daemon (sesión con ese workspace); cada caja se colorea con el avance del job
   (`progress.json`); Cancelar; Retomar desde el paso que falló o desde una caja (clic derecho); al abrir una receta se
   recupera su última corrida.

4. **Parámetros guiados, datos por caja, CRS y control de flujo** — hecho:
   - **A. Parámetros y algoritmo:** la pestaña *Paso* pasa a *Parámetros* y pide, en orden, el algoritmo, los datos de
     entrada, el CRS, los obligatorios, los opcionales (plegados) y Avanzado. El algoritmo de `run_processing`,
     `run_envi_task`, `rustgis_run_tool` y `run_arcpy_tool` se elige en un buscador con lista desplegable que solo
     muestra los de ese programa (comando `algorithms` del daemon; sin el programa, la copia
     `~/.atlasgeo/workflows/algorithms_cache.json`).
   - **B. Datos por caja y reutilizar al conectar:** cada parámetro de datos se elige como Archivo (explorador),
     Base de datos (SpatiaLite/GeoPackage o PostGIS registrada + tabla + filtro: el subconjunto se extrae a
     `outputs/inputs/` del workspace en su UTM; entrada de tipo `layer`), Resultado de una caja conectada antes o
     Valor. Se guardan como `inputs` (se pueden cambiar al ejecutar); los que ninguna caja usa se quitan al guardar.
     Al unir A -> B, la primera entrada de datos de B toma el resultado principal de A.
   - **C. CRS por caja** (`steps[].crs`): por defecto el del workspace (también sin `crs`, respetando un CRS que la
     receta ya le puso a la herramienta); o del archivo de entrada, del resultado anterior o manual. Si la herramienta tiene su propio parametro de CRS se le pasa; si no, las entradas en otro CRS se
     reproyectan a `outputs/_crs/` antes de llamarla (`tools/recipe_data.py`).
   - **D. Control de flujo:** decisiones Switch (una condición en texto: `==`, `>=`, `and`, `or`, `xor`, `not`...),
     AND / OR / XOR (varias condiciones, una por línea: todas / alguna / exactamente una) y NOT, más Repetir, Notificar
     y Detener. Toda decisión tiene salidas «Sí» y «No»; sin «No» unido, si no se cumple la receta se detiene (estado
     `stopped`) y avisa. Elif/else salen de la paleta (el «No» de un Switch los reemplaza) pero se siguen ejecutando.
     Los avisos (Notificar, detenida, error) salen como toast en la WebUI y como notificación de Windows
     (`/api/wfe/events`), aunque el editor no esté abierto.
   - **E. Ramas independientes:** si un paso falla, solo se saltan los que dependen de él (líneas o `${steps.<id>}`) y
     el resto sigue; el job queda con error y lista cada fallo. Al retomar se reutiliza lo que ya salió bien, también
     en las otras ramas.
   - **F. Sin JSON en el editor:** listas con «＋ Agregar» (campos de cada elemento en `workflow_catalog.LIST_ITEMS`
     o en el esquema), parametros libres como filas nombre/valor, cada valor como resultado de una caja anterior,
     archivo o texto; el JSON solo en Avanzado. Los comandos de RustGIS traen su formulario (firma de
     `rustgis_search_commands`). Caja «Cargar desde base de datos» (`db_extract_layer`, `tools/layer_extract.py`):
     base local o remota, tabla y filtro campo = valor de listas, filtro espacial opcional; salida en `outputs/` del
     workspace de la ejecucion. CLI: `spatialite extract` / `postgis extract`.
