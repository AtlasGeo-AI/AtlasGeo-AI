<p align="center"><img src="docs/assets/workflow.png" alt="AtlasGeo AI en acción" width="800px"></p>

# Workflows de AtlasGeo

> **Lo que ya te salió bien, repetido siempre igual y sin gastar tokens.** Un workflow es una receta de
> procesamiento: AtlasGeo la ejecuta paso a paso con los parámetros guardados, sin que el LLM vuelva a razonar cada paso.

Esta guía explica todo lo de los workflows: cómo se crean, cómo corren, cómo se pasan datos de una caja a otra, cada
caja de control, el formato del archivo `.atlas.json` y los comandos. Los parámetros de cada herramienta (lo que va
dentro de `arguments`) y lo que devuelve cada una están en [HERRAMIENTAS.md](HERRAMIENTAS.md).

## Contenido

1. [Dos clases de workflow](#1-dos-clases-de-workflow)
2. [Primeros pasos](#2-primeros-pasos)
3. [El editor visual](#3-el-editor-visual)
4. [Cómo corre una receta](#4-cómo-corre-una-receta)
5. [Pasar datos entre cajas: las referencias](#5-pasar-datos-entre-cajas-las-referencias)
6. [Cajas de control de flujo](#6-cajas-de-control-de-flujo)
7. [Cajas que ejecutan código](#7-cajas-que-ejecutan-código)
8. [El archivo `.atlas.json`](#8-el-archivo-atlasjson)
9. [Ejemplos completos](#9-ejemplos-completos)
10. [Errores frecuentes](#10-errores-frecuentes)
11. [Comandos y tools del LLM](#11-comandos-y-tools-del-llm)

---

## 1. Dos clases de workflow

| Clase | Qué es | Dónde se crea |
|---|---|---|
| **Del programa** | El *Batch Process* de Metashape (`.xml`), un modelo de QGIS (`.model3`), una caja de ArcGIS Pro (`.atbx`/`.tbx`) o un modelo de ENVI Modeler (`.model`) | En ese programa, como siempre |
| **Receta de AtlasGeo** (`.atlas.json`) | Encadena herramientas de **uno o varios programas**: Earth Engine → RustGIS, Metashape → QGIS, una base PostGIS... | La arma el LLM, la dibujas en el editor o la escribes tú |

El resto de esta guía trata de las **recetas de AtlasGeo**. Un workflow del programa se usa dentro de una receta con
`"tool": "workflow_run"` y `"arguments": {"name": "<alias>"}`.

## 2. Primeros pasos

### Elige tu carpeta de workflows

Una vez, en **Workflows → Archivo → Carpeta de workflows** (o `atlasgeo workflow carpeta`). Puede ser una que ya
tengas o una nueva, incluso en OneDrive, Drive o un repositorio git. AtlasGeo crea una subcarpeta por programa:

```text
D:\Mis workflows\
├── atlas\       recetas de AtlasGeo (.atlas.json): aquí guarda el LLM las suyas
├── qgis\        modelos de QGIS (.model3)
├── arcgis\      cajas de ArcGIS Pro (.atbx / .tbx)
├── metashape\   Batch Process de Metashape (.xml)
└── envi\        modelos de ENVI Modeler (.model)
```

Lo que guardes ahí se registra solo. Si un archivo está en la subcarpeta equivocada se registra igual (se reconoce por
su contenido) y se avisa. Un workflow fuera de la carpeta se registra con **Archivo → Registrar workflow** o
`atlasgeo workflow add`.

### Crea la receta

- **Pidiéndosela al LLM:** tras un procesamiento que salió bien, *«guarda esto como receta»*. La arma con las
  herramientas y parámetros exactos que funcionaron; lo que cambia entre corridas (área, fechas, umbrales) queda como
  entrada.
- **Dibujándola** en la pestaña **Workflows** ([sección 3](#3-el-editor-visual)).
- **Con el LLM y el editor abierto:** pídele que cree o cambie la receta que tienes en pantalla. Cualquier LLM
  conectado a AtlasGeo la arma **en vivo**: ves aparecer y unirse cada caja, parte de lo que tienes en pantalla
  (incluso con cambios sin guardar) y solo guarda cuando tú lo apruebas. Si el editor está cerrado, te pide que lo
  abras antes de empezar.
- **Escribiéndola a mano** ([sección 8](#8-el-archivo-atlasjson)): `atlasgeo workflow template <archivo>` crea un
  ejemplo para editar. **Archivo → Mis workflows → Abrir** la abre con tu editor; al guardar, AtlasGeo la vuelve a leer
  sola y avisa si quedó con algún problema.

### Ejecútala

Con **▶ Ejecutar** (eliges el workspace y los valores de las entradas) o pidiéndosela al LLM: *«ejecuta la receta
NDVI agosto con el área aoi/rio.geojson»*. Antes de lanzarla se valida: que estén las entradas, que las referencias
entre pasos sean correctas y que cada herramienta exista y su programa esté conectado.

**Qué necesita:** un **workspace** elegido (ahí quedan el avance, en `.atlasgeo/workflow_jobs/`, y los productos) y
**los programas de cada paso conectados** al gateway.

## 3. El editor visual

La pestaña **Workflows** funciona como una aplicación de dibujo:

- **Menús** Archivo, Editar, Ver y Receta, con una barra de iconos.
- **Paleta** (izquierda): arriba las cajas de **control de flujo**; debajo las herramientas agrupadas por servidor,
  cada servidor con su color. Arrastras al lienzo o haces clic.
- **Lienzo** (centro): cada caja lleva una franja con el color de su servidor (QGIS verde, ArcGIS Pro azul, RustGIS
  naranja, Earth Engine verde azulado, ENVI morado, Metashape rojo...).
- **Propiedades** (derecha): **Receta** (nombre, descripción, entradas que se piden al ejecutar, salidas, problemas) y
  **Parámetros** (la caja seleccionada).

### Unir cajas

Arrastra desde el punto de salida de una caja y suelta en **cualquier parte** de la caja siguiente. Las líneas rodean
las demás cajas y salen por el lado más directo (si la siguiente está abajo, salen por abajo). Al unir, la primera
entrada de datos de la segunda caja toma sola el resultado principal de la primera.

### Parámetros de una caja, en orden

1. **Algoritmo** (`run_processing`, `run_envi_task`, `rustgis_run_tool`, `run_arcpy_tool`): un buscador que solo
   muestra los algoritmos de ese programa. Al elegirlo aparecen sus parámetros.
2. **Código** (cajas que ejecutan código): escribirlo, cargar un archivo con el explorador o elegir un script guardado
   ([sección 7](#7-cajas-que-ejecutan-código)).
3. **Datos de entrada:** cada capa, ráster o archivo se elige como **Archivo** (con explorador), **Base de datos** (una
   base registrada, la tabla y un filtro: solo ese subconjunto se copia al workspace, en su UTM), **Resultado** de una
   caja conectada antes, o **Valor**.
4. **CRS:** por defecto el del workspace (UTM); también del archivo de entrada, del resultado anterior o manual (EPSG o
   zona, p. ej. `18S`). Si la herramienta tiene su propio parámetro de CRS se le pasa; si no, las entradas en otro CRS
   se reproyectan solas a `outputs/_crs/` antes de ejecutarla.
5. **Obligatorios**, luego **Opcionales** (plegados) y **Avanzado**.

**Área como rectángulo (`bbox`):** en las cajas que piden un rectángulo (`search_stac`, `download_assets`,
`clip_raster`...) cargas tu **polígono** como cualquier dato de entrada: un archivo (shp, kml, kmz, gpkg, geojson), una
base (una `.gdb` o un `.gpkg` registrados) o el resultado de otra caja. Al ejecutar, la receta calcula su rectángulo en
longitud/latitud; también puedes escribir los 4 números. En `search_stac` la **colección** tiene buscador (sentinel,
landsat, hls, modis, dem...) y, al elegirla, la caja fija sola el catálogo donde está (earth-search o Planetary
Computer).

**Nada se escribe en JSON:** las listas (las capas de `load_layers`, `export_layers_to_gpkg`) se arman con
**＋ Agregar**, y los parámetros libres (los de un comando de RustGIS o de arcpy) con filas **nombre / valor**. Los
campos con opciones fijas son listas, y los de Earth Engine (colección, imagen, banda) tienen buscador. Lo que maneja la
receta sola (workspace, confirmaciones) no se muestra.

### Lo que cada caja hace sola

- **Listas en vez de escribir:** colecciones y bandas de los catálogos STAC y de Earth Engine, bases y tablas
  registradas, conexiones PostGIS, clases ASPRS, modelos LiDAR entrenados, scripts validados, workflows, rampas de color,
  formatos y tipos de geometría.
- **Salidas propuestas:** al crear la caja, su salida ya apunta al workspace (`outputs/<caja>.tif`, `.laz`, `.pdf`...;
  en ArcGIS, `outputs/arcgis.gpkg/<caja>`) y el CRS al del workspace. Puedes cambiarlas.
- **Enlace al unir:** cada caja sabe qué tomar de la anterior. Por ejemplo, `download_assets` toma las bandas de
  `search_stac`; las cajas de capa de QGIS, la capa que cargó o creó la anterior; las de Metashape, su proyecto `.psx`;
  las del layout de ArcGIS, el nombre del layout; `gee_download_export`, la tarea exportada a Drive.
- **Resultados con nombre propio:** el menú ofrece cada salida por su nombre: las bandas de una descarga
  (`assets.qa_pixel.output_path`), las salidas del algoritmo elegido en `run_processing` o `run_envi_task`
  (`output.OUTPUT_RASTER`) y los archivos de `EXPORT`.
- **Colores** con selector, en vez de `[r, g, b]`.
- **Lo que no aporta**, como el catálogo STAC (`stac_url`), que lo fija la colección, o el `bbox` repetido de Earth
  Engine, no se muestra; las opciones poco usadas van a **Avanzado**.

### Elegir el resultado de otra caja

El botón 🔗 de cada campo, el selector `↤` de cada fila y la pestaña **Resultado** muestran, en este orden:

1. **For (esta vuelta)**: solo dentro del cuerpo de un For (archivo de esta vuelta, número de vuelta, total).
2. **Caja anterior: `<id>`**: lo que devuelve la caja unida justo antes. Las cajas de control que solo dejan pasar el
   flujo (Switch, AND, Notify...) se atraviesan, así que después de un Switch ves los datos de la caja que hay antes de él.
3. **Cajas más atrás**: el resto, plegado.

En las cajas de código que exportan varios archivos, el menú ofrece uno por archivo (`export.files.ndvi.output_path`...),
leído del propio script.

### Durante la corrida

Cada caja tiene una luz: gris esperando, **ámbar parpadeando** ejecutándose, **verde** terminada, **roja** error o
Stop. La línea que entra en la caja que trabaja se anima, y por donde ya pasó el flujo queda verde. El panel
**Receta → Última corrida** muestra el paso actual, el error, los avisos o los productos (y **⏹ Cancelar**).

## 4. Cómo corre una receta

- **En segundo plano, dentro del gateway**, sin el LLM: cero tokens por paso.
- **Por dependencias:** cada caja arranca apenas terminan las cajas unidas a su entrada o las que usa con
  `${steps...}`.
- **Ramas en paralelo:** cuando el flujo se divide, las ramas de **programas distintos** corren a la vez (una de QGIS
  y otra de RustGIS); las cajas de **un mismo programa** van en fila, una a la vez, porque cada programa tiene una sola
  ventana.
- **El cuerpo de un For** corre vuelta por vuelta, en el orden de la receta.
- **Una caja suelta** (sin ninguna línea) espera a la anterior de la lista. Una receta sin ninguna línea (escrita a
  mano o por el LLM) corre en el orden de la lista.
- **Espera los procesos largos:** si un paso lanza un job de Metashape o una exportación de Earth
  Engine a Drive, Cloud Storage o asset, espera a que termine (`wait`, por defecto activado). La caja muestra
  «esperando N exportaciones (RUNNING)»; si Google la marca FAILED, el paso falla con su mensaje.
- **Mismas protecciones que el LLM:** nada fuera del workspace, y reemplazar una salida que ya existe solo si tú lo
  confirmas.
- **Deja registro:** cada corrida queda en tu cerebro, enlazada al workflow.

### Si algo falla

- **Las ramas son independientes:** solo se saltan las cajas que dependen del paso que falló (por una línea o porque
  usan su resultado); las demás terminan.
- **Un paso que no hace nada falla:** si una herramienta que procesa una lista (p. ej. `load_layers`) no logra ningún
  elemento, el paso queda en error; si logra una parte, queda hecho con el aviso.
- **Retomar:** **Retomar desde el paso N**, clic derecho → **Retomar desde aquí**, o `from_step`. Se reutiliza lo que
  ya salió bien, también lo de otras ramas.
- **Stop o Cancelar** cortan toda la receta; una rama que estaba a medias queda **cancelada**.
- Lo que hace el LLM ante un error (corregir solo o pedirte confirmación) lo decide la configuración del workspace
  (`atlasgeo workspace config`).

## 5. Pasar datos entre cajas: las referencias

Un valor `${...}` se reemplaza al ejecutar. Hay cuatro:

| Referencia | Qué es | Cuándo usarla |
|---|---|---|
| `${inputs.<nombre>}` | Un valor que se pide al ejecutar | Para que la misma receta sirva con otra zona, fechas o umbrales |
| `${steps.<id>.<campo>}` | Un dato que **produjo una caja anterior** | Para **usar lo que ya se hizo**: el tif exportado, la capa cargada, la base creada |
| `${workspace.path}` · `${workspace.name}` · `${workspace.epsg}` | Carpeta, nombre y EPSG UTM del workspace con el que ejecutas | Para **armar una ruta nueva** donde guardar algo que todavía no existe |
| `${loop.item}` · `${loop.index}` · `${loop.count}` | El elemento de esta vuelta, su número (desde 0) y el total | Solo dentro del cuerpo de un For |

**La regla rápida:** si el archivo **ya lo creó otra caja**, usa `steps`; si **vas a crear uno nuevo**, arma su ruta
con `workspace.path`.

```text
Guardar el proyecto de QGIS como archivo nuevo   →  ${workspace.path}/proyecto.qgz
Guardar polígonos en el workspace                →  ${workspace.path}/outputs/franja.gpkg
Usar el GeoTIFF que exportó la caja run_code     →  ${steps.run_code.export.output_path}
Usar la capa que cargó la caja carga en RustGIS  →  ${steps.carga.layersAdded.0}
Usar la base que creó la caja db_create          →  ${steps.db_create.path}
Un nombre distinto por cada vuelta de un For     →  ${workspace.path}/outputs/poligonos_${loop.index}.gpkg
```

Detalles que importan:

- **`<id>` es el id de la caja, no el nombre de la herramienta.** En `${steps.run_code.export.count}`, `run_code` es la
  caja; su herramienta es `gee_run_code`. Al crear una caja su id parte del nombre de la herramienta, y puedes cambiarlo.
- **`<campo>` es lo que devuelve esa herramienta:** está en [HERRAMIENTAS.md](HERRAMIENTAS.md), en el «Devuelve» de
  cada una. Se entra en los datos con puntos: `output.OUTPUT`, `layersAdded.0` (el primer elemento de una lista),
  `export.files.ndvi.output_path`.
- **Si la respuesta es una lista**, queda en `items` (`items.0.id`). Si el paso esperó un job, su estado final está en
  `${steps.<id>.job...}`.
- **Una referencia sola conserva su tipo:** `"${steps.search.count}"` llega como número, no como texto, y una lista
  llega como lista. Dentro de un texto más largo se convierte a texto.
- **Si el campo no existe, el paso falla** y dice qué campos tenía la respuesta.
- **Los resultados de un For** (`items`, `count`, `iterations`...) son el resumen del bucle: solo existen cuando
  termina. Dentro del cuerpo usa `${loop.item}`.

## 6. Cajas de control de flujo

Van arriba en la paleta. En el archivo son pasos con `"tool": "atlas_control"` y `"control": "<tipo>"`.

| Caja | `control` | Qué hace |
|---|---|---|
| **Switch** | `if` | Una condición: sigue por **Sí** o por **No** |
| **AND** · **OR** · **XOR** | `and` · `or` · `xor` | Varias condiciones, una por línea: se cumple con **todas**, con **al menos una** o con **exactamente una** |
| **NOT** | `not` | Se cumple cuando su condición **no** se cumple |
| **For** | `for` | Repite su cuerpo N veces o una vez por archivo |
| **Notify** | `notify` | Te avisa en AtlasGeo y en Windows con un mensaje |
| **Timer** | `timer` | Espera un tiempo, hasta una hora del día o hasta que aparezca un archivo |
| **Stop** | `stop` | Termina la receta como **Detenida** (no es un error) y te avisa con el motivo |
| **Script** | `script` | Tu propio Python (escrito o de un `.py`) en el sandbox de AtlasGeo, tras la revisión de seguridad |
| **Workspace** | `workspace` | Copia un archivo a otro workspace para entregarlo a otro programa |

`elif` y `else` se siguen aceptando en recetas anteriores; hoy se reemplazan uniendo otra decisión a la salida **No**.

### Decisiones: Switch, AND, OR, XOR, NOT

- Tienen dos salidas: **Sí** (`output_1`, se cumple) y **No** (`output_2`, no se cumple). Si no se cumple y **No**
  está libre, la receta **se detiene y te avisa**.
- **Encadenar** («si no, prueba otra»): une otra caja de decisión a la salida **No**.
- **Condición sugerida:** el selector arma la condición según lo que devuelve la caja anterior, sin escribirla:

  | Tipo de dato | Condición que escribe |
  |---|---|
  | Cantidad (`count`, `export.count`, `iterations`...) | `${...} >= 1` (hay al menos 1) |
  | Lista (`loaded`, `layersAdded`, `scenes`...) | `${...}` (no está vacía) |
  | Ruta (`path`, `output_path`, `OUTPUT`) | `${...} != ""` (generó el archivo) |
  | Verdadero/falso (`ok`, `valid`, `result`...) | `${...}` (es verdadero) |

**Cómo se escribe una condición:**

- Compara con `==  !=  >  >=  <  <=`.
- En un **Switch** también vale unir con `and`, `or`, `xor`, `not` y paréntesis. Con condiciones cortas basta un
  Switch; con tres o más, una caja AND/OR se lee mejor (una por línea).
- Los textos van entre comillas (`'Lima'`); una lista vacía es `[]`. Un dato solo se cumple si es verdadero (un número
  distinto de 0, una lista o un texto no vacíos).

```text
${steps.search.count} >= 1
${steps.run_code.export.count} >= 1 and ${inputs.max_cloud} < 30
not (${steps.validar.ok})
(${steps.a.count} > 0 or ${steps.b.count} > 0) and ${steps.carga.loaded}
```

### For

- **Modo:** un número de veces (`count`) o una vez por cada archivo de una lista (`items`, p. ej. los archivos que
  exportó una caja anterior). Máximo 100 vueltas.
- **Salidas:** la **primera** (`output_1`) es el **cuerpo**, lo que se repite; la **segunda** (`output_2`) es
  **«al terminar»**, lo que sigue cuando acaban todas las vueltas. La segunda salida **no** es una rama de error: se
  ejecuta siempre que el bucle termina.
- **Dentro del cuerpo:** `${loop.item}` (el archivo de esta vuelta), `${loop.index}` (desde 0) y `${loop.count}`.
- **Después del bucle:** su resumen, `${steps.<for>.items}`, `count`, `results.<caja>.items` (lo que devolvió cada
  caja del cuerpo en cada vuelta), y si el cuerpo valida algo, `valid_items`, `invalid_items`, `valid_count`,
  `invalid_count`, `all_valid`, `any_valid`.
- Un fallo dentro de una vuelta salta las cajas que dependen de él **en esa vuelta**; la siguiente vuelta empieza limpia.

### Notify y Stop

El mensaje admite referencias: `Terminó ${workspace.name}: ${steps.search.count} escenas`. Notify sigue con la
receta; Stop la termina.

### Timer

Detiene esa rama hasta que se cumpla su espera y luego sigue por su única salida. Las demás ramas siguen corriendo.
Tiene tres modos, en la llave `timer`:

| Modo | Llaves | Sigue cuando |
|---|---|---|
| Esperar un tiempo | `{"mode": "duration", "seconds": 300}` | Pasan esos segundos (el editor los pide en segundos, minutos u horas) |
| Hasta una hora | `{"mode": "until", "time": "22:30"}` | El reloj del equipo marca esa hora; si ya pasó hoy, espera a mañana |
| Hasta un archivo | `{"mode": "file", "path": "${steps.x.output_path}", "timeout_min": 60}` | El archivo existe y su tamaño deja de cambiar; si no aparece antes del tope, la caja falla |

La espera máxima es de 24 h. Se puede cancelar la receta mientras espera. Su resultado `waited_s` dice cuántos
segundos esperó (y `path` en el modo archivo).

### Script

Tu propio **Python**, escrito en la caja o cargado de un `.py` (se lee al ejecutar). No pide servidor y no necesita
estar validado: antes de correr pasa la **misma revisión de seguridad** que `run_generated_script` (sin comandos del
sistema, procesos, red no declarada ni `eval`/`exec`) y luego corre en el sandbox de AtlasGeo con tope de tiempo.
Sirve para probar un script antes de validarlo. Recibe:

- `ARGS`: sus datos, como filas nombre/valor (cada valor puede ser el resultado de otra caja).
- `WORKSPACE` y `OUTPUTS`: carpeta del workspace y carpeta de salidas.

Si la **última línea que imprime** es un JSON, sus campos son el resultado de la caja:

```python
out = OUTPUTS + '/resultado.gpkg'
# ... tu proceso con ARGS['capa'] ...
print(json.dumps({'path': out}))        # la caja siguiente usa ${steps.<id>.path}
```

### Workspace

Copia un archivo (o varios) que ya está dentro de un workspace registrado a otro workspace, para entregarlo a una
herramienta que trabaja allí. Llaves: `workspace` (destino), `artifact` (el archivo, normalmente un `${steps...}`) y
`filename` (opcional). Su resultado `path` es la copia.

### run_generated_script

Ejecuta un script **ya validado** que guardaste (la carpeta de scripts de tu Biblioteca o el cerebro) por su `script_id`: no lo valida
otra vez, lo revisa y lo corre en el sandbox. En la caja lo eliges con el buscador o con el botón de carpeta: si
eliges un `.py`, la caja toma el script validado de ese archivo. Si el archivo aún no está validado, pruébalo en una
caja **Script**.

## 7. Cajas que ejecutan código

`gee_run_code` (Earth Engine), `run_qgis_code` (QGIS), `run_arcpy_code` (ArcGIS Pro), `run_metashape_code` (Metashape) y `run_idl_code` (ENVI). El
código sale de **una sola fuente**:

| Fuente | Llave | Cuándo |
|---|---|---|
| Escrito en la caja | `code` | Un proceso corto o propio de esta receta |
| Archivo de tu PC | `code_file` | Un script que mantienes aparte o te pasó un colega; se lee al ejecutar, así siempre se usa su versión actual |
| Script guardado (solo Earth Engine) | `script_id` | Un script de tu Code Editor (`<repo>/<carpeta>/<nombre>`) con sus `params` |

### Plantilla: entradas y salida del script

Para que un mismo script sirva en cualquier zona, no escribas en él la ruta del área: usa `AOI`, que trae el polígono
que configuras en la caja (`region`). Los valores que cambian van en `params` y el script los lee de `PARAMS`.

```python
if AOI is None:
    raise ValueError("Elige el AOI en la caja del workflow")
zona = AOI                    # o una ruta fija, si prefieres: zona = r"C:\datos\mi_poligono.gpkg"
# ... tu proceso usando zona y PARAMS ...
result = {"salida": ruta_de_salida}      # las cajas siguientes leen ${steps.<id>.result.salida}
```

### En Earth Engine: entrada `AOI`, salida `EXPORT`

En `gee_run_code`, `AOI` ya llega como **geometría de Earth Engine**: úsala directo en `filterBounds`, `clip` o
`reduceRegion`. No pongas la ruta de un archivo de tu PC: Earth Engine corre en Google y no puede leerla.

Para exportar, deja el resultado en `EXPORT` y llena la sección **Exportar resultado** de la caja (destino, formato,
escala, CRS, nombre). No hace falta escribir la exportación en el código y se calcula una sola vez. El código de Earth
Engine es siempre JavaScript.

```js
var nubes = require('users/<usuario>/AtlasGeo-AI:preproceso/nubes');   // tool de AtlasGeo-AI: mascara de nubes
var aoi = AOI;
var ndvi = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(aoi).filterDate(PARAMS.date_start, PARAMS.date_end)
  .map(nubes.sentinel2.preparar)                                  // sin nubes, en reflectancia, bandas por nombre
  .median().clip(aoi).normalizedDifference(['nir', 'red']).rename('NDVI');
var EXPORT = ndvi;                    // sale ndvi.tif → ${steps.<id>.export.output_path}
```

**Varios resultados, ráster y vector juntos:** un diccionario; cada clave es el nombre de su archivo.

```js
var EXPORT = {ndvi: ndvi, ndwi: ndwi, agua: poligonos_agua};
// → ${steps.<id>.export.files.ndvi.output_path}, ...files.agua.output_path y ${steps.<id>.export.count} = 3
```

El formato de la sección se aplica a lo que le
sirve y el resto sale en su formato por defecto:

| Formato elegido | Ráster | Vector |
|---|---|---|
| `tif` | tif | geojson |
| `gpkg` | tif | gpkg |
| vacío | tif | geojson |

- Conviene elegir el formato del **vector**: el ráster ya sale en `tif`.
- La escala solo afecta a los rásters. `gpkg` solo sirve con destino `local`; para Drive usa `shp`, `geojson` o `kml`.
- **Límite de `local`:** la descarga directa de Earth Engine admite **48 MB por archivo**. El tamaño es píxeles ×
  bandas × bytes por banda: un distrito de ~1000 km² a 10 m (~10 millones de píxeles) cabe con un índice (1 banda
  decimal, ~43 MB) o con un RGB de 8 bits de `visualize` (3 bandas de 1 byte, ~32 MB), pero no con un RGB en
  reflectancia (3 bandas decimales, ~130 MB). Las imágenes enteras conservan su tipo al bajar (8 bits, 16 bits).
- **Áreas grandes:** `export_destination = drive`. La receta espera a que Google termine y la caja siguiente,
  `gee_download_export` con `task_id = ${steps.<id>.export.files.<clave>.task_id}`, lo baja al workspace
  (`${steps.<descarga>.files.0.output_path}`).
- Si escribes un nombre en la sección, se antepone a cada archivo (`agosto_ndvi.tif`).
- Si una entrada falla, las demás igual se guardan y el paso indica cuál falló.

`gee_export` es otra cosa: baja un dato del catálogo o un asset **tal cual, sin código** (p. ej. el DEM
`USGS/SRTMGL1_003` recortado a tu área).

## 8. El archivo `.atlas.json`

Una receta tiene **dos capas de llaves**:

1. **Las llaves fijas de AtlasGeo**: siempre las mismas y en inglés. Cualquier otra se rechaza.
2. **Los parámetros de cada herramienta**: van **dentro de `arguments`** y los define esa herramienta
   ([HERRAMIENTAS.md](HERRAMIENTAS.md)).

### Raíz

| Llave | Obligatoria | Valor |
|---|---|---|
| `atlasgeo_workflow` | sí | `1` (versión del formato) |
| `name` · `description` | | Nombre y qué hace |
| `inputs` | | `{nombre: definición}`: lo que cambia entre corridas |
| `steps` | sí | Los pasos (máx. 50) |
| `outputs` | | `{nombre: referencia}`: los productos finales, que aparecen en el estado del job al terminar |
| `layout` | | El diagrama del editor: `nodes` (posición de cada caja) y `links` (las líneas) |

### `inputs.<nombre>`

| Llave | Obligatoria | Valor |
|---|---|---|
| `type` | sí | `string`, `path`, `layer`, `number`, `integer`, `boolean`, `object` o `array` |
| `default` | | Valor por defecto; con él la entrada es opcional |
| `required` · `description` | | `false` la hace opcional sin valor por defecto; ayuda para quien la ejecuta |

`layer` es una ruta o un subconjunto de una base que se extrae al workspace al empezar:
`{"source": "spatial_db" | "postgis", "db" | "conn": "<nombre registrado>", "table": "...", "where": "..."}`.

### `steps[]`

| Llave | Para | Valor |
|---|---|---|
| `id` | todos (obligatoria) | Minúsculas, números y `_`, empezando por letra (p. ej. `ndvi`); sin repetir |
| `tool` | todos (obligatoria) | Nombre de la herramienta, o `atlas_control` para una caja de control |
| `server` | herramientas | Servidor (`gee`, `qgis`, `rustgis`...); comprueba que la herramienta sea de ese programa |
| `arguments` | herramientas, Script | Parámetros de la herramienta (o `ARGS` del Script) |
| `crs` | herramientas | `{"mode": "workspace" \| "input" \| "previous" \| "manual", "epsg": 4326}`. Sin `crs`, el del workspace |
| `wait` · `timeout_min` | herramientas | Esperar jobs largos (`true` por defecto) y tope del paso en minutos |
| `when` | herramientas | Condición para ejecutar el paso (como en un Switch); si no se cumple, se salta |
| `repeat` | herramientas | Llamar a la herramienta N veces seguidas |
| `description` | todos | Ayuda |
| `control` | control | `if`, `and`, `or`, `xor`, `not`, `for`, `notify`, `stop`, `script`, `workspace`, `timer` |
| `expression` | decisiones | Texto (`if`, `not`) o lista de condiciones (`and`, `or`, `xor`) |
| `count` · `items` | For | Número de vueltas, o lista de rutas a recorrer |
| `message` | Notify, Stop | El mensaje (admite referencias) |
| `code` · `file` | Script | El código Python o la ruta de su `.py` (uno de los dos) |
| `workspace` · `artifact` · `filename` | Workspace | Destino, archivo a copiar y nombre opcional |
| `timer` | Timer | `{"mode": "duration" \| "until" \| "file", ...}`: ver [Timer](#timer) |

### `layout`

```json
"layout": {
  "nodes": {"search": {"x": 120, "y": 80}, "if": {"x": 380, "y": 80}},
  "links": [["search", "if", "output_1"], ["if", "run_code", "output_1"], ["if", "aviso", "output_2"]]
}
```

Cada línea es `[origen, destino, salida]`: en decisiones `output_1` = Sí y `output_2` = No; en un For `output_1` =
cuerpo y `output_2` = al terminar. Las líneas deciden las ramas, el cuerpo de los For y el orden de ejecución.

### Qué no se permite en una receta

Borrar, cambiar de workspace, lanzar otra receta, validar scripts (`validate_script`) ni dejar confirmaciones puestas
(`confirm_destructive`...). Si un paso reemplazaría una salida que ya existe, se te pregunta antes. Las herramientas
prohibidas están marcadas en [HERRAMIENTAS.md](HERRAMIENTAS.md).

> La validación revisa las llaves fijas, las referencias, las entradas y que cada herramienta exista, pero **no**
> compara las llaves de `arguments` con los parámetros de la herramienta: cópialas tal cual de
> [HERRAMIENTAS.md](HERRAMIENTAS.md). Un nombre mal escrito puede ignorarse y usar el valor por defecto.

## 9. Ejemplos completos

### NDVI de agosto vectorizado (Earth Engine → RustGIS)

Earth Engine calcula el NDVI de Sentinel-2 de agosto recortado a tu área; RustGIS lo carga, lo clasifica en 5 zonas,
lo vectoriza y guarda los polígonos en el workspace.

```json
{
  "atlasgeo_workflow": 1,
  "name": "NDVI agosto vectorizado",
  "description": "NDVI de Sentinel-2 de agosto recortado al área, clasificado y vectorizado en RustGIS",
  "inputs": {
    "aoi":             {"type": "path",    "description": "Área de interés (polígono)"},
    "date_start":      {"type": "string",  "default": "2026-08-01"},
    "date_end":        {"type": "string",  "default": "2026-09-01", "description": "Excluido: agosto completo"},
    "max_cloud_cover": {"type": "number",  "default": 22},
    "zones":           {"type": "integer", "default": 5},
    "vector_name":     {"type": "string",  "default": "ndvi_agosto_clases"}
  },
  "steps": [
    {"id": "ndvi", "tool": "gee_run_code", "server": "gee", "timeout_min": 30,
     "arguments": {"script_id": "MiRepo/Analisis/ndvi_compuesto", "region": "${inputs.aoi}",
                   "params": {"date_start": "${inputs.date_start}", "date_end": "${inputs.date_end}",
                              "cloud_max": "${inputs.max_cloud_cover}"},
                   "export_name": "ndvi_agosto", "export_destination": "local", "export_scale": 10,
                   "export_crs": "EPSG:4326"}},
    {"id": "load", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "layer.addData",
                   "params": {"path": "${steps.ndvi.export.output_path}", "name": "ndvi_agosto"}}},
    {"id": "classes", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:slice_raster",
                   "params": {"input": "${steps.load.layersAdded.0}", "number_zones": "${inputs.zones}",
                              "slice_type": "natural_breaks"}}},
    {"id": "vectorize", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:raster_to_vector_polygons",
                   "params": {"input": "${steps.classes.layersAdded.0}"}}},
    {"id": "export", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "share.exportLayer",
                   "params": {"layer": "${steps.vectorize.layersAdded.0}",
                              "path": "${workspace.path}/outputs/${inputs.vector_name}.gpkg"}}}
  ],
  "outputs": {
    "ndvi_raster": "${steps.ndvi.export.output_path}",
    "ndvi_vector": "${workspace.path}/outputs/${inputs.vector_name}.gpkg"
  }
}
```

- **`ndvi`**: tu script del Code Editor `MiRepo/Analisis/ndvi_compuesto` (compuesto sin nubes del periodo, con el NDVI en
  `EXPORT`) con estos `params`, que el script lee de `PARAMS`;
  su sección Exportar (`export_*`) baja el GeoTIFF a `outputs/gee/`. Se exporta en longitud/latitud porque la
  vectorización de RustGIS lo necesita ([sección 10](#10-errores-frecuentes)).
- **`load`**: en RustGIS las herramientas reciben **capas por nombre**, así que primero se carga el archivo; la capa
  nueva viene en `layersAdded`.
- **`classes`** y **`vectorize`**: cada paso usa la capa que creó el anterior. Se clasifica antes porque vectorizar un
  NDVI continuo daría un polígono por píxel.
- **`export`**: guarda los polígonos; la ruta es nueva, así que se arma con `${workspace.path}`. Sin la ventana de
  RustGIS abierta, la capa solo vive en memoria.

Para ejecutarla: *«ejecuta NDVI agosto vectorizado con el área aoi/rio.geojson»*, o *«…con 30 % de nubes y 7 zonas»*.

### Decisión, bucle y dos ramas en paralelo

Busca escenas; si hay, calcula NDVI y NDWI en Earth Engine. Desde ahí dos ramas corren a la vez: QGIS carga los
rásters y RustGIS vectoriza cada uno en un For. Al terminar, avisa.

```json
{
  "atlasgeo_workflow": 1,
  "name": "Indices y vectores",
  "inputs": {"aoi": {"type": "path"}},
  "steps": [
    {"id": "search", "tool": "gee_search", "server": "gee",
     "arguments": {"region": "${inputs.aoi}", "collection": "COPERNICUS/S2_SR_HARMONIZED",
                   "date_start": "2026-08-01", "date_end": "2026-09-01", "max_cloud_cover": 30}},
    {"id": "hay_escenas", "tool": "atlas_control", "control": "if", "expression": "${steps.search.count} >= 1"},
    {"id": "sin_escenas", "tool": "atlas_control", "control": "notify", "message": "No hay escenas en agosto"},
    {"id": "indices", "tool": "gee_run_code", "server": "gee",
     "arguments": {"region": "${inputs.aoi}", "code_file": "D:/scripts/indices.js",
                   "export_destination": "local", "export_scale": 10, "export_crs": "EPSG:4326"}},
    {"id": "ver_qgis", "tool": "load_layers", "server": "qgis",
     "arguments": {"items": [{"path": "${steps.indices.export.files.ndvi.output_path}", "name": "ndvi"},
                             {"path": "${steps.indices.export.files.ndwi.output_path}", "name": "ndwi"}]}},
    {"id": "cada_indice", "tool": "atlas_control", "control": "for",
     "items": ["${steps.indices.export.files.ndvi.output_path}", "${steps.indices.export.files.ndwi.output_path}"]},
    {"id": "carga", "tool": "rustgis_run_command", "server": "rustgis",
     "arguments": {"command": "layer.addData", "params": {"path": "${loop.item}"}}},
    {"id": "vector", "tool": "rustgis_run_tool", "server": "rustgis",
     "arguments": {"tool": "geolibre:raster_to_vector_polygons", "params": {"input": "${steps.carga.layersAdded.0}"}}},
    {"id": "fin", "tool": "atlas_control", "control": "notify", "message": "Listo en ${workspace.name}"}
  ],
  "layout": {"links": [["search", "hay_escenas", "output_1"], ["hay_escenas", "indices", "output_1"],
                       ["hay_escenas", "sin_escenas", "output_2"], ["indices", "ver_qgis", "output_1"],
                       ["indices", "cada_indice", "output_1"], ["cada_indice", "carga", "output_1"],
                       ["carga", "vector", "output_1"], ["cada_indice", "fin", "output_2"]]}
}
```

- `hay_escenas` usa una condición sugerida; su salida **No** avisa en vez de detener la receta.
- `ver_qgis` (QGIS) y `cada_indice` (RustGIS) salen de la misma caja: corren **a la vez**.
- Dentro del For, `carga` usa `${loop.item}` y `vector` usa la capa que creó `carga` en esa vuelta.
- `fin` está en la salida **al terminar** del For: se ejecuta una vez, después de las dos vueltas.
- El script `indices.js` termina con `var EXPORT = {ndvi: ndvi, ndwi: ndwi};`.

## 10. Errores frecuentes

| Síntoma | Causa | Arreglo |
|---|---|---|
| `Total request size (...) must be less than or equal to 50331648 bytes` | El archivo supera los 48 MB de la descarga directa | RGB en 8 bits (`imagen.visualize(...)`), más `export_scale` o destino `drive` + `gee_download_export` ([sección 7](#7-cajas-que-ejecutan-código)) |
| `Invalid GeoJSON geometry` en un script de Earth Engine | El script pone la ruta de un archivo como área | Usa `AOI` (la geometría que llega de la caja) |
| `'steps.X' no tiene 'result'` en un Switch | Esa caja no devuelve `result` (un script JS solo devuelve `export`, `stdout`...) | Elige la condición sugerida, p. ej. `${steps.run_code.export.count} >= 1` |
| `path is required` dentro de un For | Se usó `${steps.<for>.items}` (la lista entera) | Dentro del cuerpo usa `${loop.item}` |
| `'${loop.items}' no válida` | Error de escritura | Es `${loop.item}`, sin s |
| `The path {...} does not exist` en `load_layers` | Se pasó `export.files` (todos los archivos) como una ruta | Un elemento por archivo: `export.files.ndvi.output_path` |
| RustGIS: `couldn't be converted to longitude/latitude` | La vectorización de RustGIS no puede con un ráster en UTM | CRS manual `4326` en la caja que carga el ráster (o expórtalo en `EPSG:4326`) |
| RustGIS: `is a raster layer; it has no rows` | `rustgis_read_features` apunta al ráster cargado | Apúntalo a la capa vectorial, p. ej. `${steps.vector.layersAdded.0}` |
| Cientos de miles de polígonos | Se vectorizó un índice continuo (NDVI, NDWI) | Clasifícalo antes en pocas clases |
| `save_project`: `Ruta de salida rechazada` | Su `path` apuntaba a una capa temporal | `path` vacío = guarda el proyecto abierto en su archivo; uno nuevo: `${workspace.path}/proyecto.qgz` |
| Una base llamada `2.gpkg` | `db_create` tenía `name = ${steps.<for>.iterations}` (el número de vueltas) | Un nombre fijo, p. ej. `resultados` |
| La segunda vuelta de un For choca con la primera | Las dos guardan con el mismo nombre | Usa `${loop.index}` en el nombre o la ruta |
| Un Notify «falló» se envía siempre | Está en la salida 2 del For, que es «al terminar», no «error» | Para avisar de errores mira la luz roja o el estado del job |
| `Connection closed` en RustGIS | Se perdió la conexión con su programa; AtlasGeo la reconecta solo | Vuelve a ejecutar; si se repite, revisa que RustGIS esté abierto con su MCP Relay |

## 11. Comandos y tools del LLM

Los comandos completos, con todas sus opciones, están en [COMANDOS.md](COMANDOS.md#workflows-workflow).

| Comando | Qué hace |
|---|---|
| `atlasgeo workflow carpeta "<ruta>"` | Elige la carpeta de workflows y crea sus subcarpetas |
| `atlasgeo workflow template <archivo>` | Crea una receta de ejemplo para editar |
| `atlasgeo workflow add <archivo>` | Registra un workflow que está fuera de la carpeta |
| `atlasgeo workflow list` · `show <nombre>` | Lista los workflows / muestra los pasos de uno |
| `atlasgeo workflow validate <nombre>` | Revisa llaves, referencias y entradas antes de ejecutar |
| `atlasgeo workflow abrir <nombre>` | Lo abre en tu editor (`workflow editor code` para elegir VS Code, Cursor...) |
| `atlasgeo workflow job` · `job <id>` · `job <id> --cancelar` | Últimas corridas / pasos, error y productos de una / cancelarla |
| `atlasgeo workflow remove <nombre>` | Lo quita del registro (no borra el archivo) |

Una receta de AtlasGeo se **lanza** desde la WebUI o desde el LLM, porque usa los programas conectados al gateway. El
LLM usa estas tools:

| Tool | Qué hace |
|---|---|
| `workflow_list` · `workflow_info` | Lista los workflows y muestra uno |
| `workflow_validate` | Valida una receta |
| `workflow_run` | La ejecuta (`parameters` para las entradas, `from_step` para retomar) |
| `workflow_canvas` | Crea o edita una receta **en vivo** en el editor abierto (la forma de crear o editar) |
| `workflow_save` | Guarda como receta lo que acaba de salir bien en el chat, cuando el editor no está abierto |
| `workflow_job` | Consulta las últimas corridas o el avance de una receta; también permite cancelarla con `action="cancel"` |
| `job_watch` · `job_events` | Deja una corrida larga vigilada o consulta eventos pendientes del vigilante |
| `job_confirmation` | Deja un arreglo propuesto para que lo apruebes antes de relanzar |

`workspace_settings` informa la política de errores y el estado del vigilante del workspace. En las recetas se puede
usar `colab_run_code` para ejecutar Python en el kernel de Colab; sus parámetros y su respuesta están en
[HERRAMIENTAS.md](HERRAMIENTAS.md#google-colab). Las demás tools de Colab se usan desde el chat o la CLI; los
comandos están en [COMANDOS.md](COMANDOS.md#google-colab-colab).
