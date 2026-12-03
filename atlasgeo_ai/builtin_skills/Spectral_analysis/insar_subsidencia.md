---
name: teledeteccion-insar-subsidencia
description: >
  Usar para interferometría SAR (InSAR) y monitoreo de deformación del terreno: subsidencia, deslizamientos lentos, actividad
  volcánica y sísmica, con interferogramas, series temporales (PS-InSAR, SBAS), coherencia y validación. Activar cuando el
  usuario mencione: InSAR, interferometría, subsidencia, deformación del terreno, hundimiento, desplazamiento milimétrico,
  PS-InSAR, SBAS, coherencia, fase, velocidad de desplazamiento, Sentinel-1 interferometría.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, radar, deformacion]
---

# InSAR: deformación del terreno

## Cuándo usar
- Medir desplazamientos del terreno (subsidencia por extracción de agua o minería, laderas inestables, volcanes, fallas).
- Obtener velocidades de movimiento y series temporales sobre áreas amplias.
- Para agua e inundaciones con amplitud: `sar-sentinel1-preproceso-inundaciones`.

## Antes de empezar
Necesitas: **pila de imágenes SAR complejas (SLC)** de la misma órbita y geometría, **periodo** y **frecuencia**, **MDT** para quitar la fase topográfica, **zona** (urbana/rocosa con buena coherencia o vegetada
con poca) y **punto de referencia estable**. Pregunta qué movimiento se espera y su magnitud: InSAR mide **solo la componente en la línea de visión** del radar. Si el área es muy vegetada, **avisa** de que la coherencia será baja.

## Flujo recomendado
1. **Seleccionar la pila**: misma órbita relativa y modo, con suficientes adquisiciones y línea base espacial/temporal razonable.
2. **Coregistrar** las imágenes con precisión subpíxel.
3. **Generar interferogramas** y mapas de **coherencia**; descartar pares con baja coherencia.
4. **Quitar la fase topográfica** con un MDT y **desenrollar** la fase.
5. **Elegir técnica** de serie temporal: dispersores persistentes (PS) en zonas urbanas/rocosas o líneas de base cortas (SBAS) en áreas distribuidas [F1][F2][F3].
6. **Estimar y corregir** efectos atmosféricos y errores orbitales; fijar la referencia estable.
7. **Convertir** la deformación en línea de visión a vertical/este-oeste si hay geometrías ascendente y descendente.
8. **Validar** con nivelación, GNSS o piezómetros; reportar incertidumbre.

## Parámetros y criterios
| Técnica | Cuándo | Cautela |
|---|---|---|
| PS-InSAR | Zonas con muchos dispersores estables (urbano, roca) | Pocos puntos en zonas vegetadas [F1][F4] |
| SBAS | Áreas distribuidas, series con líneas de base pequeñas | Sensible a la coherencia y al desenrollado [F2] |
| Componente medida | Línea de visión del radar | Combinar órbitas ascendente y descendente para descomponer [F5] |
| Exactitud | Milimétrica a centimétrica en condiciones favorables | Depende de coherencia, atmósfera y referencia (criterio práctico) |

## Reglas duras
- **Nunca** declares precisión milimétrica sin validación independiente y sin condiciones favorables.
- **Nunca** interpretes un movimiento en línea de visión como "vertical" sin aclararlo.
- **No** analices zonas de coherencia baja como si fueran fiables.
- **Siempre** fija y declara el punto de referencia.
- **Informa** efectos atmosféricos y de desenrollado como fuentes de error.

## Errores frecuentes
- Referencia elegida en una zona que también se mueve.
- Artefactos atmosféricos interpretados como deformación.
- Errores de desenrollado en áreas de movimiento rápido.
- Mezclar geometrías de adquisición distintas.

## Validación
- Comparación con GNSS/nivelación en puntos de control.
- Coherencia y número de puntos válidos reportados por zona.
- Consistencia entre órbitas ascendente y descendente.

## Qué reportar al usuario
Imágenes y periodo, técnica, referencia, velocidades y series con incertidumbre, zonas sin datos fiables, geometría y validación.

## Herramientas
Procesamiento InSAR con herramientas especializadas del motor disponible (`find_tool_for_task`); obtención de imágenes con `search_stac` y `download_assets`; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Ferretti, A., Prati, C. y Rocca, F. (2001). Permanent scatterers in SAR interferometry. IEEE TGRS 39(1):8–20. https://doi.org/10.1109/36.898661 — verificado: 2026-10-10 — tipo: paper
- [F2] Berardino, P., Fornaro, G., Lanari, R. y Sansosti, E. (2002). A new algorithm for surface deformation monitoring based on small baseline differential SAR interferograms. IEEE TGRS 40(11):2375–2383. https://doi.org/10.1109/TGRS.2002.803792 — verificado: 2026-10-10 — tipo: paper
- [F3] Hanssen, R. F. (2001). Radar Interferometry: Data Interpretation and Error Analysis. Kluwer/Springer. https://doi.org/10.1007/0-306-47633-9 — verificado: 2026-10-10 — tipo: libro
- [F4] Crosetto, M. et al. (2016). Persistent scatterer interferometry: A review. ISPRS Journal of Photogrammetry and Remote Sensing 115:78–89. https://doi.org/10.1016/j.isprsjprs.2015.10.011 — verificado: 2026-10-10 — tipo: paper
- [F5] Torres, R. et al. (2012). GMES Sentinel-1 mission. Remote Sensing of Environment 120:9–24. https://doi.org/10.1016/j.rse.2011.05.028 — verificado: 2026-10-10 — tipo: paper
