"""Sistema de coordenadas del chunk: UTM y, si se pide, geoide para cotas sobre el nivel del mar.

El GPS del EXIF siempre es WGS84 geografico y Metashape pone ese CRS al chunk al cargar las fotos; la ALTURA puede
ser elipsoidal o sobre el nivel del mar segun el dron. Sin dependencias de los modulos `ops_*`.
"""

from __future__ import annotations

from typing import Any, Dict

from .context import OpError

# Codigos EPSG de altura sobre el nivel del mar que se combinan con el UTM: "EPSG::<utm>+<vertical>".
# EGM96 solo se usa como ORIGEN: muchos drones guardan su altura sobre el nivel del mar con ese modelo.
GEOIDES = {"EGM2008": 3855, "EGM96": 5773}
ALTURAS_FOTOS = ("auto", "elipsoidal", "nivel_mar")


def wkt(crs: Any) -> str:
    return str(getattr(crs, "wkt", "") or getattr(crs, "name", "") or "").lstrip().upper()


def is_projected(crs: Any) -> bool:
    """CRS proyectado (UTM...) o compuesto con uno proyectado (p. ej. UTM + EGM2008); no geografico ni local."""
    text = wkt(crs)
    return text.startswith(("PROJCS", "COMPD_CS", "PROJCRS", "COMPOUNDCRS")) or "UTM ZONE" in text


def plan_crs(wkt_fotos: str, utm: int, geoide: str | None, altura_fotos: str = "auto") -> Dict[str, Any]:
    """CRS destino del chunk y CRS en que vienen las alturas de las fotos, sin corregir el geoide dos veces.

    Con `geoide` solo se combina con el UTM si se sabe de que tipo es la altura: `altura_fotos` explicita, o el
    CRS que Metashape asigno al leer las fotos ya la trae (compuesto). Si no se sabe ('auto' y CRS sin altura), se
    aplica solo el UTM y se avisa: corregir una altura que ya estaba sobre el nivel del mar la hunde ~20-40 m."""
    if altura_fotos not in ALTURAS_FOTOS:
        raise OpError(f"altura_fotos debe ser una de {ALTURAS_FOTOS}.")
    if not geoide:
        return {"destino": f"EPSG::{utm}", "origen": None, "aviso": None}
    clave = str(geoide).upper().replace(" ", "")
    if clave not in GEOIDES:
        raise OpError(f"geoide debe ser uno de {list(GEOIDES)}.")
    destino = f"EPSG::{utm}+{GEOIDES[clave]}"
    if altura_fotos == "elipsoidal":
        return {"destino": destino, "origen": "EPSG::4326", "aviso": None}
    if altura_fotos == "nivel_mar":
        return {"destino": destino, "origen": f"EPSG::4326+{GEOIDES['EGM96']}", "aviso": None}
    if wkt_fotos.startswith(("COMPD_CS", "COMPOUNDCRS")):
        return {"destino": destino, "origen": None, "aviso": None}
    return {"destino": f"EPSG::{utm}", "origen": None,
            "aviso": (f"No se sabe si la altura de las fotos es elipsoidal o sobre el nivel del mar: se aplico solo el "
                      f"UTM (sin {clave}) para no corregirla dos veces. Revisa la altura del EXIF (exiftool) y, si es "
                      f"elipsoidal, repite con altura_fotos='elipsoidal'; si ya es sobre el nivel del mar, con "
                      f"altura_fotos='nivel_mar'.")}


def set_chunk_crs(M: Any, ch: Any, new: Any, origen: Any = None) -> None:
    """Cambia el CRS del chunk TRANSFORMANDO antes las referencias de las camaras.

    Las referencias se guardan en el CRS del chunk: asignar `chunk.crs` sin transformarlas hace que lat/lon se
    lean como metros y el bloque colapsa (DEM plano a la altura de vuelo, coordenadas en 'grados'). `origen`:
    CRS en que estan de verdad las referencias, si no es el que Metashape le puso al chunk (p. ej. alturas sobre
    el nivel del mar en un chunk marcado como WGS84 elipsoidal)."""
    old = origen or ch.crs
    if old is not None and getattr(ch, "camera_crs", None) is None:
        for cam in ch.cameras:
            loc = cam.reference.location
            if loc is not None:
                cam.reference.location = M.CoordinateSystem.transform(loc, old, new)
    ch.crs = new
