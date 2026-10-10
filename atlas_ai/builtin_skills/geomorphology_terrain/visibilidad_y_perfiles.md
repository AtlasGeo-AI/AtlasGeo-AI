---
name: terreno-visibilidad-perfiles
description: >
  Usar para análisis de visibilidad y secciones del terreno: cuenca visual (viewshed) desde uno o varios puntos, línea de
  visión entre dos puntos, visibilidad acumulada, perfiles topográficos y exageración vertical. Activar cuando el usuario
  mencione: cuenca visual, visibilidad, viewshed, línea de vista, intervisibilidad, impacto visual, torre, antena, mirador,
  perfil topográfico, sección transversal, perfil de elevación.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [terreno, visibilidad]
---

# Visibilidad y perfiles topográficos

## Cuándo usar
- Saber qué zonas se ven desde un punto (torre, mirador, instalación) o si dos puntos tienen línea de visión.
- Medir el impacto visual de una infraestructura.
- Trazar perfiles de elevación a lo largo de una línea (carretera, tubería, cauce, falla).

## Antes de empezar
Necesitas: **superficie** (MDS si se quieren incluir árboles y edificios; MDT si solo el terreno) en CRS proyectado, **posición del observador** y **altura del observador** (p. ej. 1.75 m es el valor por defecto de algunos
programas para una persona) y **altura del objetivo**, **distancia máxima** de interés y **resolución**. Si el usuario no da alturas, **pregunta** (una persona, un vehículo y una torre dan visibilidades muy distintas) [F1].

## Flujo recomendado
1. **Elegir la superficie**: MDS si hay obstáculos relevantes (bosque, edificios); MDT si no; declara la elección.
2. **Definir parámetros**: altura del observador y del objetivo, distancia máxima, ángulos de visión si aplica [F1].
3. **Considerar curvatura terrestre y refracción** a distancias largas; usa el coeficiente de refracción estándar del método [F1].
4. **Calcular la cuenca visual** (binaria o con ángulo vertical) y, para varios observadores, la **visibilidad acumulada**.
5. **Para línea de visión entre dos puntos**: muestrear el perfil entre ambos con intervalo menor o igual que el tamaño de celda y comparar con la recta de visión.
6. **Perfiles**: muestrear la superficie a lo largo de la línea con intervalo explícito, anotar la **exageración vertical** y las unidades.
7. **Verificar** con una foto o un recorrido en zonas conocidas.

## Parámetros y criterios
| Parámetro | Criterio |
|---|---|
| Altura del observador | Valor por defecto del método (1.75 m en `r.viewshed`) para una persona de pie; ajustar a la realidad (torre, vehículo) [F1] |
| Altura del objetivo | 0 por defecto; usar la altura real del objeto a ver [F1] |
| Coeficiente de refracción | 0.14286 por defecto en el método estándar de GRASS [F1] |
| Distancia máxima | Definir según el propósito; sin límite, la cuenca visual puede ser enorme y poco informativa |
| Superficie | MDS para visibilidad con obstáculos; MDT para visibilidad de terreno [F2] |

## Reglas duras
- **No** calcules visibilidad sobre un MDT si la vegetación o edificios bloquean la vista y el usuario pide visibilidad real; usa MDS o avisa de la limitación.
- **No** uses un MDT de resolución gruesa para pocas decenas de metros.
- **No** presentes un perfil sin indicar la exageración vertical.
- **No** olvides declarar alturas del observador y objetivo.

## Errores frecuentes
- Observador a nivel del suelo cuando es una torre.
- Cuenca visual en un MDT de 30 m sobre un entorno urbano: no ve edificios.
- Perfil con intervalo de muestreo mayor que el detalle del terreno (pierde crestas).
- Mezclar MDT de una fecha con construcciones nuevas.

## Validación
- Comprobación en campo o con fotografía de al menos un punto visible y uno no visible.
- Coherencia con el relieve (las cuencas visuales siguen crestas y valles).
- Si hay varias alturas de observador, la visibilidad aumenta con la altura.

## Qué reportar al usuario
Superficie usada, alturas, distancia máxima y refracción, área visible (km² o ha con CRS de cálculo), porcentaje del área de estudio visible, limitaciones (MDT vs MDS, resolución) y capas de salida.

## Herramientas
Visibilidad y perfiles con el motor de análisis de terreno disponible (`find_tool_for_task`); las derivadas de terreno se calculan con utilidades estándar [F3]; MDS/MDT del LiDAR con `generate_dem` (`surface="dsm"` o `"dtm"`).

## Fuentes
- [F1] GRASS GIS (vigente). r.viewshed: parámetros, alturas por defecto y coeficiente de refracción. https://grass.osgeo.org/grass-stable/manuals/r.viewshed.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Wilson, J. P. y Gallant, J. C. (eds.) (2000). Terrain Analysis: Principles and Applications. Wiley. https://www.wiley.com/en-us/Terrain+Analysis%3A+Principles+and+Applications-p-9780471321880 — verificado: 2026-10-10 — tipo: libro
- [F3] GDAL (vigente). gdaldem: derivadas del terreno usadas junto con perfiles. https://gdal.org/en/stable/programs/gdaldem.html — verificado: 2026-10-10 — tipo: doc-oficial
