---
name: lidar-filtrado-suelo-calidad
description: >
  Usar para clasificar el suelo de una nube LiDAR (.las/.laz), elegir y ajustar el algoritmo (SMRF, PMF, CSF, ML),
  limpiar ruido, y comprobar la calidad vertical antes de generar MDT/MDS/CHM. Activar cuando el usuario mencione:
  filtrado de suelo, clasificación del terreno, SMRF, PMF, CSF, outliers, ruido, densidad de puntos, calidad LiDAR,
  RMSEz, QL1, QL2, puntos de control, MDT con huecos o escalones.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [lidar, calidad, terreno]
---

# LiDAR: filtrado de suelo y control de calidad

## Cuándo usar
- Cualquier producto de terreno (MDT, curvas, pendiente, hidrología) o de dosel (CHM) parte de **suelo bien clasificado**:
  si el suelo está mal, todo lo derivado hereda el error.
- Antes de entregar un MDT: para decidir si la nube cumple el nivel de calidad que pide el proyecto.
- Cuando el MDT sale con "mesetas" donde hubo edificios, o con hoyos bajo vegetación.

## Antes de empezar
Necesitas: **la nube** (.las/.laz) con su **CRS horizontal y vertical** y unidades, **el objetivo** (MDT para curvas, hidrología, ingeniería, o CHM), **la exactitud exigida** (nivel de calidad o tolerancia
en metros), **tipo de terreno y cobertura** (llano, montaña, bosque denso, urbano) y, si existen, **puntos de control** independientes. Si el usuario no sabe el CRS vertical (elipsoidal u ortométrico),
**pregúntalo o repórtalo como incertidumbre**; no lo adivines. Si no hay puntos de control, **dilo**: la calidad solo será visual, no cuantitativa.

## Flujo recomendado
1. **Inspeccionar** (`las_info`): CRS horizontal **y vertical**, número de puntos, clases presentes, rango de Z. Sin CRS no se
   continúa: se pregunta al usuario.
2. **Normalizar unidades**: X, Y, Z en metros (reproyectar si el CRS es geográfico) [F6].
3. **Reiniciar clases previas** si la clasificación original es dudosa (poner todo en 0) [F6].
4. **Quitar ruido** antes del suelo: primero outliers bajos/altos, porque un punto aislado bajo el terreno hunde la superficie [F6][F10].
5. **Clasificar suelo** con el algoritmo adecuado (tabla siguiente) y **solo retornos que llegan al suelo** (`last`/`only`) en
   zonas con vegetación [F6].
6. **Revisar** hillshade del MDT y 2–3 perfiles transversales antes de aceptar.
7. **Medir calidad** contra puntos de control independientes (sección Validación).
8. **Generar productos** (MDT/MDS/CHM) y registrar el job para trazabilidad.

## Elegir el algoritmo
| Situación | Algoritmo | Por qué |
|---|---|---|
| Terreno variado, uso general | **SMRF** | Variante simple y rápida del filtro morfológico de Pingel et al.; en PDAL se ofrece como alternativa al PMF, no como reemplazo [F3][F4][F6] |
| Terreno suave, resultados comparables a trabajos clásicos | **PMF** | Filtro morfológico progresivo de Zhang et al. (2003), con ventanas crecientes [F7] |
| Pocas ganas de ajustar parámetros, terreno con pendiente | **CSF** | Simula una tela que cae sobre el terreno invertido; pocos parámetros [F8][F9] |
| Nubes grandes, mezcla de suelo/edificio/vegetación, hay una nube de referencia clasificada | **ML** (AtlasGeo) | Aprende de etiquetas propias; requiere una nube de entrenamiento coherente |

Regla de decisión: empezar con **SMRF por defecto**, revisar el MDT; si hay pendientes fuertes con errores, probar **CSF con
post-procesado de pendiente**; si hay muchos edificios grandes, aumentar la ventana máxima en lugar de cambiar de algoritmo [F6].

## Parámetros y criterios
**SMRF** (`filters.smrf` de PDAL) [F4]

| Parámetro | Valor por defecto | Efecto |
|---|---|---|
| `cell` | 1.0 [F4] | Tamaño de celda de la rejilla morfológica |
| `slope` | 0.15 [F4] | Pendiente tolerada del terreno (subida/avance) |
| `scalar` | 1.25 [F4] | Escalar de elevación |
| `threshold` | 0.5 [F4] | Umbral de elevación sobre la superficie |
| `window` | 18.0 [F4] | Ventana máxima: debe ser mayor que el objeto no-terreno más grande |

Ejemplo de ajuste del tutorial de PDAL: `slope` 0.2, `window` 16, `threshold` 0.45, `scalar` 1.2 [F6].

**PMF** (`filters.pmf`) [F7]

| Parámetro | Valor por defecto | Efecto |
|---|---|---|
| `cell_size` | 1 [F7] | Celda de las operaciones morfológicas |
| `slope` | 1.0 [F7] | Multiplicador del umbral de altura (1.0 equivale a 45°) |
| `initial_distance` | 0.15 [F7] | Tolerancia de ruido en Z |
| `max_distance` | 2.5 [F7] | Techo del umbral de altura |
| `max_window_size` | 33 [F7] | Mayor ventana morfológica |

**CSF** (`filters.csf`) [F8]; en el plugin de CloudCompare el máximo de iteraciones es 500 y el umbral de clasificación 0.5 [F5]

| Parámetro | Valor por defecto | Efecto |
|---|---|---|
| `resolution` | 1.0 [F8] | Separación de la rejilla de la tela |
| `rigidness` | 3 [F8] | Rigidez de la tela |
| `threshold` | 0.5 [F8] | Distancia tela–punto para considerar suelo |
| `iterations` | 500 [F8] | Máximo de pasos de simulación |
| `smooth` | true [F8] | Post-procesado de pendiente (recomendado en pendientes fuertes [F5]) |

**Ruido** (`filters.outlier`, clase 7) [F10]

| Método | Valores por defecto |
|---|---|
| estadístico | `mean_k` 8, `multiplier` 2.0 [F10] |
| radio | `radius` 1.0, `min_k` 2 [F10] |

**Nivel de calidad USGS (Lidar Base Specification 2025 rev. A)** [F1]

| Nivel | Densidad nominal agregada | RMSEz en terreno no vegetado |
|---|---|---|
| QL0 | ≥ 8.0 pts/m² [F1] | ≤ 0.050 m [F1] |
| QL1 | ≥ 8.0 pts/m² [F1] | ≤ 0.100 m [F1] |
| QL2 | ≥ 2.0 pts/m² [F1] | ≤ 0.100 m [F1] |
| QL3 | ≥ 0.5 pts/m² [F1] | ≤ 0.200 m [F1] |

Reglas de exactitud posicional (ASPRS, Edición 2 Versión 2, 2024): mínimo de 30 puntos de control para evaluar un producto y máximo de
120 en proyectos grandes; ya no se exige aprobar/reprobar la exactitud vertical en vegetación (VVA) para LiDAR [F2].

## Reglas duras
- **Nunca** generes un MDT sin haber quitado el ruido y revisado el suelo (hillshade + perfiles).
- **Nunca** sobrescribas la nube original: toda clasificación va a un archivo nuevo.
- **Nunca** declares un nivel de calidad sin puntos de control independientes ni sin indicar cuántos usaste.
- **No** uses valores por defecto sin revisar el resultado: son un punto de partida.
- Si la herramienta cayó a una heurística en vez del algoritmo completo, **dilo** al usuario.

## Errores frecuentes
- **Ventana menor que el edificio más grande**: el filtro lo toma como terreno y el MDT queda con meseta. Aumentar `window`/`max_window_size` [F6].
- **Ruido sin quitar**: un punto bajo aislado arrastra la superficie de suelo hacia abajo; quitar outliers antes [F6][F10].
- **Usar todos los retornos bajo vegetación densa**: los retornos intermedios y primeros no son suelo; restringir a `last`/`only` [F6].
- **Confundir CRS horizontal con vertical**: la altura puede ser elipsoidal u ortométrica; sin dato, no mezclar con puntos de control.
- **Pendientes fuertes con CSF sin post-procesado**: la tela queda por encima del terreno y comete error [F5].
- **Densidad insuficiente para la resolución pedida**: una celda de producto más fina que el espaciado de puntos solo interpola.

## Validación
1. **Visual**: hillshade del MDT y perfiles; buscar mesetas (edificios) y hoyos (ruido) antes que métricas.
2. **Cuantitativa**: RMSEz del MDT contra ≥ 30 puntos de control independientes y comparar con el nivel exigido [F1][F2].
3. **Densidad**: mapa de densidad y revisión de huecos antes de generar el MDT (`point_density`).
4. **Registro**: parámetros usados, versión del algoritmo y resultados quedan en el job y en el cerebro.

## Qué reportar al usuario
Algoritmo y parámetros usados, porcentaje de puntos clasificados como suelo, densidad de suelo, RMSEz contra puntos de control (con su número), nivel de calidad alcanzado, zonas problemáticas (edificios, vegetación densa) y rutas de salida.

## Herramientas
| Paso | Herramienta de AtlasGeo (LiDAR) |
|---|---|
| Inspección | `las_info`, `las_preview` |
| Ruido | `classify_noise` (por defecto `mean_k` 8, `multiplier` 3.0 en AtlasGeo) |
| Suelo | `classify_ground` (usa PDAL SMRF/PMF si está disponible; si cae a heurística, decirlo) |
| ML | `train_lidar_model`, `list_lidar_models`, `classify_ml` |
| Densidad | `point_density` |
| Productos | `generate_dem`, `canopy_height_model`, `clip_points` |
| Flujo por zonas en WebUI | calibrar en una zona representativa y luego clasificar el resto |

## Fuentes
- [F1] USGS (2025). Lidar Base Specification 2025 rev. A — Tablas de niveles de calidad. https://www.usgs.gov/ngp-standards-and-specifications/lidar-base-specification-tables — verificado: 2026-10-10 — tipo: estandar
- [F2] ASPRS (2024). Positional Accuracy Standards for Digital Geospatial Data, Edition 2, Version 2: resumen de cambios (anuncio del 28-06-2024). https://amerisurv.com/2024/06/28/asprs-positional-accuracy-standards-for-digital-geospatial-data-2024-announced/ — verificado: 2026-10-10 — tipo: guia
- [F3] Pingel, T. J., Clarke, K. C. y McBride, W. A. (2013). An improved simple morphological filter for the terrain classification of airborne LIDAR data. ISPRS J. Photogramm. Remote Sens. 77:21–30 (referencia citada por PDAL). https://pdal.io/stages/filters.smrf.html — verificado: 2026-10-10 — tipo: paper
- [F4] PDAL (vigente). filters.smrf — opciones y valores por defecto. https://pdal.io/stages/filters.smrf.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F5] CloudCompare (vigente). Plugin CSF — parámetros y escenas. https://cloudcompare.org/doc/wiki/index.php/CSF_(plugin) — verificado: 2026-10-10 — tipo: doc-oficial
- [F6] PDAL (vigente). Tutorial de filtros de suelo (ground filters). https://pdal.io/en/stable/tutorial/ground-filters.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F7] PDAL (vigente). filters.pmf — opciones y valores por defecto (referencia: Zhang et al., 2003, IEEE TGRS 41(4):872–882). https://pdal.io/en/stable/stages/filters.pmf.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F8] PDAL (vigente). filters.csf — opciones y valores por defecto. https://pdal.io/en/stable/stages/filters.csf.html — verificado: 2026-10-10 — tipo: doc-oficial
- [F9] Zhang, W. et al. (2016). An Easy-to-Use Airborne LiDAR Data Filtering Method Based on Cloth Simulation. Remote Sensing 8(6):501. https://doi.org/10.3390/rs8060501 — verificado: 2026-10-10 — tipo: paper
- [F10] PDAL (vigente). filters.outlier — métodos y valores por defecto. https://pdal.io/en/stable/stages/filters.outlier.html — verificado: 2026-10-10 — tipo: doc-oficial
