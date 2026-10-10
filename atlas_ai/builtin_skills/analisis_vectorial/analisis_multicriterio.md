---
name: gis-analisis-multicriterio
description: >
  Usar para análisis de idoneidad o priorización con varios criterios espaciales: localizar el mejor sitio (planta, cultivo,
  relleno sanitario, reforestación), mapear aptitud o vulnerabilidad combinando capas con pesos (superposición ponderada, AHP,
  lógica difusa). Activar cuando el usuario mencione: idoneidad, aptitud, multicriterio, AHP, superposición ponderada, dónde
  ubicar, mejor sitio, priorizar zonas, ponderar criterios, restricciones.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [analisis-vectorial, decision]
---

# Análisis multicriterio (idoneidad y priorización)

## Cuándo usar
- Hay un objetivo de decisión ("¿dónde instalar…?") y varios factores que lo condicionan.
- Hay que justificar ponderaciones y mostrar la sensibilidad del resultado.
- Para amenazas naturales con datos de eventos, usa también `riesgos-susceptibilidad-amenazas`.

## Antes de empezar
Define con el usuario: **objetivo**, **lista de criterios** (factores continuos) y **restricciones** (exclusiones absolutas, p. ej. áreas protegidas, pendientes, cuerpos de agua), **sentido** de cada criterio
(a más valor, más idoneidad o menos), **pesos** (¿quién los asigna? experto, consenso), y **resolución**. Si el usuario no tiene pesos, propón un método transparente (comparación por pares) y deja que los confirme.

## Flujo recomendado
1. **Estructurar el problema**: objetivo → criterios → capas. Elimina criterios redundantes (correlacionados) para no contar dos veces lo mismo [F1].
2. **Aplicar restricciones booleanas** primero (máscara 0/1) [F1].
3. **Llevar cada criterio a una escala común** (0–1 o 1–10) con función lineal, por tramos o difusa; respetar el sentido (beneficio/coste) [F1][F3].
4. **Asignar pesos**: comparación por pares (AHP) con razón de consistencia, o pesos por consenso; los pesos suman 1 [F2].
5. **Agregar**: combinación lineal ponderada (suma de criterio × peso) × restricciones; otras reglas (OWA, difusa) si el usuario lo requiere [F1].
6. **Clasificar el resultado** en clases (baja a muy alta) con criterio explícito.
7. **Análisis de sensibilidad**: variar pesos (± unos puntos porcentuales) y ver cuánto cambia el mapa; reportar las zonas robustas [F1].
8. **Validar** con casos conocidos (sitios existentes que deberían salir idóneos).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Razón de consistencia en AHP | Menor a 0.10 se considera aceptable; si es mayor, revisar las comparaciones [F2] |
| Pesos | Suman 1 (o 100 %); documentar quién los asignó y cómo (criterio práctico) |
| Estandarización | Misma escala para todas las capas antes de ponderar [F1] |
| Restricciones | Se aplican como máscara, no como peso [F1] |
| Sensibilidad | Probar cambios de pesos y de funciones de transformación [F1] |

## Reglas duras
- **No** mezcles capas sin estandarizar (p. ej. metros con porcentaje).
- **No** uses criterios que el usuario no aprobó ni pesos arbitrarios sin declararlos.
- **No** presentes el resultado como "verdad": es **una** combinación de criterios y pesos; muestra la sensibilidad.
- **Alinea** todas las capas a la misma rejilla, extensión y CRS proyectado antes de combinar.

## Errores frecuentes
- Doble conteo (pendiente y orientación derivadas del mismo MDT sin justificación).
- Olvidar el sentido de un criterio (distancia a vías: ¿mejor cerca o lejos?).
- Resolución desigual entre capas que se "ajusta" sin criterio.
- Clasificar el resultado con cortes automáticos sin explicar.
- Pesos sin trazabilidad.

## Validación
- Los sitios conocidos como adecuados obtienen puntuaciones altas.
- La razón de consistencia está calculada y es aceptable.
- Un cambio razonable de pesos no altera por completo el mapa; si lo hace, reportar la inestabilidad.
- Las restricciones se cumplen: ninguna zona excluida aparece como idónea.

## Qué reportar al usuario
Criterios, funciones y pesos (tabla), restricciones, método de agregación, mapa de idoneidad y de sensibilidad, zonas robustas y supuestos.

## Herramientas
Álgebra de mapas y reclasificación (`raster-algebra-reclasificacion-zonales`) y alineación de rejillas (`raster-mosaico-recorte-remuestreo`); el cálculo de los pesos AHP puede hacerse en un script validado.

## Fuentes
- [F1] Malczewski, J. (2006). GIS-based multicriteria decision analysis: a survey of the literature. International Journal of Geographical Information Science 20(7):703–726. https://doi.org/10.1080/13658810600661508 — verificado: 2026-10-10 — tipo: paper
- [F2] Saaty, T. L. (1977). A scaling method for priorities in hierarchical structures. Journal of Mathematical Psychology 15(3):234–281. https://doi.org/10.1016/0022-2496(77)90033-5 — verificado: 2026-10-10 — tipo: paper
- [F3] Jiang, H. y Eastman, J. R. (2000). Application of fuzzy measures in multi-criteria evaluation in GIS. International Journal of Geographical Information Science 14(2):173–184. https://doi.org/10.1080/136588100240903 — verificado: 2026-10-10 — tipo: paper
