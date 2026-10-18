---
name: gis-destilado-de-documentos
description: >
  Usar cuando el usuario sube o menciona un documento grande (norma técnica, informe, paper, manual, tabla) y se quiere
  conservar SOLO lo relevante en el cerebro de aprendizaje, sin gastar tokens leyendo todo: conversión local a Markdown,
  extracción de cifras, requisitos, definiciones, parámetros y procedimientos, y registro con fuente. Activar cuando el
  usuario mencione: resumir documento, extraer lo importante, norma, subir PDF, informe largo, aprender de este documento,
  guardar en el cerebro, extraer parámetros, destilar.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [conocimiento, documentos, calidad]
---

# Destilado de documentos al cerebro de aprendizaje

## Cuándo usar
- El documento es largo y solo una parte sirve para el trabajo geoespacial (umbrales, tolerancias, definiciones, pasos).
- Se quiere que AtlasGeo **recuerde** el contenido útil sin volcar el documento entero.
- Para guardar un documento completo tal cual: `ingest_document`. Para solo obtener su texto: vista Documentos → "solo convertir".

## Antes de empezar
Aclara: **qué se quiere aprender** del documento (el *foco*: tema, parámetro, norma), **su autoridad y vigencia** (¿norma oficial?, ¿año?, ¿versión?) y **a qué proyecto o dominio** servirá. Si el usuario no da foco, **destila sin foco** y
muéstrale qué se conservó. Si el documento parece sensible o con derechos restrictivos, **avisa** antes de guardarlo.

## Flujo recomendado
1. **Convertir en local** a Markdown (sin LLM) y revisar que haya texto; un PDF escaneado sin OCR no produce texto: avisa.
2. **Destilar con el motor local** (`distill_document`, sin guardar) indicando el foco; revisa lo conservado [F1][F2].
3. **Curar tú**: de lo conservado, quédate con lo accionable: cifras con su unidad y condición, requisitos ("debe", "no debe"), definiciones, fórmulas y pasos; descarta lo vago.
4. **Verificar contra el original** cualquier cifra que vayas a guardar: no la reescribas de memoria; cita sección o página.
5. **Guardar** en el cerebro de aprendizaje con `save_to_brain`: un nodo por idea (título específico, cuerpo breve, etiquetas, **fuente**).
6. **Enlazar** con lo que ya existe (`buscar_en_cerebro`) para no duplicar y para relacionar con skills afines.
7. **Reportar** qué se guardó y qué se dejó fuera.

## Parámetros y criterios
| Qué conservar | Qué descartar |
|---|---|
| Tablas con cifras, umbrales y tolerancias (con unidades) | Índices, tablas de contenido, agradecimientos |
| Requisitos normativos ("debe", "máximo", "mínimo") | Historia y contexto institucional sin parámetros |
| Definiciones y términos | Referencias bibliográficas completas (guarda solo la cita del documento) |
| Procedimientos paso a paso y fórmulas | Texto repetido, pies y cabeceras de página |
| Alcance y condiciones de aplicación | Opiniones sin respaldo |

El destilado local usa la frecuencia y la posición de señales (cifras, términos normativos, estructura) para puntuar bloques; es una aproximación y **no sustituye** la lectura crítica de lo conservado [F1][F2].
El presupuesto por defecto conserva una fracción del documento (criterio práctico).

## Reglas duras
- **Nunca** guardes una cifra que no verificaste en el original.
- **Nunca** guardes sin **fuente** (documento, versión, sección o página).
- **Nunca** presentes un resumen como si fuera la norma: indica que es un extracto.
- **Nunca** envíes el documento completo al contexto si supera unas pocas páginas: usa la conversión local y el destilado.
- **No** mezcles conocimiento de documentos de versiones distintas sin indicar cuál rige.
- El destilado va al cerebro de **aprendizaje**, no al BASE.

## Errores frecuentes
- Perder la condición de una cifra (por ejemplo, "en zonas urbanas") al resumir.
- Guardar tablas sin sus unidades o encabezados.
- Duplicar notas ya existentes.
- Confiar en un PDF escaneado que no se pudo leer.

## Validación
- Cada nota guardada tiene fuente y su cifra coincide con el original.
- El conjunto conservado responde las preguntas del foco.
- No hay duplicados evidentes en el cerebro.

## Qué reportar al usuario
Documento y versión, foco, cuánto se conservó (porcentaje), lista de notas guardadas con sus títulos, lo descartado y limitaciones (OCR, tablas complejas).

## Herramientas
AtlasGeo: `distill_document(file_path, focus, max_chars, save)`, `save_to_brain(title, body, type, tags, source, related)`, `buscar_en_cerebro`, `leer_nota_cerebro` e `ingest_document`. En la WebUI: vista **Documentos** → "Extraer solo lo relevante".
Conversión local con MarkItDown [F3].

## Fuentes
- [F1] Luhn, H. P. (1958). The automatic creation of literature abstracts. IBM Journal of Research and Development 2(2):159–165. https://doi.org/10.1147/rd.22.0159 — verificado: 2026-10-10 — tipo: paper
- [F2] Nenkova, A. y McKeown, K. (2011). Automatic summarization. Foundations and Trends in Information Retrieval 5(2–3):103–233. https://doi.org/10.1561/1500000015 — verificado: 2026-10-10 — tipo: libro
- [F3] Microsoft (vigente). MarkItDown: conversión de documentos Office, PDF y HTML a Markdown. https://github.com/microsoft/markitdown — verificado: 2026-10-10 — tipo: doc-oficial
