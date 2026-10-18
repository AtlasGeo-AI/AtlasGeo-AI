---
name: terreno-caracterizacion-superficie
description: >
  Usar para derivar variables del relieve desde un modelo digital de elevación: pendiente, orientación (aspecto), sombreado
  (hillshade), curvaturas, rugosidad (TRI), índice de posición topográfica (TPI) y clases de relieve. Activar cuando el usuario
  mencione: pendiente, slope, aspecto, orientación de ladera, hillshade, sombreado, curvatura, rugosidad, TRI, TPI, relieve,
  geomorfología, mapa de pendientes, morfometría del terreno, MDE, MDT.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [terreno, geomorfologia]
---

# Caracterización del terreno (pendiente, aspecto, curvatura, rugosidad)

## Cuándo usar
- Obtener variables derivadas de un MDT para análisis de ladera, uso del suelo, hidrología, riesgos o visualización.
- Clasificar pendientes para aptitud agrícola, ingeniería o susceptibilidad.
- Para cuencas y red de drenaje: `hidrologia-dem-acondicionamiento-cuencas`; para amenazas: `riesgos-susceptibilidad-amenazas`.

## Antes de empezar
Necesitas: **MDT** (no MDS salvo que se pida la superficie con objetos), con **CRS proyectado en metros** (o altura y planimetría en la misma unidad), **resolución** adecuada a la escala, **NoData** definido y
**unidad de pendiente deseada** (grados o porcentaje). Pregunta: "¿pendiente en grados o en porcentaje?" y "¿para qué escala?". Si el MDT está en grados geográficos o con alturas en pies, **reproyecta/convierte primero** (`gis-crs-datums-proyecciones`).

## Flujo recomendado
1. **Verificar el MDT**: CRS, unidades horizontales y verticales, huecos y artefactos (rayas, picos).
2. **Rellenar huecos** pequeños de NoData con un método documentado antes de derivar [F1].
3. **Elegir la escala de análisis**: la resolución del MDT y el tamaño de ventana determinan qué rasgos se ven; derivar a una escala acorde con el fenómeno.
4. **Calcular la pendiente y el aspecto** con un algoritmo de vecindad 3×3 estándar (Horn o Zevenbergen-Thorne) [F2][F3].
5. **Calcular curvaturas** (perfil, plana) si se necesita convergencia/divergencia del flujo y estabilidad de laderas [F3][F4].
6. **Calcular rugosidad y posición** (TRI, TPI) con ventana explícita [F5].
7. **Clasificar** las pendientes en clases útiles al propósito y calcular áreas por clase en un CRS métrico.
8. **Verificar** con hillshade y con un perfil conocido.

## Parámetros y criterios
| Variable | Cálculo / interpretación | Fuente |
|---|---|---|
| Pendiente | Tasa máxima de cambio de elevación; grados (0–90) o porcentaje; el algoritmo Horn es el estándar en GDAL | [F1][F2] |
| Aspecto | Dirección de la máxima pendiente (0–360°, norte = 0); sin definir en terreno plano | [F1] |
| Hillshade | Iluminación simulada; por defecto azimut 315° y altitud solar 45° | [F1] |
| TRI (Riley) | Diferencia media absoluta con los 8 vecinos (rugosidad) | [F5] |
| TPI | Diferencia entre el píxel y la media de los vecinos: positivo = cresta, negativo = valle | [F5] |
| Curvatura | Segunda derivada de la superficie: convexa/cóncava | [F3][F4] |

La clasificación de pendiente depende del uso (agrícola, forestal, ingeniería): usa los **umbrales del propósito o de la norma local** que indique el usuario; los cortes genéricos (p. ej. 5°, 15°, 30°, 45°) son solo ilustrativos (criterio práctico).

## Reglas duras
- **Nunca** derives pendiente de un MDT en grados geográficos: sale errónea.
- **Nunca** mezcles unidades horizontales y verticales distintas (pies y metros) sin convertir.
- **No** interpretes pendientes de un MDT grueso como pendiente local de una ladera pequeña.
- **No** uses un MDS (copas, edificios) si el propósito es la pendiente del terreno.
- **Declara** el algoritmo, la ventana y la resolución usados.

## Errores frecuentes
- Pendientes de 89–90° generalizadas por CRS en grados.
- Hillshade gris uniforme en llanuras: aplicar exageración vertical.
- Aspectos "ruidosos" en zonas planas (indefinidos).
- Comparar derivadas de MDT con resoluciones diferentes.
- Artefactos de bandas del MDT (SRTM) amplificados en las derivadas.

## Validación
- Histogramas y rangos plausibles (pendiente entre 0 y 90°).
- Comparación visual con el hillshade y con un perfil medido.
- Clases de pendiente consistentes con el terreno conocido.

## Qué reportar al usuario
MDT (fuente, resolución, CRS), algoritmo, unidades, clases y su justificación, áreas por clase con CRS de cálculo, limitaciones de resolución y archivos de salida.

## Herramientas
Derivadas del terreno con las utilidades del motor disponible (GDAL `gdaldem` calcula pendiente, aspecto, hillshade, TRI y TPI [F1]); localiza con `find_tool_for_task`; el MDT de LiDAR se genera con `generate_dem`.

## Fuentes
- [F1] GDAL (vigente). gdaldem: hillshade, pendiente, aspecto, TRI, TPI y rugosidad; valores por defecto. https://gdal.org/en/stable/programs/gdaldem.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Horn, B. K. P. (1981). Hill shading and the reflectance map. Proceedings of the IEEE 69(1):14–47. https://doi.org/10.1109/PROC.1981.11918 — verificado: 2026-10-10 — tipo: paper
- [F3] Zevenbergen, L. W. y Thorne, C. R. (1987). Quantitative analysis of land surface topography. Earth Surface Processes and Landforms 12(1):47–56. https://doi.org/10.1002/esp.3290120107 — verificado: 2026-10-10 — tipo: paper
- [F4] Wilson, J. P. y Gallant, J. C. (eds.) (2000). Terrain Analysis: Principles and Applications. Wiley. https://www.wiley.com/en-us/Terrain+Analysis%3A+Principles+and+Applications-p-9780471321880 — verificado: 2026-10-10 — tipo: libro
- [F5] Riley, S. J., DeGloria, S. D. y Elliot, R. (1999). A terrain ruggedness index that quantifies topographic heterogeneity. Intermountain Journal of Sciences 5(1–4):23–27. https://download.osgeo.org/qgis/doc/reference-docs/Terrain_Ruggedness_Index.pdf — verificado: 2026-10-10 — tipo: paper
