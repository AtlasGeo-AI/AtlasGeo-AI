---
name: gis-gnss-y-datos-de-campo
description: >
  Usar para planificar y validar la captura de datos de campo con GNSS: tipos de solución (autónoma, diferencial, RTK, PPK),
  precisión esperable, altura elipsoidal vs ortométrica, marcos y épocas, puntos de control y protocolo de campo. Activar
  cuando el usuario mencione: GPS, GNSS, RTK, PPK, base, estación de referencia, precisión del GPS, puntos de control, toma de
  datos en campo, levantamiento, geoide, altura ortométrica, track, waypoint.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-fundamentos, geodesia, campo]
---

# GNSS y datos de campo

## Cuándo usar
- Antes de salir a campo: elegir equipo y método según la exactitud necesaria.
- Después: interpretar la calidad de las coordenadas y alturas capturadas y decidir si sirven (p. ej. como GCP o como puntos de chequeo).
- Para integrar los datos con otras capas: `gis-crs-datums-proyecciones`.

## Antes de empezar
Define: **exactitud necesaria** (métrica para inventario, centimétrica para GCP o ingeniería), **equipo disponible** (teléfono, receptor de mano, receptor geodésico con RTK/PPK), **acceso a una red de referencia o base**,
**condiciones del sitio** (cielo abierto, dosel, cañón urbano) y **marco de referencia** del resultado (país/época). Si el usuario usa un teléfono y necesita precisión centimétrica, **aclara que no es posible** con ese método.

## Flujo recomendado
1. **Elegir el método** según la exactitud (tabla): autónomo, diferencial, RTK en tiempo real o PPK posprocesado [F1][F2].
2. **Planificar** la sesión: ventana con buena geometría satelital, máscara de elevación, evitar obstrucciones y multitrayecto.
3. **Registrar metadatos** en campo: método, altura de antena, hora, tipo de solución (fija/flotante), número de satélites, PDOP.
4. **Ocupar** cada punto el tiempo suficiente y repetir en momentos distintos puntos críticos (control).
5. **Posprocesar** si corresponde (PPK) con la base apropiada, y revisar el informe de calidad.
6. **Convertir alturas** si se necesita ortométrica: H = h − N, con N la ondulación del geoide del modelo oficial [F3].
7. **Transformar al marco** del proyecto (época y marco) y comprobar con puntos de control conocidos [F2].
8. **Descartar o marcar** puntos con solución flotante o geometría pobre cuando la tolerancia es estricta.

## Parámetros y criterios
| Método | Exactitud típica horizontal | Notas |
|---|---|---|
| Autónomo (teléfono/receptor de mano) | Del orden de metros [F1] | Depende del cielo abierto y del receptor |
| Diferencial/SBAS | Sub-métrica a métrica [F1] | Mejora con correcciones |
| RTK/PPK con solución fija | Centimétrica [F1][F2] | Requiere base o red y buena geometría |
| Altura | La altura GNSS es **elipsoidal** (h); la ortométrica H = h − N [F3] | Declarar siempre cuál se reporta |

Los valores de exactitud dependen del equipo, del tiempo de ocupación y del entorno; la especificación del fabricante y el informe de calidad son la referencia (criterio práctico).

## Reglas duras
- **Nunca** declares exactitud centimétrica sin solución fija y control independiente.
- **Nunca** mezcles alturas elipsoidales y ortométricas.
- **Nunca** uses puntos de baja calidad como GCP sin marcarlos y justificar.
- **No** ignores la época y el marco de referencia en trabajos de precisión (las placas se desplazan).
- **Registra** altura de antena y tipo de solución; sin ellos el dato no es auditable.

## Errores frecuentes
- Antena sin altura medida o mal registrada.
- Multitrayecto cerca de edificios o vegetación densa.
- Datum local confundido con WGS 84/ITRF (desplazamientos de metros).
- Promediar posiciones de calidad distinta sin ponderar.
- Usar puntos del mismo conjunto para ajustar y para validar.

## Validación
- Puntos de control conocidos reocupados: diferencias dentro de tolerancia.
- Informe de calidad del posproceso (solución fija, RMS).
- Coherencia con ortofoto o cartografía de referencia.

## Qué reportar al usuario
Método y equipo, solución y calidad lograda, marco y época, tipo de altura, número de puntos válidos y descartados, y limitaciones.

## Herramientas
Los puntos de campo se importan y transforman con `gis-formatos-y-conversion-de-datos` y `gis-crs-datums-proyecciones`; como GCP en `fotogrametria-procesamiento`; como puntos de chequeo en `lidar-filtrado-suelo-calidad`.

## Fuentes
- [F1] Hofmann-Wellenhof, B., Lichtenegger, H. y Wasle, E. (2008). GNSS — Global Navigation Satellite Systems: GPS, GLONASS, Galileo and more. Springer. https://doi.org/10.1007/978-3-211-73017-1 — verificado: 2026-10-10 — tipo: libro
- [F2] Teunissen, P. J. G. y Montenbruck, O. (eds.) (2017). Springer Handbook of Global Navigation Satellite Systems. Springer. https://doi.org/10.1007/978-3-319-42928-1 — verificado: 2026-10-10 — tipo: libro
- [F3] NOAA National Geodetic Survey (vigente). Geoid models: relación entre alturas elipsoidales y ortométricas (h = H + N). https://www.ngs.noaa.gov/GEOID/ — verificado: 2026-10-10 — tipo: doc-oficial
