# ==============================================================================
# SCRIPT_ID: lidar_mcp_server
# DESCRIPTION: Servidor MCP de nubes de puntos LiDAR (LAS/LAZ): expone las tools (inspección, clasificación, filtrado,
#   recorte, vista previa y rasters MDT/DSM/CHM). La lógica vive en los subpaquetes core/, points/, classify/ y raster/.
# INPUTS: {"path/input_path": "str ruta a archivo .las/.laz", "output_path": "str ruta de salida"}
# OUTPUTS: {"dict": "estadísticas/resultado por tool (ver docstrings)"}
# DEPENDENCIES: [mcp, extra `lidar` (laspy, xgboost), pdal (opcional)]
# EPSG_TARGET: dynamic (se lee del header LAS)
# ==============================================================================
"""Servidor MCP de LiDAR (nubes de puntos LAS/LAZ).

Sin PDAL todas las tools funcionan con heurísticas propias (laspy + numpy/scipy); con PDAL, `classify_ground` usa
filtros reales (SMRF/PMF/CSF) y `generate_dem` una malla TIN. Esos filtros no son streamables: PDAL también carga la
nube en RAM, así que las nubes grandes se procesan por zonas (clasificación) o por teselas (rasters). Si falta una
dependencia, el servidor arranca igual y cada tool devuelve un error accionable.
"""

from __future__ import annotations

import asyncio
from typing import Any

from atlasgeo_ai.builtin_mcps.lidar.classify.ground import _classify_ground_impl
from atlasgeo_ai.builtin_mcps.lidar.classify import ml
from atlasgeo_ai.builtin_mcps.lidar.classify.noise_veg import _classify_noise_impl, _classify_vegetation_impl
from atlasgeo_ai.builtin_mcps.lidar.points.edit import _clip_points_impl, _filter_points_impl
from atlasgeo_ai.builtin_mcps.lidar.points.info import _las_info_impl, _las_preview_impl, _point_density_impl
from atlasgeo_ai.builtin_mcps.lidar.raster.chm import _canopy_height_impl
from atlasgeo_ai.builtin_mcps.lidar.raster.dem import _generate_dem_impl
from atlasgeo_ai.builtin_mcps.server_kit import AtlasGeoFastMCP

mcp = AtlasGeoFastMCP("lidar", "LiDAR-Server")


@mcp.tool()
async def las_info(path: str) -> dict[str, Any]:
    """Inspecciona un archivo LAS/LAZ y devuelve sus metadatos principales.

    Úsala como primer paso antes de cualquier otra operación LiDAR: confirma
    que el archivo es legible y expone el número de puntos, el histograma de
    clases presentes (ASPRS), el bounding box 3D, el EPSG/CRS declarado en el
    header (si existe) y el formato de punto (point format id).
    """
    return await asyncio.to_thread(_las_info_impl, path)


@mcp.tool()
async def classify_ground(
    input_path: str,
    output_path: str,
    cell_size: float = 1.0,
    height_threshold: float = 0.5,
    engine: str = "auto",
    pdal_method: str = "smrf",
    pdal_slope: float = 0.15,
    pdal_window: float = 18.0,
    pdal_threshold: float = 0.5,
    pdal_scalar: float = 1.25,
    allow_geographic: bool = False,
) -> dict[str, Any]:
    """Clasifica puntos de suelo (clase 2 ASPRS) eligiendo automáticamente el
    mejor motor disponible.

    - Si PDAL está instalado (`engine="auto"` o `"pdal"`), usa un filtro REAL
      de PDAL: `filters.smrf` (Simple Morphological Filter, por defecto),
      `filters.pmf` (`pdal_method="pmf"`) o `filters.csf` (`pdal_method="csf"`,
      Cloth Simulation: `cell_size` = resolución de la tela, `pdal_threshold`)
      — mucho más robusto ante outliers aislados y pendientes pronunciadas
      que la heurística propia. Parámetros del filtro: `pdal_slope` (m/m),
      `pdal_window` (m, ventana máxima), `pdal_threshold` (m) y `pdal_scalar`
      (solo SMRF); `cell_size` es la celda de la grilla morfológica.
    - Las distancias/celdas están en unidades del CRS: con una nube en grados
      (CRS geográfico) devuelve error salvo `allow_geographic=True`.
    - Si PDAL NO está instalado, degrada a una heurística simple de grilla +
      umbral local (`cell_size`/`height_threshold`): para cada celda toma la
      elevación mínima y marca como suelo lo que está a menos de
      `height_threshold` metros por encima. ADVERTENCIA: esto NO es un
      SMRF/PMF completo y puede fallar en pendientes pronunciadas, vegetación
      muy densa u outliers aislados clasificados erróneamente como suelo.
    - Para nubes muy grandes (> `PDAL_THRESHOLD_POINTS`, por defecto 5M
      puntos) solo se AVISA (`engine_note`): ni PDAL (smrf/pmf/csf no son
      streamables) ni laspy evitan cargar la nube en RAM; usa zonas/teselas.
    - `engine="pdal"`/`"laspy"` fuerza el motor (error claro si PDAL no está
      instalado y se fuerza `"pdal"`).

    El resultado indica qué motor se usó en `"method"` (`"PDAL filters.smrf"`,
    `"PDAL filters.pmf"` o `"heuristica_grilla_umbral_local"`) y, si aplica,
    un `"engine_note"` explicando por qué. Escribe el resultado en
    `output_path` (LAS/LAZ), nunca sobrescribe `input_path`.
    """
    return await asyncio.to_thread(
        _classify_ground_impl,
        input_path,
        output_path,
        cell_size,
        height_threshold,
        engine,
        pdal_method,
        pdal_slope,
        pdal_window,
        pdal_threshold,
        pdal_scalar,
        allow_geographic,
    )


@mcp.tool()
async def point_density(path: str, cell_size: float = 1.0, allow_geographic: bool = False) -> dict[str, Any]:
    """Calcula la densidad de puntos (puntos/m²) en una grilla sobre la nube LiDAR.

    Divide el área en celdas de `cell_size` metros de lado, cuenta los puntos
    por celda y devuelve estadísticas (mínimo, máximo, media y desviación) de
    puntos por m². Útil para detectar huecos de cobertura antes de generar un
    DEM o clasificar el suelo. Requiere CRS proyectado en metros (con grados
    devuelve error salvo `allow_geographic=True`).
    """
    return await asyncio.to_thread(_point_density_impl, path, cell_size, allow_geographic)


@mcp.tool()
async def generate_dem(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    surface: str = "dtm",
) -> dict[str, Any]:
    """Genera un GeoTIFF (DTM o DSM) a partir de una nube de puntos LAS/LAZ.

    `surface="dtm"` usa solo los puntos clasificados como suelo (clase 2 —
    corre `classify_ground` antes si el archivo aún no está clasificado). Con PDAL es una malla TIN: los huecos sin suelo
    (vegetación densa, edificios) se rellenan con una superficie suave y lo que queda fuera de la cobertura del vuelo
    queda sin dato; sin PDAL, promedio por celda. `surface="dsm"` usa todos los puntos y toma la elevación máxima por
    celda (superficie superior: dosel/techos). Usa una resolución al menos igual a la separación de los puntos de suelo
    (`ground_spacing_m` en la respuesta): más fina deja facetas.
    Requiere `laspy` y `rasterio`; si falta `rasterio` degrada con un mensaje
    claro.
    """
    return await asyncio.to_thread(_generate_dem_impl, input_path, output_path, resolution, surface)


@mcp.tool()
async def filter_points(
    input_path: str,
    output_path: str,
    keep_classifications: list[int] | None = None,
    remove_classifications: list[int] | None = None,
    min_z: float | None = None,
    max_z: float | None = None,
    statistical_outlier_removal: bool = False,
    sor_k: int = 8,
    sor_std_ratio: float = 2.0,
) -> dict[str, Any]:
    """Elimina/filtra puntos no deseados de una nube LAS/LAZ y guarda el resultado.

    Combina varios criterios opcionales (se aplican todos en cascada, AND
    lógico) y NUNCA sobrescribe `input_path`: siempre escribe un archivo LAS
    nuevo en `output_path`.

    - `keep_classifications`: conserva SOLO puntos con esas clases ASPRS (ej.
      `[2]` para quedarte con el suelo tras `classify_ground`).
    - `remove_classifications`: elimina esas clases y conserva el resto (no
      la combines con `keep_classifications`: son mutuamente excluyentes).
    - `min_z`/`max_z`: filtra por rango de elevación (mismas unidades que el
      LAS, normalmente metros).
    - `statistical_outlier_removal`: filtro de outliers estadístico (SOR).
      Para cada punto (entre los que sobreviven los filtros anteriores)
      calcula la distancia media a sus `sor_k` vecinos 3D más cercanos y
      descarta los puntos cuya distancia media exceda
      `media + sor_std_ratio * desviación_estándar` de esa distribución
      (kNN exacto en RAM: hasta `MAX_KNN_POINTS` puntos).

    Devuelve conteos de puntos totales/conservados/eliminados y, cuando es
    posible, cuántos puntos no cumplió cada criterio individualmente.
    """
    return await asyncio.to_thread(
        _filter_points_impl,
        input_path,
        output_path,
        keep_classifications,
        remove_classifications,
        min_z,
        max_z,
        statistical_outlier_removal,
        sor_k,
        sor_std_ratio,
    )


@mcp.tool()
async def las_preview(path: str, max_points: int = 30000) -> dict[str, Any]:
    """Genera una muestra ligera de una nube LAS/LAZ para visualizarla: hasta `max_points` puntos [x_norm, y_norm, clasificación, z_norm]
    con X/Y/Z normalizados a [0,1], más el histograma de clases presentes. Si la
    nube tiene más de `max_points` puntos, se submuestrea aleatoriamente.
    """
    return await asyncio.to_thread(_las_preview_impl, path, max_points)


@mcp.tool()
async def canopy_height_model(
    input_path: str,
    output_path: str,
    resolution: float = 1.0,
    max_height: float = 120.0,
    vegetation_threshold: float = 2.0,
) -> dict[str, Any]:
    """Genera el modelo de altura del dosel (CHM = DSM - DTM) como GeoTIFF sobre una
    grilla común, más estadísticas: altura máxima/media y % de cobertura vegetal
    (celdas >= `vegetation_threshold` m). Requiere una nube con suelo clasificado
    (corre classify_ground antes). Los huecos del DTM se rellenan con vecinas.
    """
    return await asyncio.to_thread(
        _canopy_height_impl, input_path, output_path, resolution, max_height, vegetation_threshold
    )


@mcp.tool()
async def clip_points(input_path: str, output_path: str, bbox: list[float]) -> dict[str, Any]:
    """Recorta una nube LAS/LAZ por rectángulo `bbox=[minx, miny, maxx, maxy]` (en el CRS
    de la nube) y escribe un LAS nuevo (nunca sobrescribe el original)."""
    return await asyncio.to_thread(_clip_points_impl, input_path, output_path, bbox)


@mcp.tool()
async def classify_noise(input_path: str, output_path: str, mean_k: int = 8, multiplier: float = 3.0) -> dict[str, Any]:
    """Clasifica como ruido (clase 7) los puntos aislados (outliers estadísticos). Usa PDAL si está; si no, scipy."""
    return await asyncio.to_thread(_classify_noise_impl, input_path, output_path, mean_k, multiplier)


@mcp.tool()
async def classify_vegetation(
    input_path: str, output_path: str, low: float = 0.5, high: float = 2.0, cell_size: float = 1.0
) -> dict[str, Any]:
    """Clasifica vegetación baja (3), media (4) y alta (5) por altura sobre el suelo. Requiere suelo (clase 2):
    ejecuta antes classify_ground. `low`/`high` son los umbrales en metros."""
    return await asyncio.to_thread(_classify_vegetation_impl, input_path, output_path, low, high, cell_size)


@mcp.tool()
async def classify_ml(
    input_path: str, output_path: str, model: str = "auto", min_building_height: float = 2.5,
    save_model: str = "", only_unclassified: bool = False,
) -> dict[str, Any]:
    """Clasifica la nube con machine learning SIN calibrar umbrales: suelo (2), vegetación baja/media/alta (3/4/5),
    edificios (6) y ruido (7/18). `model="auto"` (default) aprende de la propia nube (auto-entrenamiento con puntos
    seguros); o el nombre de un modelo guardado (`train_lidar_model` / `save_model`). Devuelve conteo por clase,
    parámetros estimados, validación y confianza. Requiere scikit-learn + scipy."""
    return await asyncio.to_thread(
        lambda: ml.classify_ml(input_path, output_path, model, min_building_height=min_building_height,
                                        save_model=save_model, only_unclassified=only_unclassified)
    )


@mcp.tool()
async def train_lidar_model(training_paths: list[str], name: str, add: bool = True) -> dict[str, Any]:
    """Entrena un modelo de clasificación con nubes YA clasificadas (etiquetas ASPRS reales, p.ej. las oficiales de la
    zona). Se guarda en ~/.atlasgeo/biblioteca/modelos/lidar y se aplica con classify_ml(model=name) a otras hojas. Con `add=True`
    (defecto) y un `name` existente, el modelo ACUMULA: suma las nubes nuevas a lo que ya aprendió; `add=False` lo
    reemplaza desde cero."""
    return await asyncio.to_thread(lambda: ml.train_model(training_paths, name, add=add))


@mcp.tool()
async def list_lidar_models() -> dict[str, Any]:
    """Lista los modelos de clasificación LiDAR guardados (nombre, clases, F1)."""
    err = ml.deps_error()
    return {"error": err} if err else {"models": await asyncio.to_thread(ml.list_models)}


if __name__ == "__main__":
    mcp.run(transport="stdio")
