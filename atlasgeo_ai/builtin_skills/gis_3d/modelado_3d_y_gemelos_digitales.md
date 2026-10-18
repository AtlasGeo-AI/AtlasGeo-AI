---
name: gis-gemelos-digitales
description: >
  Usar para GIS en 3D y gemelos digitales: modelos urbanos 3D (edificios extruidos, LOD), escenas web 3D, simulación de sombras
  y radiación solar, integración BIM-GIS (IFC) y publicación de modelos. Activar cuando el usuario mencione: 3D, gemelo
  digital, modelo urbano, extruir edificios, CityGML, IFC, BIM, sombras, radiación solar, potencial fotovoltaico, escena 3D,
  malla 3D, 3D Tiles, nivel de detalle.
version: 2.0
actualizado: 2026-10-10
revisar_antes: 2027-04-10
confianza: media
areas: [gis-3d, urbano, interoperabilidad]
---

# GIS 3D y gemelos digitales

## Cuándo usar
- Construir o consumir modelos 3D de ciudad/infraestructura y usarlos en análisis (sombras, visibilidad, energía solar).
- Integrar modelos BIM (IFC) en un contexto geográfico.
- Preparar escenas 3D para visores web.
- Para volúmenes y diferencias de superficie: `terreno-volumenes-diferencias-mdt`; para visibilidad en terreno: `terreno-visibilidad-perfiles`.

## Antes de empezar
Define: **objetivo** (visualizar, analizar sombras/energía, planificar), **nivel de detalle** requerido (LOD), **fuentes** (huellas de edificios con alturas, nube LiDAR, malla fotogramétrica, modelos IFC), **CRS horizontal y vertical** y
**área**. Si el usuario no tiene alturas de edificios, **no las inventes**: extráelas del MDS−MDT (`lidar-terreno-dosel`) o de atributos oficiales, o declara un valor genérico como supuesto.

## Flujo recomendado
1. **Reunir y alinear** las fuentes en un CRS común con referencia vertical declarada (`gis-crs-datums-proyecciones`).
2. **Elegir el LOD** y el formato: CityGML para semántica urbana; 3D Tiles para streaming web; IFC para BIM [F1][F2].
3. **Generar geometrías**: extrusión de huellas con altura (LOD bajo), mallas fotogramétricas o modelos detallados.
4. **Georreferenciar BIM**: ubicar el modelo IFC con su punto base y CRS; validar escala y unidades.
5. **Análisis solar/sombras**: definir fecha y hora o periodo, superficie y modelo de radiación; reportar supuestos de cielo y albedo [F3].
6. **Optimizar** para visualización (simplificar, teselar) sin perder atributos esenciales.
7. **Validar** con medidas conocidas (altura de un edificio, sombra a una hora).

## Parámetros y criterios
| Elemento | Criterio |
|---|---|
| Intercambio semántico urbano | CityGML (niveles de detalle LOD) [F1] |
| Streaming de grandes escenas | 3D Tiles [F2] |
| Aplicaciones típicas de modelos 3D urbanos | Energía solar, simulación de ruido, visibilidad, planificación [F4] |
| Radiación solar | Modelo con efectos de terreno y sombras; requiere fecha, latitud y superficie [F3] |

## Reglas duras
- **Nunca** inventes alturas ni LOD; declara la fuente.
- **Nunca** mezcles referencias verticales sin convertirlas.
- **No** presentes sombras o energía sin fecha/hora y supuestos.
- **No** publiques modelos con datos sensibles (infraestructura crítica) sin autorización.

## Errores frecuentes
- Modelo IFC sin georreferencia correcta (flotando o con escala errónea).
- Extrusiones con alturas del terreno en lugar de la altura del edificio.
- Sombras calculadas sobre MDT que ignora edificios.
- Archivos pesados sin simplificación.

## Validación
- Altura y huella de casos conocidos coinciden.
- Sombra simulada en una hora conocida coincide con ortofoto o fotografía.
- Atributos preservados tras la conversión.

## Qué reportar al usuario
Fuentes y LOD, CRS, método y supuestos de sombras/radiación, resultados con unidades, formato de entrega y limitaciones.

## Herramientas
Herramientas de escena 3D y conversión disponibles (`find_tool_for_task`); MDS/MDT con `generate_dem`; publicación en `cartografia-publicacion-servicios-ogc`.

## Fuentes
- [F1] OGC (vigente). CityGML: modelo de datos para ciudades 3D. https://www.ogc.org/standards/citygml/ — verificado: 2026-10-10 — tipo: estandar
- [F2] OGC (vigente). 3D Tiles: streaming de contenido 3D geoespacial. https://www.ogc.org/standards/3DTiles/ — verificado: 2026-10-10 — tipo: estandar
- [F3] Šúri, M. y Hofierka, J. (2004). A new GIS-based solar radiation model and its application to photovoltaic assessments. Transactions in GIS 8(2):175–190. https://doi.org/10.1111/j.1467-9671.2004.00174.x — verificado: 2026-10-10 — tipo: paper
- [F4] Biljecki, F., Stoter, J., Ledoux, H., Zlatanova, S. y Çöltekin, A. (2015). Applications of 3D city models: State of the art review. ISPRS International Journal of Geo-Information 4(4):2842–2889. https://doi.org/10.3390/ijgi4042842 — verificado: 2026-10-10 — tipo: paper
