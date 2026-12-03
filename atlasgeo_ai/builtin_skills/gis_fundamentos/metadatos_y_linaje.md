---
name: gis-metadatos-y-linaje
description: >
  Usar para documentar un dato o un análisis geoespacial: metadatos mínimos (título, resumen, extensión, CRS, fecha, responsable,
  licencia, calidad) y linaje (de dónde viene, qué procesos y parámetros lo produjeron). Activar cuando el usuario mencione:
  metadatos, ficha del dato, linaje, procedencia, ISO 19115, INSPIRE, catálogo, documentar, reproducibilidad, entrega de datos,
  licencia, "de dónde sale este dato".
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, calidad]
---

# Metadatos y linaje de datos

## Cuándo usar
- Al entregar o publicar cualquier capa, raster o mapa.
- Al recibir un dato sin documentación y necesitar saber si es confiable.
- Al cerrar un análisis para que otra persona (o el propio usuario en seis meses) lo pueda repetir.

## Antes de empezar
Reúne: **quién es el responsable** (organización/persona de contacto), **la licencia o restricción de uso**, **el propósito** del dato y **el nivel de detalle** esperado (ficha
corta de entrega o registro de catálogo normalizado). Si el usuario no sabe qué campos poner, usa el conjunto mínimo de la tabla.

## Flujo recomendado
1. **Extraer lo que el dato ya dice**: CRS, extensión, resolución o escala, número de entidades, campos, fecha de creación del archivo.
2. **Completar lo que solo el usuario sabe**: fuente original, fecha de referencia del dato (no la del archivo), responsable, licencia, limitaciones de uso.
3. **Describir el linaje**: lista ordenada de pasos desde el origen hasta el producto (insumos con versión/fecha → proceso con parámetros → salida). Cada paso: qué, con qué herramienta, con qué valores [F2].
4. **Declarar la calidad**: exactitud posicional (cómo se midió), exhaustividad, consistencia lógica, exactitud temática si aplica [F3].
5. **Elegir el formato**: ficha en texto/Markdown para uso interno; ISO 19115 o perfil regional (p. ej. INSPIRE) para catálogos [F1][F4].
6. **Guardar junto al dato** (archivo hermano o metadatos embebidos) y registrar en el catálogo de trabajo.

## Parámetros y criterios
Conjunto mínimo recomendado de campos:

| Campo | Qué contiene |
|---|---|
| Título y resumen | Nombre claro y qué representa en pocas frases |
| Fuente y responsable | Organización/persona y contacto |
| Fecha de referencia | Fecha a la que describe el dato; fecha de publicación |
| Extensión | Caja envolvente y/o descripción geográfica |
| Sistema de referencia | CRS con código y, si hay altura, su referencia vertical [F1] |
| Resolución o escala | Tamaño de píxel o escala de captura |
| Linaje | Pasos de producción con parámetros [F2] |
| Calidad | Medidas con método y valor [F3] |
| Licencia y restricciones | Condiciones de uso y atribución |
| Palabras clave y categoría temática | Para búsqueda en catálogo [F1] |

## Reglas duras
- **No inventes** fuentes, fechas, licencias ni responsables; si no se conocen, escribe "no declarado".
- **No copies** metadatos de otro dato "porque se parecen".
- El linaje debe poder **repetirse**: parámetros con valores, no "se aplicó un filtro".
- Distingue **fecha del dato** de **fecha de proceso**.

## Errores frecuentes
- Documentar la fecha del archivo (cuando se guardó) como fecha del dato.
- Omitir el CRS vertical o la unidad de la altura.
- Linaje vacío o genérico ("procesado en SIG").
- No indicar la exactitud ni cómo se obtuvo.
- Perder los metadatos al convertir de formato (Shapefile/CSV no los conservan).

## Validación
- Todos los campos mínimos tienen valor o "no declarado" explícito.
- Un tercero podría reproducir el producto con solo el linaje.
- Coinciden los metadatos con el dato (CRS, extensión, resolución).

## Qué reportar al usuario
La ficha completada (o su ruta), la lista de campos "no declarado" que el usuario debe aportar y el formato elegido.

## Herramientas
AtlasGeo registra el linaje de cada ejecución de una herramienta, script o análisis guardado (parámetros, duración y resultado) en su registro de linaje, sin que lo pida el agente; al cerebro solo van una lección o un error, con `log_execution`, conectados a lo que tratan. Para
metadatos normalizados, produce un archivo hermano del dato.

## Fuentes
- [F1] ISO (2014). ISO 19115-1:2014 Geographic information — Metadata. https://www.iso.org/standard/53798.html — verificado: 2026-10-10 — tipo: estandar
- [F2] W3C (2013). PROV-Overview: modelo de procedencia (entidades, actividades, agentes). https://www.w3.org/TR/prov-overview/ — verificado: 2026-10-10 — tipo: estandar
- [F3] ISO (2013). ISO 19157 Data quality. https://www.iso.org/standard/32575.html — verificado: 2026-10-10 — tipo: estandar
- [F4] INSPIRE (vigente). Guías técnicas de metadatos de la infraestructura de datos espaciales europea. https://inspire.ec.europa.eu/ — verificado: 2026-10-10 — tipo: guia
