# PDAL — Procesamiento de Nubes de Puntos LAS/LAZ

**Fecha:** 2026-08-16
**Fuente:** Sesión de trabajo en workspace (simulación)
**Tags:** #pdal #lidar #nubes-de-puntos #gis #aprendizaje

---

## ¿Qué es PDAL?

PDAL (Point Data Abstraction Library) es una librería C/C++ open source para traducir y procesar nubes de puntos. Se describe comúnmente como el "GDAL de las nubes de puntos": así como GDAL maneja datos raster y vectoriales, PDAL maneja point clouds.

No se limita a LiDAR, aunque su origen y foco principal sí provienen de ese campo.

---

## Concepto central: Pipelines

PDAL opera mediante **pipelines**: cadenas de etapas (stages) donde cada una encapsula una operación específica. Se declaran en **JSON** de forma declarativa.

Ejemplo de pipeline simple:
```
LAS Reader → Reproyección → PostgreSQL Writer
```

Esto permite reusar componentes, separar responsabilidades y componer operaciones sin escribir programas monolíticos.

---

## Formatos principales

- **LAS / LAZ** — versiones 1.1 a 1.4
- LAZ es la versión comprimida de LAS
- Ambos soportados por los readers de PDAL

### Clasificación estándar de puntos LAS

Cada punto tiene un código de clasificación:

| Clase | Descripción |
|-------|-------------|
| 2 | Suelo desnudo (bare ground) |
| 3-5 | Vegetación (baja, media, alta) |
| 6 | Edificios |
| 7 | Ruido / outliers |

Esto permite filtrar la nube por tipo de objeto de interés.

---

## Operaciones comunes

- Subsampling (reducción de densidad)
- Limpieza de ruido y outliers
- Tiling (dividir en teselas)
- Clipping (recorte por área)
- Filtrado por dimensión
- Colorización con imagen ráster
- Reproyección de CRS
- Conversión de formatos (ej. LAS → LAZ)

---

## Comandos útiles

```bash
# Inspeccionar metadata de un archivo
pdal info archivo.las

# Convertir LAS a LAZ comprimido
pdal_wrench translate --input=data.las --output=data.laz

# Reproyectar CRS
pdal_wrench translate --input=data.las --output=reproyectado.las --transform-crs=EPSG:32718
```

`pdal info` retorna: bounding box (bbox), CRS/SRS, estadísticas por dimensión (media, mín, máx, desv. estándar, varianza), conteo de puntos.

---

## Parámetro `scale` al escribir LAS/LAZ

Las coordenadas se almacenan internamente como enteros de 8 bytes. El parámetro `scale` define la precisión numérica al escribir. **Omitirlo causa pérdida de precisión.**

---

## Herramienta companion: pdal_wrench

- Útil para paralelización
- Eficiente con formatos **COPC**, **EPT**, y **VPC** (Virtual Point Cloud)
- Un solo archivo LAS/LAZ **no se paraleliza** por ahora

---

## Bindings Python

PDAL tiene bindings Python y puede usarse en Jupyter notebooks, lo cual lo integra bien con flujos de análisis geoespacial.

---

## QA y análisis de densidad 3D

```
filters.radialdensity + filters.voxelgrid
```
Permite calcular densidad de puntos por metro cúbico (puntos/m³). Útil para control de calidad de nubes de puntos.

---

## Relación con el stack actual

| Herramienta | Rol |
|-------------|-----|
| PDAL | Procesamiento y transformación de nubes de puntos LAS/LAZ |
| QGIS | Visualización y análisis vectorial/raster resultante |
| Atlas-AI | Orquestación del flujo de trabajo |
