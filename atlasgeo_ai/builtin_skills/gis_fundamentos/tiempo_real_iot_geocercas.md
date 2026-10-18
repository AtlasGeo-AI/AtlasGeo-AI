---
name: gis-tiempo-real-iot-geocercas
description: >
  Usar para GIS en tiempo real e IoT: ingesta de flujos de datos (vehículos, sensores, estaciones), almacenamiento de series
  espaciotemporales, geocercas (geofencing) con alertas y tableros de monitoreo. Activar cuando el usuario mencione: tiempo
  real, IoT, sensores, GPS de vehículos, flota, geocerca, geofencing, alerta espacial, tablero en vivo, telemetría, boyas,
  estaciones climáticas, streaming, rastreo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [tiempo-real, iot, bases-de-datos]
---

# GIS en tiempo real, IoT y geocercas

## Cuándo usar
- Recibir posiciones o lecturas continuas y mostrarlas o analizarlas casi en vivo.
- Generar alertas cuando un elemento entra o sale de una zona (geocerca).
- Construir tableros de monitoreo.
- Para análisis históricos masivos: `gis-postgis-bases-de-datos-espaciales`.

## Antes de empezar
Define: **fuentes** (dispositivos, protocolo, frecuencia), **volumen**, **latencia aceptable**, **geometrías de las geocercas** (con CRS), **acciones** ante un evento (notificar, registrar) y **retención de datos**. Pregunta qué decisión
se toma con la alerta. Si el usuario no tiene infraestructura, **propón una arquitectura mínima** (cola de mensajes, base espacial y tablero) y deja claros los límites. Considera **privacidad** (seguimiento de personas).

## Flujo recomendado
1. **Definir el modelo de datos**: entidad, tiempo, posición, atributos; zona horaria única (UTC).
2. **Ingestar** con un protocolo ligero (por ejemplo, mensajería publicación-suscripción) y validar cada mensaje [F1].
3. **Almacenar** en una base espacial con índice espacial y temporal; conservar histórico y último estado.
4. **Evaluar geocercas**: consulta espacial por mensaje (dentro/fuera) con detección de **cambio de estado** para no repetir alertas [F2].
5. **Filtrar ruido**: descartar posiciones imposibles (saltos) y ajustar la frecuencia.
6. **Notificar** por el canal acordado y registrar el evento.
7. **Visualizar** en un tablero con actualización controlada y capas base.
8. **Monitorear** el sistema: latencia, pérdida de mensajes, dispositivos sin señal.

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Formato de intercambio | GeoJSON para geometrías en intercambio web [F3] |
| Modelo de observaciones | Estándares de sensores: entidades, observaciones y ubicaciones [F4] |
| Consulta de geocerca | Predicado espacial con índice; detectar transiciones, no cada lectura [F2] |
| Tiempo | UTC en almacenamiento; conversión solo al mostrar |

## Reglas duras
- **Nunca** rastrees personas sin base legal y consentimiento.
- **Nunca** generes una alerta por cada lectura dentro de una geocerca: solo en cambios de estado.
- **No** almacenes sin marca de tiempo ni zona horaria.
- **No** confíes en el GPS sin validar saltos y exactitud.
- **Define** la retención y el borrado de datos.

## Errores frecuentes
- Alertas repetidas por ruido de posición en el borde de la geocerca.
- Relojes de dispositivos desfasados.
- Tablas sin índices que se vuelven lentas.
- Geocercas en grados con radios en metros.

## Validación
- Simulación de entradas/salidas con resultado esperado.
- Latencia medida de extremo a extremo.
- Revisión de falsos positivos y negativos de las geocercas.

## Qué reportar al usuario
Arquitectura, fuentes y frecuencia, reglas de geocercas, alertas y su canal, latencia medida, retención y limitaciones.

## Herramientas
Base espacial con `spatial_db_*` / `postgis_conn_*` y funciones de proximidad (`ST_DWithin`, `ST_Contains`); mensajería ligera y tableros disponibles (`find_tool_for_task`).

## Fuentes
- [F1] MQTT (vigente). Protocolo de mensajería ligero de publicación-suscripción para IoT. https://mqtt.org/ — verificado: 2026-10-10 — tipo: estandar
- [F2] PostGIS (vigente). ST_DWithin / ST_Intersects: predicados espaciales con índice. https://postgis.net/docs/ST_Intersects.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F3] IETF (2016). RFC 7946: The GeoJSON Format. https://datatracker.ietf.org/doc/html/rfc7946 — verificado: 2026-10-10 — tipo: estandar
- [F4] OGC (vigente). SensorThings API: observaciones de sensores y dispositivos IoT. https://www.ogc.org/standards/sensorthings/ — verificado: 2026-10-10 — tipo: estandar
