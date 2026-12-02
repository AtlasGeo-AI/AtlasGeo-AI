# ==============================================================================
# SCRIPT_ID: raster_preview
# DESCRIPTION: Vista previa de un raster local para un mapa web: lo lee REDUCIDO al tamano de pantalla (usa las
#   piramides si las tiene), lo reproyecta a Web Mercator y lo colorea con una simbologia simple (una banda con
#   paleta y min/max, o RGB con tres bandas). Devuelve un PNG en memoria y su extension en WGS84: no escribe nada y
#   la memoria no depende del tamano del archivo. `sample` da el valor de cada banda en un punto (inspector).
# INPUTS: {"path": "str ruta del raster", "bands": "list[int] 1 (paleta) o 3 (RGB)", "vmin": "float|None",
#          "vmax": "float|None", "palette": "str nombre de PALETTES", "max_side": "int pixeles del lado mayor"}
# OUTPUTS: {"image": "str data:image/png;base64", "bounds": "[[sur, oeste], [norte, este]]", "band_count": "int",
#           "bands": "list[int]", "vmin": "float", "vmax": "float", "palette": "str"}
# DEPENDENCIES: [rasterio, numpy, PIL]
# EPSG_TARGET: 3857 (imagen) / 4326 (extension)
# ==============================================================================

from __future__ import annotations

import base64
import io
from pathlib import Path
from typing import Any

RASTER_EXTS = (".tif", ".tiff", ".img", ".vrt", ".jp2", ".asc")
MAX_SIDE = 1600                 # lado mayor de la imagen: acota la memoria (~10 MB por banda en float32)
STRETCH_PERCENTILES = (2, 98)   # min/max automaticos: recorta los extremos para que se vea el contraste
WEB_CRS = "EPSG:3857"           # el mapa web estira la imagen en Mercator: reproyectar ahi la deja exacta

# Paletas por tramos (de menor a mayor valor). Nombres neutros: sirven para cualquier variable continua.
PALETTES: dict[str, list[str]] = {
    "gris": ["#000000", "#ffffff"],
    "vegetacion": ["#a50026", "#f46d43", "#fee08b", "#a6d96a", "#1a9850", "#004529"],
    "agua": ["#f7fbff", "#9ecae1", "#4292c6", "#08519c", "#08306b"],
    "terreno": ["#1a9641", "#a6d96a", "#ffffbf", "#fdae61", "#8c510a", "#ffffff"],
    "calor": ["#000004", "#51127c", "#b73779", "#fc8961", "#fcfdbf"],
    "divergente": ["#2166ac", "#92c5de", "#f7f7f7", "#f4a582", "#b2182b"],
}
DEFAULT_PALETTE = "gris"


class PreviewError(RuntimeError):
    """El raster no se pudo mostrar (el mensaje va al usuario)."""


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def _lut(palette: str) -> Any:
    """Tabla de 256 colores interpolada entre los tramos de la paleta."""
    import numpy as np

    stops = [_hex(c) for c in PALETTES.get(palette) or PALETTES[DEFAULT_PALETTE]]
    xs = np.linspace(0, 255, len(stops))
    idx = np.arange(256)
    return np.stack([np.interp(idx, xs, [s[i] for s in stops]) for i in range(3)], axis=1).astype("uint8")


def _stretch(data: Any, vmin: float, vmax: float) -> Any:
    """Valores -> 0..255 entre vmin y vmax."""
    import numpy as np

    span = (vmax - vmin) or 1.0
    return (np.clip((data - vmin) / span, 0, 1) * 255).astype("uint8")


def _auto_range(data: Any, valid: Any) -> tuple[float, float]:
    import numpy as np

    values = data[valid]
    if not values.size:
        return 0.0, 1.0
    lo, hi = np.percentile(values, STRETCH_PERCENTILES)
    if lo == hi:
        lo, hi = float(values.min()), float(values.max())
    return float(lo), float(hi)


def _read(path: Path, bands: list[int], max_side: int) -> tuple[Any, Any, list[float], int]:
    """Bandas reducidas y reproyectadas a Web Mercator + mascara de pixeles validos + extension WGS84."""
    from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

    use_bundled_geo_data()            # PROJ de PostgreSQL/QGIS en el PATH rompe rasterio
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.warp import calculate_default_transform, transform_bounds

    with rasterio.open(path) as src:
        if src.crs is None:
            raise PreviewError("el raster no tiene sistema de coordenadas: no se puede ubicar en el mapa.")
        if any(b < 1 or b > src.count for b in bands):
            raise PreviewError(f"el raster tiene {src.count} banda(s): elige entre 1 y {src.count}.")
        transform, width, height = calculate_default_transform(src.crs, WEB_CRS, src.width, src.height, *src.bounds)
        factor = max(width, height) / max_side
        if factor > 1:                                  # se lee ya reducido: GDAL usa las piramides si existen
            width, height = max(1, round(width / factor)), max(1, round(height / factor))
            transform = transform * transform.scale(factor, factor)
        alpha = src.nodata is None                      # sin nodata: el canal alfa marca lo que queda fuera
        with WarpedVRT(src, crs=WEB_CRS, transform=transform, width=width, height=height,
                       resampling=Resampling.nearest, add_alpha=alpha) as vrt:
            data = vrt.read(bands, masked=True).astype("float64")
            valid = ~np.ma.getmaskarray(data).any(axis=0)
            if alpha:
                valid &= vrt.read(vrt.count) > 0
            data = data.filled(np.nan)
            valid &= np.isfinite(data).all(axis=0)
            west, south, east, north = transform_bounds(WEB_CRS, "EPSG:4326", *vrt.bounds)
            return data, valid, [south, west, north, east], src.count


def default_bands(path: str | Path) -> list[int]:
    """RGB si el raster tiene 3 o mas bandas de 8 bits (una foto u ortomosaico); si no, la banda 1."""
    from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

    use_bundled_geo_data()
    import rasterio

    with rasterio.open(path) as src:
        return [1, 2, 3] if src.count >= 3 and src.dtypes[0] == "uint8" else [1]


def render(path: str | Path, bands: list[int] | None = None, vmin: float | None = None, vmax: float | None = None,
           palette: str = DEFAULT_PALETTE, max_side: int = MAX_SIDE) -> dict[str, Any]:
    """PNG coloreado del raster + extension WGS84. Sin vmin/vmax usa los percentiles 2-98 de lo visible."""
    import numpy as np
    from PIL import Image

    path = Path(path)
    if not path.is_file():
        raise PreviewError(f"no existe el raster: {path}")
    bands = [int(b) for b in (bands or default_bands(path))]
    if len(bands) not in (1, 3):
        raise PreviewError("indica una banda (con paleta) o tres (RGB).")
    try:
        data, valid, bounds, band_count = _read(path, bands, max(64, int(max_side)))
    except PreviewError:
        raise
    except Exception as exc:  # noqa: BLE001 - archivo danado o formato no soportado: el mensaje va al usuario
        raise PreviewError(f"no se pudo leer el raster: {exc}") from exc
    if not valid.any():
        raise PreviewError("el raster no tiene pixeles con datos.")
    rgba = np.zeros((*valid.shape, 4), dtype="uint8")
    if len(bands) == 1:
        auto = _auto_range(data[0], valid)
        lo = auto[0] if vmin is None else float(vmin)
        hi = auto[1] if vmax is None else float(vmax)
        rgba[..., :3] = _lut(palette)[_stretch(np.nan_to_num(data[0]), lo, hi)]
    else:                                               # RGB: cada banda con su propio estiramiento
        ranges = [_auto_range(band, valid) for band in data]
        lo = min(r[0] for r in ranges) if vmin is None else float(vmin)
        hi = max(r[1] for r in ranges) if vmax is None else float(vmax)
        for i, band in enumerate(data):
            b_lo, b_hi = (ranges[i] if vmin is None and vmax is None else (lo, hi))
            rgba[..., i] = _stretch(np.nan_to_num(band), b_lo, b_hi)
        palette = ""
    rgba[..., 3] = np.where(valid, 255, 0)
    buf = io.BytesIO()
    Image.fromarray(rgba).save(buf, format="PNG", optimize=False)
    return {"image": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
            "bounds": [[bounds[0], bounds[1]], [bounds[2], bounds[3]]], "band_count": band_count, "bands": bands,
            "vmin": round(lo, 6), "vmax": round(hi, 6), "palette": palette, "palettes": list(PALETTES),
            "size": [int(valid.shape[1]), int(valid.shape[0])]}


def sample(path: str | Path, lon: float, lat: float) -> dict[str, Any]:
    """Valor de cada banda en el punto (lon, lat WGS84), leido del archivo a su resolucion original (inspector del
    mapa). Fuera del raster o sin dato: `inside`=False o el valor None."""
    from atlasgeo_ai.builtin_mcps.geo_env import use_bundled_geo_data

    use_bundled_geo_data()
    import numpy as np
    import rasterio
    from rasterio.warp import transform
    from rasterio.windows import Window

    with rasterio.open(path) as src:
        if src.crs is None:
            raise PreviewError("el raster no tiene sistema de coordenadas: no se puede ubicar el punto.")
        xs, ys = transform("EPSG:4326", src.crs, [lon], [lat])
        row, col = src.index(xs[0], ys[0])
        if not (0 <= row < src.height and 0 <= col < src.width):
            return {"inside": False, "values": {}}
        pixel = src.read(window=Window(col, row, 1, 1), masked=True)
        nodata = np.ma.getmaskarray(pixel)              # sin nodata la mascara es un escalar: se expande por banda
        names = [d or f"b{i}" for i, d in enumerate(src.descriptions, start=1)]
        values = {name: (None if nodata[i].any() else float(pixel[i, 0, 0])) for i, name in enumerate(names)}
        return {"inside": True, "values": values, "pixel": [int(row), int(col)]}
