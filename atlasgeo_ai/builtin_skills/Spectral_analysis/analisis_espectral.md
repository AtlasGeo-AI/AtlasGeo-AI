---
name: teledeteccion-analisis-espectral
description: >
  Usar para el análisis espectral de imágenes multiespectrales o hiperespectrales: extraer y comparar firmas espectrales,
  elegir bandas e índices por su fundamento físico, reducir dimensionalidad (PCA, MNF), mapear por similitud espectral (SAM) y
  estimar fracciones de materiales con desmezcla espectral. Activar cuando el usuario mencione: firma espectral, espectro,
  análisis espectral, PCA, componentes principales, MNF, desmezcla, endmembers, fracciones, SAM, ángulo espectral, mineral,
  hiperespectral, separabilidad, qué banda usar, biblioteca espectral.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [teledeteccion, analisis-espectral, mineralogia]
---

# Análisis espectral: firmas, reducción de dimensiones y desmezcla

## Cuándo usar
- Entender **qué distingue espectralmente** a dos coberturas o materiales antes de clasificar.
- Reducir muchas bandas a pocas variables informativas.
- Mapear un material conocido (vegetación, mineral, suelo) por similitud con una firma de referencia.
- Estimar **fracciones subpíxel** (porcentaje de suelo, vegetación, sombra) en píxeles mezclados.
- Para clasificar el mapa completo: `ml-espacial-clasificacion-exactitud` o `ml-espacial-clasificacion-no-supervisada`.

## Antes de empezar
Necesitas: **imagen en reflectancia de superficie** (ver `teledeteccion-optica-preproceso-indices` y `teledeteccion-correccion-atmosferica-topografica`), **las bandas y su respuesta espectral**, **ubicaciones de los materiales
de interés** (puntos o polígonos puros) y, si se mapea con biblioteca, **qué biblioteca y a qué resolución**. Pregunta qué materiales importan; si el usuario no los conoce, propón extraer firmas de muestras y mostrar
sus curvas para decidir juntos. **No uses valores digitales sin calibrar para comparar con una biblioteca.**

## Flujo recomendado
1. **Verificar la calidad**: reflectancia de superficie, bandas con ruido o saturadas, nubes y sombras enmascaradas.
2. **Extraer firmas**: media y desviación estándar por banda sobre muestras puras (varios píxeles por material) [F1].
3. **Comparar visualmente** las curvas: ¿en qué bandas se separan? Esa es la zona espectral útil.
4. **Cuantificar separabilidad** entre clases con una medida estadística (distancia de Jeffries-Matusita u otra) [F2].
5. **Reducir dimensiones** si hay muchas bandas correlacionadas: PCA para multiespectral; MNF para hiperespectral con ruido [F2][F3].
6. **Elegir método de mapeo**: similitud (SAM) si se tiene una firma de referencia y se quiere insensibilidad a la iluminación; desmezcla si se quieren fracciones [F4][F5].
7. **Desmezcla**: definir endmembers (de la imagen o de biblioteca), resolver con restricciones (suma uno, no negatividad), revisar el error de reconstrucción por píxel [F5][F6].
8. **Validar** con datos de campo, imágenes de mayor resolución o muestras de referencia.

## Parámetros y criterios
| Técnica | Qué entrega | Cautelas |
|---|---|---|
| Firma espectral | Reflectancia media por banda y variabilidad | Mezcla de materiales dentro del píxel; el entorno cambia la firma [F1] |
| Jeffries-Matusita | Separabilidad entre 0 y 2; valores cercanos a 2 indican buena separabilidad [F2] | Asume distribución normal |
| PCA | Componentes ordenados por varianza; el primero suele ser el brillo [F2] | Los componentes cambian si se cambian las bandas o el área |
| MNF | Componentes ordenados por relación señal-ruido [F3] | Requiere estimar el ruido |
| SAM | Ángulo entre vector del píxel y de la referencia (radianes); menor ángulo, mayor similitud [F4] | Umbral de ángulo debe calibrarse; no distingue materiales con firmas proporcionales |
| Desmezcla lineal | Fracciones por endmember y error de reconstrucción [F5][F6] | El número de endmembers independientes está acotado por el de bandas [F6] |

**Sentido físico de las bandas**: la vegetación sana absorbe en el rojo y refleja fuerte en el infrarrojo cercano (borde rojo en la transición); el agua absorbe en el infrarrojo; el infrarrojo de onda corta es sensible
al contenido de agua y a la mineralogía [F1]. Los rasgos diagnósticos finos requieren **sensores hiperespectrales**: con bandas anchas solo se distinguen familias de materiales.

## Reglas duras
- **No** interpretes una firma de DN o de reflectancia TOA como firma del material.
- **No** compares con una biblioteca espectral sin **remuestrear la biblioteca a las bandas del sensor**.
- **No** uses más endmembers que la geometría permite ni endmembers que no estén presentes en la escena.
- **No** afirmes un mineral o material solo por la banda ancha de un sensor multiespectral; indica el nivel de certeza.
- Las fracciones de desmezcla deben **sumar aproximadamente uno** y no ser negativas; si no, repórtalo.

## Errores frecuentes
- Muestras "puras" que en realidad son mezcla (borde de parcela).
- Firmas de fechas o geometrías de iluminación distintas comparadas sin normalizar.
- PCA sobre una imagen con nubes: el primer componente es la nube.
- Umbral de SAM tomado de otro sensor o zona.
- Endmembers demasiado parecidos (colinealidad): fracciones inestables.

## Validación
- Las firmas medias tienen forma coherente con la literatura o con una medición de campo.
- El error de reconstrucción de la desmezcla es bajo y sin patrón espacial.
- Contra campo o imagen de alta resolución: error de fracción reportado (RMSE) o exactitud temática.
- Los componentes principales se interpretan (qué representan) y no son solo ruido.

## Qué reportar al usuario
Materiales analizados, firmas (gráfico), separabilidad entre ellos, técnica usada y por qué, resultados cartografiados con su incertidumbre y limitaciones del sensor.

## Herramientas
Análisis de componentes principales, SAM, desmezcla y extracción de firmas en el motor de análisis de imagen disponible (`find_tool_for_task`); alternativas en bibliotecas científicas abiertas [F7]. Si el proceso dejó una lección, guárdala con `log_execution` (`memory_note`).

## Fuentes
- [F1] Kokaly, R. F. et al. (2017). USGS Spectral Library Version 7. U.S. Geological Survey Data Series 1035. https://pubs.usgs.gov/publication/ds1035 — verificado: 2026-10-10 — tipo: doc-oficial
- [F2] Richards, J. A. y Jia, X. (2013). Remote Sensing Digital Image Analysis, 5.ª ed. Springer. https://doi.org/10.1007/978-3-642-30062-2 — verificado: 2026-10-10 — tipo: libro
- [F3] Green, A. A., Berman, M., Switzer, P. y Craig, M. D. (1988). A transformation for ordering multispectral data in terms of image quality with implications for noise removal. IEEE TGRS 26(1):65–74. https://doi.org/10.1109/36.3001 — verificado: 2026-10-10 — tipo: paper
- [F4] Kruse, F. A. et al. (1993). The Spectral Image Processing System (SIPS)—interactive visualization and analysis of imaging spectrometer data. Remote Sensing of Environment 44:145–163. https://doi.org/10.1016/0034-4257(93)90013-N — verificado: 2026-10-10 — tipo: paper
- [F5] Keshava, N. y Mustard, J. F. (2002). Spectral unmixing. IEEE Signal Processing Magazine 19(1):44–57. https://doi.org/10.1109/79.974727 — verificado: 2026-10-10 — tipo: paper
- [F6] Bioucas-Dias, J. M. et al. (2012). Hyperspectral unmixing overview: geometrical, statistical, and sparse regression-based approaches. IEEE JSTARS 5(2):354–379. https://doi.org/10.1109/JSTARS.2012.2194696 — verificado: 2026-10-10 — tipo: paper
- [F7] scikit-learn (vigente). Descomposición de señales en componentes (PCA y variantes). https://scikit-learn.org/stable/modules/decomposition.html — verificado: 2026-10-10 — tipo: doc-oficial
