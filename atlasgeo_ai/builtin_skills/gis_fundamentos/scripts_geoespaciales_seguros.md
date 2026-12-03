---
name: gis-scripts-geoespaciales-seguros
description: >
  Usar cuando no exista una herramienta para la tarea y haya que escribir un script geoespacial (Python con GDAL/rasterio/
  geopandas/shapely): reglas para que sea correcto, reproducible y seguro con datos reales (CRS, NoData, memoria, originales,
  limpieza). Activar cuando el usuario o el flujo requiera: escribir un script, automatizar, procesamiento por lotes,
  programar un geoproceso, código GIS, rasters grandes, validar un script.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, calidad, programacion]
---

# Scripts geoespaciales seguros

## Cuándo usar
- **Solo** cuando se agotó la búsqueda de una herramienta existente (`find_tool_for_task`, `list_generated_scripts`, algoritmos nativos).
- El proceso es repetitivo (lotes) o combina pasos sin herramienta directa.
- Si ya hay herramienta nativa, **úsala**: es más fiable y trazable que un script nuevo.

## Antes de empezar
Aclara: **entradas** (rutas, formatos, CRS), **salidas** (carpeta nueva, formato), **parámetros** que el usuario quiere controlar y **volumen** (¿cabe en memoria?). Confirma qué bibliotecas hay disponibles
**sin instalar nada sin permiso**. Si falta información crítica (CRS, NoData, unidades), **pregunta**; no codifiques supuestos.

## Flujo recomendado
1. **Buscar antes de escribir**: herramientas, scripts guardados y algoritmos nativos.
2. **Diseñar en pasos pequeños**: leer → validar → procesar → escribir → verificar.
3. **Escribir con contrato**: encabezado con ID, descripción, entradas, salidas, dependencias y CRS objetivo (formato del proyecto).
4. **Validar entradas** al inicio: existencia del archivo, CRS, extensión, NoData, tipo de dato, geometrías válidas.
5. **Procesar por ventanas** los rasters grandes (lectura por bloques) para limitar memoria [F2].
6. **Escribir a una carpeta nueva** con CRS, NoData y compresión declarados; nunca sobre el original.
7. **Limpiar temporales** siempre (éxito o error) y registrar el resultado.
8. **Probar con un recorte pequeño**, verificar con casos conocidos y entonces ejecutar en todo.
9. **Guardar solo lo que se va a repetir** y como herramienta con parámetros (todo lo variable es un parámetro; nada de rutas ni fechas escritas en el código): `validate_script(save=true)` la prueba con datos de ejemplo y la deja en el toolbox AtlasGeo-AI del programa. El código de un solo uso (diagnósticos, pruebas) no se guarda: si dejó una lección, va como nota corta (1-3 frases) en `log_execution`.

## Parámetros y criterios
| Aspecto | Criterio |
|---|---|
| Rutas | Parametrizadas y con `pathlib`; sin rutas absolutas del usuario incrustadas |
| CRS | Comprobado y explícito; transformar solo con CRS origen y destino declarados [F1] |
| NoData | Definido en entrada y salida; propagado en las operaciones |
| Memoria | Lectura por ventanas o bloques para rasters que no caben en RAM [F2] |
| Reproducibilidad | Semillas aleatorias fijas, versiones de bibliotecas y parámetros registrados [F3] |
| Errores | Capturados con mensaje claro; no devolver trazas crudas al usuario |

## Reglas duras
- **Nunca** sobrescribas datos de entrada ni borres archivos que no creaste.
- **Nunca** ejecutes comandos destructivos del sistema ni instales paquetes sin permiso.
- **Nunca** concatenes entradas del usuario en comandos o SQL sin parametrizar.
- **Nunca** supongas el CRS o el NoData.
- **Máximo 3 reintentos** ante fallo; si persiste, reporta el error y lo aprendido.
- **No** envíes datos a servicios externos sin autorización.

## Errores frecuentes
- Fugas de memoria al cargar rasters enteros.
- Cierre incorrecto de datasets (archivos bloqueados en Windows).
- Mezclar rasters con distinto origen de rejilla.
- Escribir enteros con desbordamiento.
- Rutas con espacios o tildes sin manejar.

## Validación
- Corrida en un recorte reproduce un resultado esperado a mano.
- Mismas estadísticas con y sin procesamiento por bloques.
- Salida con CRS y NoData correctos; archivos temporales eliminados.

## Qué reportar al usuario
Qué hace el script, entradas/salidas, parámetros, tiempo, resultados de la validación, dónde quedó guardado y cómo repetirlo.

## Herramientas
`validate_script` (valida y, con `save=true`, guarda la herramienta en el toolbox AtlasGeo-AI), `list_generated_scripts` (reutiliza: primero las tools del toolbox AtlasGeo-AI), `run_generated_script` (ejecuta scripts guardados) y `log_execution` (lecciones y errores; el linaje de lo guardado lo registra AtlasGeo).

## Fuentes
- [F1] GDAL (vigente). Peculiaridades de la API de Python (gotchas): referencias a datasets, excepciones y CRS. https://gdal.org/en/stable/api/python/python_gotchas.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Rasterio (vigente). Lectura y escritura por ventanas. https://rasterio.readthedocs.io/en/stable/topics/windowed-rw.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Wilson, G. et al. (2014). Best practices for scientific computing. PLoS Biology 12(1):e1001745. https://doi.org/10.1371/journal.pbio.1001745 — verificado: 2026-10-10 — tipo: paper
