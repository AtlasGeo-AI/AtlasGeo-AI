---
name: gis-crs-datums-proyecciones
description: >
  Usar para decidir, verificar, asignar o transformar sistemas de referencia de coordenadas (CRS), datums y proyecciones, y para
  elegir en qué CRS medir distancias, áreas o ángulos en cualquier país. Activar cuando el usuario mencione: CRS, EPSG, datum,
  proyección, UTM, WGS84, ETRS89, SIRGAS, NAD83, reproyectar, coordenadas desplazadas, capas que no se superponen, áreas en grados,
  altura elipsoidal u ortométrica, geoide.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: alta
areas: [gis-fundamentos, geodesia, calidad]
---

# CRS, datums y proyecciones (aplicable a cualquier país)

## Cuándo usar
- Antes de cualquier medición (longitud, área, pendiente) o de cualquier operación entre dos o más capas.
- Cuando dos capas "no coinciden", están desplazadas decenas o cientos de metros, o aparecen en el océano/otro continente.
- Al entregar datos: elegir el CRS de entrega.
- No cubre ajuste de redes GNSS ni geodesia de precisión (usa el servicio geodésico nacional).

## Antes de empezar
Necesitas, por cada capa: **CRS declarado** (código EPSG o WKT), **unidades**, y si hay altura, **su referencia vertical**. Además:
- **País o región** del proyecto: define el marco oficial. **No asumas un país**: un usuario puede trabajar en cualquiera.
- **Qué se va a medir** (distancias, áreas, ángulos, solo visualizar).
- **Extensión**: si cruza varias zonas UTM o es continental/global, cambia la elección.

Si falta el CRS: **no lo adivines**. Mira el rango de las coordenadas (valores entre −180/180 y −90/90 sugieren grados; seis cifras en X y siete en Y sugieren metros
proyectados), compara con una capa de referencia conocida, y **pregunta al usuario**. Si el usuario no sabe, propón candidatos y verifica visualmente contra una base.

## Flujo recomendado
1. **Leer el CRS** de cada capa (código EPSG o WKT) y sus unidades. Registrar capas sin CRS o con CRS "desconocido".
2. **Distinguir dos acciones**: *asignar* un CRS (corregir una etiqueta ausente o errónea, no cambia números) y *transformar* (reproyectar, cambia los números). Asigna solo si estás seguro de cuál es el CRS real del dato [F1].
3. **Elegir el CRS de trabajo** según la tarea (tabla de criterios): proyectado local para medir; de área equivalente para áreas en regiones grandes; geográfico para almacenar/intercambiar globalmente.
4. **Comprobar el datum**: si el origen y el destino usan datums distintos, usa la transformación recomendada para esa región (rejilla o parámetros), no una por defecto [F1][F2].
5. **Reproyectar** con el método de remuestreo adecuado: vecino más cercano para categorías, bilineal/cúbico para continuos.
6. **Verificar**: superponer sobre una base conocida y comparar un punto de control; revisar que extensión y área tengan orden de magnitud correcto.
7. **Registrar** CRS origen, destino, transformación usada y fecha.

## Parámetros y criterios
**Elección del CRS de trabajo**

| Objetivo | CRS recomendado | Nota |
|---|---|---|
| Medir distancias/áreas en una zona de hasta unos 6° de longitud | UTM de la zona (WGS 84 o el datum oficial del país) | La zona UTM mide 6° de longitud; número de zona = parte entera de (longitud + 180)/6 + 1 [F3] |
| Área de un país o continente | Proyección de **área equivalente** (p. ej. Albers, LAEA) | Evita sesgo de área de UTM en extensiones grandes [F1] |
| Distancias en un área que cruza varias zonas UTM | CRS nacional oficial o proyección cónica conforme/azimutal local | Reproyectar y verificar la distorsión [F1] |
| Visualización en web | EPSG:3857 (Pseudo-Mercator) **solo para mostrar** | Distorsiona áreas y distancias fuera del ecuador; no medir en él [F1] |
| Almacenar/intercambiar globalmente | Geográfico (WGS 84, EPSG:4326, o el oficial: ETRS89 EPSG:4258, SIRGAS 2000 EPSG:4674) | Las unidades son grados: no medir directamente [F1] |

**Códigos habituales WGS 84 / UTM**: norte = EPSG:32601 a 32660; sur = EPSG:32701 a 32760 (32600 o 32700 + número de zona) [F3].

**Ejemplos regionales de marcos oficiales** (orientativo; confirma siempre con el organismo cartográfico nacional del usuario):

| Región | Marco geodésico | CRS proyectados habituales |
|---|---|---|
| Europa / España peninsular y Baleares | ETRS89 (EPSG:4258) | ETRS89 / UTM 28N–38N: EPSG:25828–25838; ETRS89 LAEA Europa EPSG:3035 [F2] |
| Canarias | REGCAN95 | REGCAN95 / UTM 28N: EPSG:4083 [F2] |
| Perú | SIRGAS / WGS 84 | WGS 84 / UTM 17S–19S: EPSG:32717–32719 [F2] |
| Colombia | MAGNA-SIRGAS | Origen Nacional EPSG:9377 [F2] |
| Argentina | POSGAR 2007 | Fajas 1–7: EPSG:5343–5349 [F2] |
| Chile | SIRGAS-Chile | UTM 18S/19S: EPSG:5362 / 5361 [F2] |
| Brasil | SIRGAS 2000 (EPSG:4674) [F4] | UTM 18S–25S: EPSG:31978–31985 [F2] |
| EE. UU. continental | NAD83(2011) | Albers CONUS EPSG:6350 [F2] |

**Precisión esperada**: una transformación entre datums sin rejilla/parámetros locales puede dejar errores de metros; con la transformación oficial suele ser sub-métrica o de pocos decímetros, según la región. Reporta el error esperado, no lo supongas [F1].

## Reglas duras
- **No reproyectes "a ojo"**: indica CRS origen y destino con su código.
- **Nunca uses "asignar CRS" para arreglar una capa que está desplazada**: eso no mueve nada; el desplazamiento viene de un datum/CRS mal declarado.
- **No calcules áreas en grados** ni en EPSG:3857.
- Si el dato tiene alturas, **pregunta si son elipsoidales u ortométricas** antes de compararlas con cotas o con un MDT.
- Si hay dudas entre dos CRS candidatos, muestra ambos al usuario y deja que confirme con un punto conocido.

## Errores frecuentes
- Capa que "salta" cientos de metros: datum distinto (p. ej. un datum local antiguo contra WGS 84/ETRS89/SIRGAS) sin transformación.
- Coordenadas con X e Y invertidas (orden latitud/longitud vs longitud/latitud); el eje X es longitud.
- Zona UTM equivocada (el dato cae en el hemisferio o el huso incorrecto).
- Mezclar metros y pies (algunos CRS nacionales usan pies).
- Reproyectar un raster categórico con interpolación bilineal (inventa clases).
- Mantener un CRS de proyecto distinto del de los datos y creer que "están en el mismo".

## Validación
- Toda capa de entrada tiene CRS conocido; el CRS de salida está declarado en el archivo.
- Superposición con una base de referencia: sin desplazamiento visible a la escala de trabajo.
- Un punto de control conocido cae dentro de la tolerancia (indica cuál).
- Las áreas recalculadas tienen orden de magnitud correcto (compara con un valor conocido o con un polígono simple).

## Qué reportar al usuario
- CRS origen → CRS destino (códigos EPSG) y la transformación aplicada.
- Por qué se eligió ese CRS de trabajo.
- Error o incertidumbre esperada del cambio de datum.
- Si hubo que asumir algo, qué y cómo comprobarlo.

## Herramientas
Reproyección y consulta de metadatos con las herramientas de geoproceso nativas del motor disponible (búsqueda con `find_tool_for_task`); para bases de datos espaciales,
la transformación de SRID se hace en la propia consulta. Para listar capas y su CRS usa `workspace_catalog` o las herramientas de inspección de cada dato.

## Fuentes
- [F1] PROJ (vigente). Documentación y FAQ: transformaciones entre datums, operaciones y buenas prácticas de CRS. https://proj.org/en/stable/faq.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] EPSG Registry (vía epsg.io). Definición y área de uso de los CRS citados (p. ej. EPSG:25830, 32718, 31978, 9377, 5343, 4083, 6350, 3035, 4258). https://epsg.io/25830 — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] EPSG Registry (vía epsg.io). WGS 84 / UTM: convención de códigos 326xx (norte) y 327xx (sur). https://epsg.io/32718 — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] SIRGAS (vigente). Sistema de Referencia Geocéntrico para las Américas: definición y realizaciones. https://www.sirgas.org/en/ — verificado: 2026-10-10 — tipo: doc-oficial
