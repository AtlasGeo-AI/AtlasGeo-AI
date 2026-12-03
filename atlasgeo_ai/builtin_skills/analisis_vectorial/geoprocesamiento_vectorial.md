---
name: gis-geoprocesamiento-vectorial
description: >
  Usar para operaciones vectoriales de análisis espacial: buffer, recorte (clip), intersección, unión, disolución, diferencia,
  unión espacial (spatial join), selección por ubicación, transferencia de atributos y cálculo de áreas/longitudes. Activar
  cuando el usuario mencione: buffer, área de influencia, recortar, intersectar, unir capas, disolver, spatial join, qué cae
  dentro de, cuántos puntos hay en cada polígono, superposición, overlay, porcentaje de superficie.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [analisis-vectorial, gis-fundamentos]
---

# Geoprocesamiento vectorial

## Cuándo usar
- Cualquier operación de superposición, proximidad por buffer, agregación o conteo entre capas vectoriales.
- Para conteos por zona (puntos en polígonos), longitudes de líneas dentro de polígonos, o porcentaje de superficie afectada.
- Para distancias a elementos o rutas usa `gis-proximidad-y-redes`; para datos raster por zona, `raster-algebra-reclasificacion-zonales`.

## Antes de empezar
Necesitas: **capas de entrada** (y cuál es "la base"), **pregunta que responde la operación** (¿cuánto?, ¿dónde?, ¿qué entidades?), **CRS proyectado en metros** para medir, y
**qué atributos** deben viajar a la salida. Si el usuario dice "buffer de 500" sin unidad, **pregunta la unidad**; no asumas metros.

## Flujo recomendado
1. **Revisar la validez** de las geometrías (ver `gis-calidad-y-limpieza-de-datos`) y que todas las capas compartan CRS proyectado (ver `gis-crs-datums-proyecciones`).
2. **Elegir la operación** según la pregunta (tabla de criterios).
3. **Crear índice espacial** en capas grandes antes de operar [F2].
4. **Ejecutar** sobre copias y escribir a una capa nueva.
5. **Corregir artefactos**: astillas (slivers) tras overlay, polígonos multipartes no deseados, geometrías vacías.
6. **Recalcular medidas** (área, longitud) después de la operación, en el CRS de medición.
7. **Contrastar**: comparar totales antes/después y revisar visualmente un par de casos.

## Parámetros y criterios
| Pregunta | Operación | Atributos de salida |
|---|---|---|
| ¿Qué parte de A cae dentro de B? | Recorte (clip): geometría de A limitada por B | Solo los de A |
| ¿Qué atributos combinan A y B donde se solapan? | Intersección | De A y B |
| ¿Cuánto cubre B de cada A? | Intersección + suma de áreas por A ÷ área de A | De A + % |
| ¿A qué zona pertenece cada punto? | Unión espacial punto-en-polígono | Los de la zona sobre el punto |
| ¿Cuántos elementos hay por zona? | Unión espacial con agregación (conteo) | Conteo por zona |
| Agrupar por atributo | Disolución | Resumen estadístico por grupo |
| Zona de influencia | Buffer en metros (CRS proyectado) | Distancia como atributo |
| ¿Qué NO está cubierto? | Diferencia (A menos B) | De A |

**Predicados espaciales** (relaciones DE-9IM): `intersects` (toca o comparte interior), `within`/`contains` (completamente dentro), `touches` (solo borde): un punto en el borde de dos polígonos "intersects" ambos pero no está "within" ninguno [F1][F2].
**Buffer**: redondeo por defecto con 8 segmentos por cuarto de círculo en GEOS [F2]; un buffer en grados es incorrecto: usa metros proyectados.

## Reglas duras
- **Nunca** hagas un buffer, área o longitud en grados.
- **No** uses intersección cuando solo quieres seleccionar; selecciona por ubicación (más rápido y sin duplicar geometrías).
- **Una unión espacial uno-a-muchos duplica filas**: decide si agregas (suma, conteo, mayor área) o conservas duplicados y avisa.
- **Atributos numéricos** de polígonos cortados (p. ej. población) **no** se pueden sumar tal cual; reparte por proporción de área (o por otra variable de apoyo) y dilo.
- Si el resultado está vacío, **diagnostica** (CRS, solape de extensiones) antes de concluir "no hay nada".

## Errores frecuentes
- Capas en CRS distintos: la operación devuelve vacío o resultados desplazados.
- Astillas diminutas tras la unión/intersección (bordes casi coincidentes) que inflan el conteo.
- Contar dos veces entidades que caen en el borde común de dos polígonos.
- Disolver sin definir el campo y perder la diferenciación.
- Buffer negativo que elimina entidades pequeñas sin aviso.
- Olvidar que el recorte no combina atributos de la capa de recorte.

## Validación
- La suma de áreas de las partes (tras intersección/disolución) se acerca al área del conjunto; explica la diferencia.
- Conteos por zona suman el total (o la diferencia se explica por entidades fuera de toda zona).
- Un par de entidades revisadas a mano coinciden con el resultado.
- La salida no tiene geometrías inválidas ni vacías.

## Qué reportar al usuario
Operación realizada y con qué parámetros (distancia con unidad), CRS usado, número de entidades de entrada y salida, tabla de resultados (conteos, áreas con unidad), supuestos (reparto proporcional, tratamiento de bordes) y ruta de la salida.

## Herramientas
Usa los algoritmos nativos del motor de geoproceso (búsqueda con `find_tool_for_task`) o SQL espacial en la base de datos (`ST_Intersection`, `ST_Buffer`, `ST_Intersects`); evita escribir
código si existe el algoritmo; en Python, Shapely implementa las mismas operaciones [F3]. El linaje de cada herramienta guardada lo registra AtlasGeo; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] OGC (vigente). Simple Feature Access: predicados espaciales y relaciones entre geometrías. https://www.ogc.org/standards/sfa/ — verificado: 2026-10-10 — tipo: estandar
- [F2] PostGIS (vigente). ST_Buffer (segmentos por cuarto de círculo) y ST_Intersects (uso de índice espacial). https://postgis.net/docs/ST_Buffer.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Shapely (vigente). Manual de operaciones sobre geometrías planas. https://shapely.readthedocs.io/en/stable/manual.html — verificado: 2026-10-10 — tipo: doc-oficial
