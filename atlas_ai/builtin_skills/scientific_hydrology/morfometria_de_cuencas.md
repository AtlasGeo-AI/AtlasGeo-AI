---
name: hidrologia-morfometria-cuencas
description: >
  Usar para delimitar una cuenca hidrográfica desde un punto de salida y calcular sus parámetros morfométricos (área, perímetro,
  índices de forma, densidad de drenaje, orden de corrientes, pendiente, relieve, curva hipsométrica). Activar cuando el usuario
  mencione: delimitar cuenca, parteaguas, divisoria, subcuenca, microcuenca, área de drenaje, punto de salida, morfometría,
  coeficiente de compacidad, densidad de drenaje, orden de Strahler, curva hipsométrica, longitud del cauce principal.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [hidrologia, terreno]
---

# Delimitación y morfometría de cuencas

## Cuándo usar
- Obtener el polígono de la cuenca que drena a un punto y caracterizarla para estudios hidrológicos, ambientales o de ingeniería.
- Comparar cuencas por forma, relieve y drenaje.
- Para acondicionar el MDT y extraer la red: `hidrologia-dem-acondicionamiento-cuencas` (precede a este paso).

## Antes de empezar
Necesitas: **MDT** acondicionado (sin depresiones) o el flujo calculado, **punto de salida** (coordenadas con su CRS) y **umbral de acumulación** para la red. Confirma con el usuario **qué es el punto** (estación de aforo, bocatoma,
desembocadura): debe estar sobre el cauce; si cae fuera, **muévelo** al píxel de mayor acumulación cercano y avísalo. **No fijes** un tamaño de cuenca como "cuenca/subcuenca/microcuenca" por norma universal: las categorías por área
varían por país e institución; pregunta o declara la convención usada (criterio práctico).

## Flujo recomendado
1. **Preparar el MDT**: CRS proyectado en metros, sin depresiones (ver `hidrologia-dem-acondicionamiento-cuencas`).
2. **Calcular dirección y acumulación de flujo**.
3. **Ajustar el punto de salida** a la celda de alta acumulación y delimitar la cuenca aguas arriba.
4. **Extraer la red de drenaje** con el umbral de acumulación y asignar **orden de corriente** (Strahler) [F1].
5. **Calcular parámetros**: área, perímetro, longitud del cauce principal y de la cuenca, relieve (cota máxima − mínima), pendiente media, densidad de drenaje, índices de forma [F2][F3][F4].
6. **Curva hipsométrica**: distribución de área por elevación.
7. **Validar** el polígono con la hidrografía oficial, la ortofoto y la divisoria visible.
8. **Documentar** el MDT, el umbral y el punto de salida usados.

## Parámetros y criterios
| Parámetro | Fórmula | Interpretación | Fuente |
|---|---|---|---|
| Coeficiente de compacidad (Gravelius) | Kc = 0.282 · P / √A | Cercano a 1: forma circular (respuesta rápida); mayor: más alargada | [F4] |
| Factor de forma | Ff = A / L² | Valores bajos: cuencas alargadas, menor riesgo de crecidas simultáneas | [F2] |
| Relación de circularidad | Rc = 4π·A / P² | Cercano a 1: circular | [F4] |
| Relación de elongación | Re = 2·√(A/π) / L | Menor valor, más alargada | [F4] |
| Densidad de drenaje | Dd = ΣL_corrientes / A | Mayor: red más densa, suelos poco permeables o más escorrentía | [F2] |
| Razón de bifurcación | Rb = N_u / N_(u+1) | Típicamente entre 3 y 5 en cuencas sin control geológico fuerte | [F1] |
| Relación de relieve | Rh = H / L_b | Relieve respecto a la longitud de la cuenca | [F4] |

Con A el área, P el perímetro, L la longitud de la cuenca, H el relieve y N_u el número de segmentos de orden u.

## Reglas duras
- **Nunca** delimites en grados ni con un MDT sin acondicionar.
- **Nunca** reportes parámetros sin indicar la **resolución del MDT** y el **umbral de acumulación**.
- **Nunca** clasifiques una cuenca como "microcuenca/subcuenca" sin declarar el criterio aplicado.
- **Verifica** el punto de salida: una cuenca diminuta o cuadrada casi siempre es un punto fuera del cauce.
- Si la cuenca es transfronteriza o excede el MDT, **avisa**: está truncada.

## Errores frecuentes
- Punto de salida mal posicionado: cuenca fragmento.
- Umbral de acumulación demasiado alto o bajo: red incompleta o con arroyos espurios.
- Longitud del cauce principal medida en línea recta.
- Perímetro calculado en grados.
- Área incompleta por MDT recortado justo en la divisoria.

## Validación
- Polígono coherente con la divisoria visible y con curvas de nivel.
- Área comparada con una cuenca oficial o con el área de aporte aguas arriba de una estación.
- Red derivada coincide con la hidrografía de referencia.
- Parámetros recalculados con otro umbral muestran variaciones razonables.

## Qué reportar al usuario
Punto de salida (original y ajustado), MDT, umbral, área y perímetro con unidades, parámetros morfométricos con interpretación, orden de la red, curva hipsométrica y capas de salida.

## Herramientas
Delimitación con herramientas hidrológicas del motor disponible (`find_tool_for_task`, `search_geoprocessing_tools`); estadísticas de elevación por polígono con `raster-algebra-reclasificacion-zonales`; ver también `hidrologia-dem-acondicionamiento-cuencas`.

## Fuentes
- [F1] Strahler, A. N. (1957). Quantitative analysis of watershed geomorphology. Transactions of the American Geophysical Union 38(6):913–920. https://doi.org/10.1029/TR038i006p00913 — verificado: 2026-10-10 — tipo: paper
- [F2] Horton, R. E. (1945). Erosional development of streams and their drainage basins; hydrophysical approach to quantitative morphology. Geological Society of America Bulletin 56(3):275–370. https://doi.org/10.1130/0016-7606(1945)56[275:EDOSAT]2.0.CO;2 — verificado: 2026-10-10 — tipo: paper
- [F3] Lindsay, J. B. (vigente). Hydrological & terrain analysis with WhiteboxTools: acumulación, red y cuencas. https://jblindsay.github.io/wbt_book/ — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Schumm, S. A. (1956). Evolution of drainage systems and slopes in badlands at Perth Amboy, New Jersey. Geological Society of America Bulletin 67(5):597–646. https://doi.org/10.1130/0016-7606(1956)67[597:EODSAS]2.0.CO;2 — verificado: 2026-10-10 — tipo: paper
