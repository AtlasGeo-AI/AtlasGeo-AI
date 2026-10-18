---
name: cartografia-diseno-de-mapas
description: >
  Usar para diseñar y exportar mapas temáticos legibles y correctos: elegir tipo de mapa (coroplético, símbolos
  proporcionales, rampas), clasificar datos, escoger colores accesibles, componer el layout (título, leyenda, escala, norte,
  fuente) y exportar. Activar cuando el usuario mencione: mapa, cartografía, simbología, leyenda, escala gráfica, coroplético,
  clasificación de datos, paleta de colores, layout, exportar PDF, lámina, mapa para imprimir o para un informe.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [cartografia, comunicacion]
---

# Diseño cartográfico y exportación de mapas

## Cuándo usar
- Producir mapas para informe, presentación, impresión o publicación.
- Elegir simbología, clasificación y colores para una variable.
- Para publicar servicios web usa `cartografia-publicacion-servicios-ogc`.

## Antes de empezar
Define: **mensaje** del mapa (una idea principal), **público** (técnico, general, decisores), **medio** (pantalla, A4/A3, póster; en color o blanco y negro), **escala y área**, y **datos** a representar
con su tipo (cantidades absolutas, tasas, categorías). Si el usuario no indica el medio, **pregunta**: cambia tamaños de letra, líneas y colores.

## Flujo recomendado
1. **Asociar variable y representación**: cantidades absolutas → símbolos proporcionales; tasas o densidades → coropleta; categorías → colores cualitativos; superficies continuas → rampas/sombreado.
2. **Normalizar** antes de colorear polígonos de tamaño desigual (tasas, densidades), no conteos brutos [F1].
3. **Clasificar los datos** con un método explícito (cuantiles, intervalos iguales, rupturas naturales) y 4–7 clases como regla práctica; probar más de una y elegir la que cuente mejor la historia [F2].
4. **Elegir la paleta** acorde con el tipo: secuencial (ordenado), divergente (con punto medio significativo), cualitativa (categorías); comprobar contraste y daltonismo [F1][F3].
5. **Componer el layout**: título que dice qué y cuándo, mapa principal, leyenda con unidades, escala gráfica, indicación de norte si no es obvio, CRS y proyección, fuente, fecha y autor.
6. **Jerarquizar**: lo importante en primer plano; base discreta; etiquetas legibles sin solapes.
7. **Exportar** a la resolución/formato del medio (vectorial PDF para imprimir; PNG a resolución adecuada para pantalla); revisar a tamaño real.
8. **Revisar** con una persona que no conozca el tema.

## Parámetros y criterios
| Decisión | Criterio |
|---|---|
| Número de clases | Entre 4 y 7 en coropletas (criterio práctico); menos para impresión en blanco y negro |
| Método de clasificación | Cuantiles: cada clase con igual número de entidades; intervalos iguales: comparabilidad; rupturas naturales: agrupaciones reales [F2] |
| Paleta | Secuencial para magnitud, divergente con centro significativo, cualitativa para categorías; evitar arcoíris como rampa continua [F1][F3] |
| Proyección | Área equivalente si se comparan áreas; conforme si importan los ángulos; nunca Mercator web para comparar superficies |
| Escala gráfica | Siempre en unidades métricas del CRS apropiado; la escala numérica solo si se imprime a tamaño fijo |

## Reglas duras
- **No** uses colores sin leyenda ni unidades.
- **No** mapees conteos brutos por polígonos desiguales como si fueran intensidad.
- **No** uses rojo-verde como única diferencia (daltonismo) ni paletas arcoíris para datos ordenados [F3].
- **No** omitas fuente, fecha y CRS en mapas técnicos.
- **No** recortes la leyenda ni la escala al exportar.

## Errores frecuentes
- Clases con cortes arbitrarios que producen una "historia" falsa.
- Demasiadas capas y etiquetas: el mapa no comunica.
- Colores con poco contraste al imprimir en blanco y negro.
- Mapas de áreas comparadas en una proyección que distorsiona la superficie.
- Texto ilegible a tamaño real.

## Validación
- El mensaje principal se entiende en 5 segundos.
- La leyenda incluye todas las capas visibles y sus unidades.
- Prueba en escala de grises y con simulación de daltonismo.
- A tamaño impreso, las letras más pequeñas son legibles (criterio práctico: ≥ 6–7 pt).

## Qué reportar al usuario
Archivo(s) exportado(s) con formato y tamaño, método de clasificación y paleta elegidos, supuestos de normalización y advertencias de interpretación.

## Herramientas
Simbología y layouts con las herramientas nativas de composición cartográfica del motor disponible (`find_tool_for_task`); paletas de referencia: ColorBrewer [F1].

## Fuentes
- [F1] Harrower, M. y Brewer, C. A. (2003). ColorBrewer.org: An online tool for selecting colour schemes for maps. The Cartographic Journal 40(1):27–37. https://doi.org/10.1179/000870403235002042 — verificado: 2026-10-10 — tipo: paper
- [F2] Brewer, C. A. y Pickle, L. (2002). Evaluation of methods for classifying epidemiological data on choropleth maps in series. Annals of the Association of American Geographers 92(4):662–681. https://doi.org/10.1111/1467-8306.00310 — verificado: 2026-10-10 — tipo: paper
- [F3] Crameri, F., Shephard, G. E. y Heron, P. J. (2020). The misuse of colour in science communication. Nature Communications 11:5444. https://doi.org/10.1038/s41467-020-19160-7 — verificado: 2026-10-10 — tipo: paper
