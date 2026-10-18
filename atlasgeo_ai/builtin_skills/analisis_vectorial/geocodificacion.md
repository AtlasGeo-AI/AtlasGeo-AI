---
name: gis-geocodificacion
description: >
  Usar para convertir direcciones, topónimos o códigos postales en coordenadas (geocodificación) y coordenadas en direcciones
  (inversa), evaluando la calidad de cada resultado. Activar cuando el usuario mencione: geocodificar, direcciones a coordenadas,
  ubicar direcciones, tabla de direcciones, nombres de lugares, coordenadas desde dirección, Nominatim, geocodificación inversa,
  georreferenciar una lista de clientes/establecimientos.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, datos]
---

# Geocodificación

## Cuándo usar
- Una tabla con direcciones o nombres de lugar debe convertirse en puntos.
- Hay que asignar una dirección o un topónimo a coordenadas conocidas (inversa).
- No sirve para localizar parcelas catastrales exactas si no hay un callejero oficial.

## Antes de empezar
Pregunta: **país/región** de las direcciones, **volumen** (decenas, miles, millones), **uso del resultado** (cartografía, análisis, decisión legal), y si hay **datos personales**
(direcciones de personas): requiere cuidado de privacidad. Si el usuario no tiene proveedor, **no envíes datos sensibles a servicios públicos** sin avisarle; propón un geocodificador local con callejero abierto o oficial.

## Flujo recomendado
1. **Normalizar las direcciones**: separar calle, número, localidad, código postal, país; quitar abreviaturas inconsistentes, mayúsculas y espacios.
2. **Elegir el servicio**: callejero oficial/puntos de portal > calles interpoladas > centroide de código postal o de localidad; el nivel de detalle define la exactitud [F1].
3. **Respetar los límites del servicio**: el servicio público de Nominatim exige como máximo una petición por segundo, identificación de la aplicación y no uso masivo; para volúmenes grandes, usa una instancia propia [F2][F3].
4. **Ejecutar** guardando, por cada dirección, el texto original, las coordenadas, el nivel de coincidencia y el servicio/fecha.
5. **Clasificar la calidad**: coincidencia exacta de portal, interpolada en calle, solo localidad, sin coincidencia.
6. **Revisar** las de baja calidad y los resultados fuera del área esperada (p. ej. otra ciudad con la misma calle).
7. **Entregar** en un CRS declarado (normalmente geográfico WGS 84) con un campo de calidad.

## Parámetros y criterios
| Nivel de coincidencia | Uso adecuado |
|---|---|
| Punto de portal / parcela | Análisis a escala de edificio |
| Calle interpolada | Análisis a escala de barrio; el error puede ser de decenas de metros [F1] |
| Código postal o localidad (centroide) | Solo agregación por zona; no para distancias |
| Sin coincidencia | Excluir y listar |

## Reglas duras
- **No** presentes coordenadas de centroide de localidad como si fueran exactas.
- **No** envíes listas con datos personales a un servicio externo sin consentimiento y sin avisar al usuario.
- **No** supere los límites de uso del servicio: puede bloquear al usuario.
- Reporta la **tasa de coincidencia** y no la maquilles descartando fallos.

## Errores frecuentes
- Dirección ambigua (misma calle en varias localidades) resuelta al lugar equivocado.
- Orden de columnas lat/lon invertido al escribir la salida.
- Direcciones nuevas o rurales sin número que caen al centroide.
- Caracteres especiales y codificación incorrecta en el texto de entrada.

## Validación
- Todos los puntos caen dentro del país/región esperados; fuera de la caja envolvente, se marcan.
- Una muestra aleatoria revisada a mano (por ejemplo contra una imagen aérea) confirma la calidad (indica cuántas revisaste).
- Tasa de coincidencia por nivel reportada.

## Qué reportar al usuario
Número de direcciones, tasa de coincidencia por nivel, servicio usado y fecha, límites o licencias del servicio, lista de direcciones sin resolver y recomendaciones para mejorarlas.

## Herramientas
Geocodificador disponible o instancia propia; para ajuste final de puntos a calles use `gis-proximidad-y-redes`. Los resultados se guardan con `gis-formatos-y-conversion-de-datos`.

## Fuentes
- [F1] Zandbergen, P. A. (2008). A comparison of address point, parcel and street geocoding techniques. Computers, Environment and Urban Systems 32(3):214–232. https://doi.org/10.1016/j.compenvurbsys.2007.11.006 — verificado: 2026-10-10 — tipo: paper
- [F2] OpenStreetMap Foundation (vigente). Nominatim Usage Policy. https://operations.osmfoundation.org/policies/nominatim/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] Nominatim (vigente). API de búsqueda y geocodificación inversa. https://nominatim.org/release-docs/latest/api/Search/ — verificado: 2026-10-10 — tipo: doc-oficial
