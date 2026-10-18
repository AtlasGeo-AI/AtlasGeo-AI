---
name: teledeteccion-envi-correccion-atmosferica
description: >
  Usar cuando la corrección atmosférica o radiométrica se va a hacer con ENVI (Landsat, Sentinel-2 u otros): comprobar
  versión y tareas disponibles, abrir Landsat 9 en ENVI que no lo reconoce (copia del MTL como Landsat 8), elegir entre
  FLAASH, QUAC, DOS e IAR según lo que EXISTA en la instalación y no programar en IDL lo que ya es una tarea. Activar
  cuando el usuario mencione: ENVI, FLAASH, QUAC, corrección atmosférica en ENVI, Landsat 9 en ENVI, MTL, reflectancia en
  ENVI, run_idl_code, no abre Landsat 9, atmosférica rápida.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, radiometria, envi]
menciona_software: true
---

# Corrección atmosférica en ENVI (qué existe y qué no)

## Cuándo usar
- La imagen es Landsat/Sentinel-2/otro y se va a corregir con ENVI.
- ENVI no abre una escena (típico: **Landsat 9 en ENVI anterior a su lanzamiento**).
- El usuario pide FLAASH y hay que saber, **antes de programar**, si se puede por herramienta.
- Para elegir el método sin atarlo a ENVI: `teledeteccion-correccion-atmosferica-topografica`.

## Antes de empezar
Sin escribir una sola línea de código, averigua en este orden (son llamadas baratas):
1. `envi_check` → **versión de ENVI** y `capabilities` (qué tareas clave existen en ESTA instalación: `flaash`, `quac`,
   `darksubtractioncorrection`, `iarreflectancecorrection`, `radiometriccalibration`).
2. **Sensor y nivel** de la imagen (nombre `LC08_…`/`LC09_…`/`S2…`; `*_MTL.txt`; ¿ya es reflectancia de superficie?). Si ya es producto de superficie, **no corrijas de nuevo**.
3. `search_envi_tasks` / `get_envi_task_details` para la tarea elegida.
Si falta un dato, pregúntalo; no lo supongas.

## Flujo recomendado
1. **Comprobar capacidades** (`envi_check`). Si `flaash` figura en `false`, **dilo ya** y propón alternativas: no pierdas tiempo intentándolo por código.
2. **Landsat 9**: si ENVI no lo abre, llama `prepare_landsat_for_envi(mtl_path)`: crea una **copia** `*_L8compat_MTL.txt` declarada como Landsat 8 (OLI/TIRS compatibles) junto al original, que no se modifica. Usa esa ruta como entrada [F1].
3. **Elegir método según lo que exista** (tabla): primero reflectancia TOA con `RadiometricCalibration`, luego corrección atmosférica.
4. **Ejecutar con `run_envi_task`** (parámetros: ver `get_envi_task_details`); salidas en carpeta nueva; no sobrescribir.
5. **Cargar el resultado en ENVI** para que el usuario lo vea y continúe: `run_envi_task` y `run_idl_code` muestran solos los rasters producidos; si no, `envi_display(paths)`.
6. **Validar** (agua profunda y sombras cerca de cero en NIR/SWIR; rango 0–1) y registrar el trabajo.
7. **Solo si no hay tarea** y es imprescindible, usa `run_idl_code` con código **corto y puntual**; nunca para emular FLAASH.

## Parámetros y criterios
| Necesidad | Método en ENVI | Cuándo | Fuente |
|---|---|---|---|
| Reflectancia en el techo de la atmósfera | `RadiometricCalibration` (tarea) | Siempre como primer paso; Landsat vía MTL | [F2] |
| Corrección atmosférica física | FLAASH | Solo si existe como tarea o por interfaz; requiere parámetros de atmósfera y aerosoles | [F3] |
| Corrección rápida sin datos auxiliares | `QUAC` (tarea) | Escenas con suficientes materiales distintos; no requiere metadatos atmosféricos | [F4] |
| Corrección empírica simple | `DarkSubtractionCorrection` (DOS) | Primera aproximación, una escena | [F5] |
| Reflectancia con línea interna | `IARReflectanceCorrection` | Hiperespectral sin metadatos | [F2] |

**FLAASH en ENVI 5.6**: no existe como tarea del catálogo; solo se ejecuta desde la interfaz. Si el usuario necesita FLAASH,
abre la sesión con `envi_open_session` y guíale; para flujo automático usa QUAC o DOS y explica la diferencia de exactitud (criterio práctico).

## Reglas duras
- **Nunca** empieces por `run_idl_code`: primero `envi_check` y `search_envi_tasks`.
- **Nunca** intentes emular FLAASH con código propio.
- **Nunca** modifiques el MTL original; trabaja con la copia.
- **No** apliques otra corrección a un producto que ya es reflectancia de superficie.
- **Si una tarea falla por un tipo de parámetro**, lee `get_envi_task_details` antes de pasar a código.
- **Máximo 3 intentos** por vía; luego reporta qué falló y qué alternativa hay.

## Errores frecuentes
- Pasar a IDL "porque FLAASH no se puede" en lugar de usar QUAC o DOS.
- Abrir Landsat 9 con un ENVI que no lo reconoce y concluir que "no se puede".
- Calcular índices sobre DN o reflectancia TOA sin corregir.
- Sobrescribir salidas previas o trabajar sobre los archivos originales.

## Validación
- Salida en reflectancia (rango plausible 0–1) con agua profunda cercana a cero en NIR/SWIR.
- Comparación visual con la imagen original (sin saturaciones ni bandas faltantes).
- El MTL original quedó sin cambios; la copia existe junto a él.

## Qué reportar al usuario
Versión de ENVI y tareas disponibles, método elegido y por qué (incluido si FLAASH no estaba), ruta del MTL compatible si se usó, parámetros, salidas y limitaciones del método.

## Herramientas
AtlasGeo (ENVI): `envi_check`, `search_envi_tasks`, `get_envi_task_details`, `run_envi_task`, `prepare_landsat_for_envi`, `envi_open_session`, `envi_display`, `run_idl_code` (último recurso).

## Fuentes
- [F1] USGS (vigente). Landsat 9: misión y productos (OLI-2 y TIRS-2, compatibles con Landsat 8). https://www.usgs.gov/landsat-missions/landsat-9 — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] NV5 Geospatial (vigente). ENVI: tareas de calibración radiométrica y de reflectancia. https://www.nv5geospatialsoftware.com/docs/RadiometricCalibration.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Matthew, M. W. et al. (2003). Atmospheric correction of spectral imagery: evaluation of the FLAASH algorithm with AVIRIS data. Proc. SPIE 5093. https://doi.org/10.1117/12.499604 — verificado: 2026-10-10 — tipo: paper
- [F4] Bernstein, L. S. et al. (2012). Quick atmospheric correction code: algorithm description and recent upgrades. Optical Engineering 51(11):111719. https://doi.org/10.1117/1.OE.51.11.111719 — verificado: 2026-10-10 — tipo: paper
- [F5] Chavez, P. S. (1988). An improved dark-object subtraction technique for atmospheric scattering correction of multispectral data. Remote Sensing of Environment 24(3):459–479. https://doi.org/10.1016/0034-4257(88)90019-3 — verificado: 2026-10-10 — tipo: paper
