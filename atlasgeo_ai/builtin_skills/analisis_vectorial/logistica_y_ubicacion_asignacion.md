---
name: gis-logistica-ubicacion-asignacion
description: >
  Usar para optimización en redes y logística: rutas de varios destinos y vehículos (VRP, problema del viajante) con ventanas de
  tiempo, restricciones de giro y capacidad; ubicación-asignación de instalaciones (p-mediana, cobertura máxima) y modelado de
  redes de servicios (agua, energía, gas, telecomunicaciones). Activar cuando el usuario mencione: optimizar rutas, flota,
  reparto, VRP, viajante, dónde ubicar instalaciones, ubicación-asignación, cobertura, p-mediana, red de agua, red eléctrica,
  trazado de red, ventanas de tiempo.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, redes, logistica]
---

# Logística, ubicación-asignación y redes de servicios

## Cuándo usar
- Planificar rutas para varios vehículos/destinos con restricciones (capacidad, horarios, giros).
- Decidir **dónde ubicar** k instalaciones para minimizar distancia o maximizar cobertura de la demanda.
- Modelar una red de servicios con sentido de flujo y trazar aguas arriba/abajo.
- Para una ruta simple o áreas de servicio: `gis-proximidad-y-redes`.

## Antes de empezar
Necesitas: **red** conectada con costes (distancia o tiempo), sentido y restricciones; **orígenes/depósitos y demanda** (ubicación y cantidad); **flota** (número, capacidad, jornada); **ventanas de tiempo**;
**objetivo** (minimizar distancia, tiempo, número de vehículos o maximizar cobertura) y **número de instalaciones** a ubicar. Si el usuario no define el objetivo, **pregúntalo**: cambia por completo la solución.
Si faltan datos de demanda, **no inventes**: propón un proxy (población, comercios) y márcalo como supuesto.

## Flujo recomendado
1. **Formular** el problema: tipo (VRP, p-mediana, cobertura máxima, flujo en red), variables, restricciones y función objetivo [F1][F2].
2. **Preparar la red** y la matriz de costes origen-destino (`gis-proximidad-y-redes`); revisar conectividad y sentidos.
3. **Preparar demanda y candidatos**: ubicaciones candidatas de instalaciones con atributos y capacidad.
4. **Resolver** con un solver adecuado (heurístico para problemas grandes; exacto si es pequeño) y fijar un tiempo límite [F3].
5. **Revisar factibilidad**: todas las restricciones se cumplen; demanda no asignada y vehículos sin usar reportados.
6. **Análisis de sensibilidad**: variar el número de instalaciones, la flota o la demanda.
7. **Visualizar y reportar**: rutas, asignaciones, indicadores (distancia total, tiempo, cobertura).
8. **Redes de servicios**: validar topología (conexiones, sentido de flujo, fuentes y sumideros) y trazar aguas arriba/abajo.

## Parámetros y criterios
| Problema | Formulación | Fuente |
|---|---|---|
| Rutas de vehículos con capacidad (VRP) | Generaliza el problema del viajante; en general se resuelve con heurísticas | [F1][F3] |
| Ubicación de k instalaciones minimizando distancia | p-mediana | [F2] |
| Máxima demanda cubierta dentro de un radio | Cobertura máxima | [F4] |
| Impedancias | Tiempo o distancia por tramo; giros y sentidos como restricciones | [F1] |

## Reglas duras
- **Nunca** presentes una solución heurística como "óptima" sin decirlo.
- **Nunca** inventes demanda ni capacidades; márcalas como supuestos.
- **No** ignores restricciones reales (sentidos, giros, ventanas) sin avisar.
- **Siempre** reporta qué demanda quedó sin atender.
- Una solución depende de la **calidad de la red**: declara fuente y fecha.

## Errores frecuentes
- Red desconectada: destinos "inalcanzables" que en realidad están mal modelados.
- Distancias euclidianas usadas como reales.
- Velocidad única para toda la red.
- Candidatos de ubicación demasiado pocos o sesgados.
- Demanda agregada en centroides que oculta la variación interna.

## Validación
- Todas las restricciones se cumplen en la solución (comprobación automática).
- Rutas inspeccionadas en mapa (sin cruces absurdos).
- Comparación con una línea base simple (por ejemplo, asignación al más cercano).

## Qué reportar al usuario
Formulación, datos y supuestos, método y tiempo de resolución, indicadores, mapa de rutas/asignaciones, demanda no atendida y sensibilidad.

## Herramientas
Ruteo y redes con extensiones de base de datos espacial o bibliotecas de optimización (`find_tool_for_task`); solvers de rutas disponibles [F3]. Reporta los parámetros usados; si dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Toth, P. y Vigo, D. (eds.) (2014). Vehicle Routing: Problems, Methods, and Applications, 2.ª ed. SIAM. https://doi.org/10.1137/1.9781611973594 — verificado: 2026-10-10 — tipo: libro
- [F2] Hakimi, S. L. (1964). Optimum locations of switching centers and the absolute centers and medians of a graph. Operations Research 12(3):450–459. https://doi.org/10.1287/opre.12.3.450 — verificado: 2026-10-10 — tipo: paper
- [F3] Google (vigente). OR-Tools: guía de enrutamiento de vehículos. https://developers.google.com/optimization/routing — verificado: 2026-10-10 — tipo: doc-oficial
- [F4] Church, R. y ReVelle, C. (1974). The maximal covering location problem. Papers of the Regional Science Association 32:101–118. https://doi.org/10.1007/BF01942293 — verificado: 2026-10-10 — tipo: paper
