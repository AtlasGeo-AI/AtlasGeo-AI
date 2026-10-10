---
name: gis-nlp-espacial-toponimos
description: >
  Usar para extraer y ubicar entidades geográficas en textos no estructurados (noticias, informes, redes, documentos):
  reconocimiento de topónimos, desambiguación, georreferenciación de menciones y mapeo de resultados con su incertidumbre.
  Activar cuando el usuario mencione: topónimos, extraer lugares de texto, NLP geográfico, georreferenciar noticias, mapear
  menciones, reconocimiento de entidades, gazetteer, desambiguación de lugares, documentos con ubicaciones.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, nlp, datos]
---

# NLP espacial: de textos a mapas

## Cuándo usar
- Convertir un corpus de textos en puntos o áreas (reportes de eventos, noticias de desastres, expedientes).
- Construir mapas de menciones y analizar su distribución.
- Para direcciones estructuradas: `gis-geocodificacion`.

## Antes de empezar
Aclara: **corpus** (idioma, cantidad, fuente y licencia), **qué se quiere ubicar** (lugares, direcciones, rutas), **ámbito geográfico** (país o región, que reduce la ambigüedad), **gazetteer disponible** (GeoNames, oficial) y
**exactitud requerida**. Si hay datos personales o sensibles, **detente** y confirma el tratamiento. Si el usuario no sabe, **empieza con una muestra** de textos para estimar la calidad antes de procesar todo.

## Flujo recomendado
1. **Limpiar** los textos (codificación, duplicados) y fijar el idioma.
2. **Reconocer topónimos** con un modelo de entidades nombradas apropiado al idioma [F1].
3. **Desambiguar**: asignar cada mención a una entidad del gazetteer usando contexto (país, lugares cercanos, jerarquía) [F1][F2].
4. **Georreferenciar** con las coordenadas del gazetteer y registrar el nivel (punto, localidad, región) y la confianza.
5. **Revisar** una muestra manual: precisión y exhaustividad del reconocimiento y de la desambiguación.
6. **Mapear** diferenciando la incertidumbre (menciones de baja confianza o de nivel regional).
7. **Documentar** el modelo, el gazetteer y sus versiones.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Reconocimiento y desambiguación | Son pasos distintos; el segundo es el más propenso a error [F1] |
| Gazetteer | GeoNames u oficial; cubre topónimos con coordenadas y jerarquía [F3] |
| Nivel de resolución | Una mención a una región no es un punto: declarar el nivel [F2] |
| Evaluación | Precisión y exhaustividad sobre muestra manual [F1] |

## Reglas duras
- **Nunca** presentes menciones georreferenciadas como ubicaciones exactas del evento.
- **Nunca** procesa textos personales sin autorización y sin anonimizar.
- **No** omitas la medición de calidad sobre una muestra.
- **Siempre** declara el nivel de resolución de cada punto.
- **No** publiques un mapa con incertidumbre alta sin advertirlo.

## Errores frecuentes
- Homónimos (la misma ciudad en varios países) resueltos al lugar equivocado.
- Nombres comunes confundidos con topónimos (por ejemplo, apellidos).
- Topónimos antiguos o locales ausentes del gazetteer.
- Mapear la mención y no el evento descrito.

## Validación
- Muestra anotada manualmente con precisión y exhaustividad reportadas.
- Revisión de casos ambiguos frecuentes.
- Comparación con una fuente independiente cuando existe.

## Qué reportar al usuario
Corpus y gazetteer usados, método, métricas de calidad, mapa con niveles de incertidumbre, limitaciones y cómo mejorar.

## Herramientas
Modelos de entidades nombradas y gazetteers disponibles (`find_tool_for_task`); geocodificación con `gis-geocodificacion`; ingesta de documentos largos con `ingest_document` (convertir a Markdown antes).

## Fuentes
- [F1] Leidner, J. L. y Lieberman, M. D. (2011). Detecting geographical references in the form of place names and associated spatial natural language. SIGSPATIAL Special 3(2):5–11. https://doi.org/10.1145/2047296.2047298 — verificado: 2026-10-10 — tipo: paper
- [F2] Gritta, M., Pilehvar, M. T., Limsopatham, N. y Collier, N. (2018). What's missing in geographical parsing? Language Resources and Evaluation 52:603–623. https://doi.org/10.1007/s10579-017-9385-8 — verificado: 2026-10-10 — tipo: paper
- [F3] GeoNames (vigente). Base de datos geográfica con topónimos, coordenadas y jerarquía. https://www.geonames.org/ — verificado: 2026-10-10 — tipo: doc-oficial
