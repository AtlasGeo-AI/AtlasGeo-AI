---
name: gis-automatizacion-flujos
description: >
  Usar para automatizar cadenas de geoprocesamiento repetibles: convertir un análisis manual en un flujo parametrizado,
  procesar por lotes, encadenar pasos, registrar parámetros y garantizar reproducibilidad. Activar cuando el usuario
  mencione: automatizar, flujo de trabajo, modelo de geoprocesamiento, ModelBuilder, lotes, procesar muchas capas, repetir
  análisis, pipeline, reproducible, programar una cadena de procesos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, automatizacion, calidad]
---

# Automatización de flujos de geoprocesamiento

## Cuándo usar
- Un análisis se repetirá con otros datos, zonas o fechas.
- Hay muchas entradas del mismo tipo para procesar.
- Se necesita dejar constancia exacta de qué se hizo (reproducibilidad).
- Si hay que escribir código nuevo para un paso: `gis-scripts-geoespaciales-seguros`.

## Antes de empezar
Aclara: **el flujo manual actual** (pasos, entradas, salidas), **qué varía** entre ejecuciones (parámetros), **volumen**, **dónde se ejecutará** y **qué constituye éxito**. Si el usuario no tiene el flujo documentado, **ejecútalo
primero una vez paso a paso** y registra cada paso antes de automatizar.

## Flujo recomendado
1. **Documentar** el flujo manual: pasos, herramientas, parámetros y salidas intermedias.
2. **Parametrizar**: separar entradas, parámetros y salidas; evitar rutas fijas.
3. **Reutilizar** herramientas existentes (`find_tool_for_task`, `list_generated_scripts`) antes de programar.
4. **Encadenar** pasos con validación entre ellos (existencia, CRS, NoData).
5. **Manejar errores**: continuar con el resto del lote y registrar los fallos; reintentos limitados.
6. **Registrar** parámetros, versiones y tiempos (`gis-metadatos-y-linaje`) [F1]: AtlasGeo guarda solo el linaje de cada herramienta o script guardado que se ejecuta; las lecciones, con `log_execution`.
7. **Probar** con un subconjunto y comparar con el resultado manual.
8. **Documentar el uso** y entregar el flujo con un ejemplo.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Reproducibilidad | Mismas entradas y parámetros dan el mismo resultado; registrar versiones y semillas [F1][F2] |
| Parámetros | Un archivo de configuración o argumentos explícitos; sin valores incrustados [F2] |
| Lotes | Procesar independientemente y continuar ante fallos (criterio práctico) |
| Salidas | En carpeta nueva con nomenclatura consistente; sin sobrescribir |

## Reglas duras
- **Nunca** automatices un flujo que no entiendes o no has validado manualmente.
- **Nunca** sobrescribas entradas ni salidas previas sin avisar.
- **No** incrustes rutas, credenciales ni parámetros en el código.
- **Siempre** registra qué entrada produjo qué salida.
- **Máximo 3 reintentos** ante fallo; luego reporta.

## Errores frecuentes
- Pasos que dependen de archivos intermedios no declarados.
- Fallos silenciosos en lotes (resultado vacío sin aviso).
- Diferencias de entorno (versiones) entre ejecuciones.
- Rutas absolutas que impiden reutilizar el flujo.

## Validación
- La ejecución automática reproduce el resultado manual.
- Todos los elementos del lote tienen salida o un fallo registrado.
- Los parámetros y versiones están en el registro.

## Qué reportar al usuario
Flujo (pasos y parámetros), cuántos elementos se procesaron/fallaron y por qué, tiempo total, dónde están las salidas y cómo repetir.

## Herramientas
`list_generated_scripts`, `validate_script`, `run_generated_script` y `log_execution` (lecciones y errores) del gateway; guía de scripts en `gis-scripts-geoespaciales-seguros`; para lotes de archivos, las utilidades de línea de comandos de GDAL [F3].

## Fuentes
- [F1] Sandve, G. K., Nekrutenko, A., Taylor, J. y Hovig, E. (2013). Ten simple rules for reproducible computational research. PLoS Computational Biology 9(10):e1003285. https://doi.org/10.1371/journal.pcbi.1003285 — verificado: 2026-10-10 — tipo: paper
- [F2] Wilson, G. et al. (2014). Best practices for scientific computing. PLoS Biology 12(1):e1001745. https://doi.org/10.1371/journal.pbio.1001745 — verificado: 2026-10-10 — tipo: paper
- [F3] GDAL (vigente). Utilidades de línea de comandos para procesamiento por lotes de raster y vector. https://gdal.org/en/stable/programs/index.html — verificado: 2026-10-10 — tipo: doc-oficial
