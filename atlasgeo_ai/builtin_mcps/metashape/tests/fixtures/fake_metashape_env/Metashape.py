"""Módulo `Metashape` SIMULADO para probar el worker sin Agisoft. Imita solo las llamadas
que usa worker.py (API 2.x). Variables de entorno de control:
  FAKE_METASHAPE_FAIL_ALIGN=1  -> deja < 3 cámaras alineadas (fallo esperado)
  FAKE_METASHAPE_SLEEP=<seg>   -> duerme dentro de matchPhotos (para probar cancelación)
"""
import os
import time
from pathlib import Path

ElevationData = "elevation"
OrthomosaicData = "ortho"
PointCloudData = "pointcloud"


class _App:
    version = "fake-2.1"


app = _App()


class License:
    valid = True


class CoordinateSystem:
    def __init__(self, wkt=""):
        self.wkt = wkt


class _Camera:
    def __init__(self, path):
        self.path = path
        self.transform = None


class Chunk:
    def __init__(self):
        self.cameras = []
        self.crs = None

    def addPhotos(self, paths):
        self.cameras = [_Camera(p) for p in paths]

    def matchPhotos(self, downscale=1, progress=None, **kw):
        time.sleep(float(os.environ.get("FAKE_METASHAPE_SLEEP", "0") or 0))
        for pct in (30, 100):
            if progress:
                progress(pct)

    def alignCameras(self):
        keep = 1 if os.environ.get("FAKE_METASHAPE_FAIL_ALIGN") else len(self.cameras)
        for i, c in enumerate(self.cameras):
            c.transform = object() if i < keep else None

    def buildDepthMaps(self, downscale=1, progress=None):
        progress and progress(100)

    def buildPointCloud(self):
        pass

    def buildDem(self, source_data=None, progress=None):
        progress and progress(100)

    def buildOrthomosaic(self, surface_data=None, progress=None):
        progress and progress(100)

    def exportRaster(self, path, source_data=None):
        Path(path).write_bytes(b"II*\x00fake-raster-" + str(source_data).encode())

    def exportPointCloud(self, path, source_data=None, save_colors=True):
        Path(path).write_bytes(b"LASF fake")

    def exportReport(self, path):
        Path(path).write_bytes(b"%PDF-1.4 fake")


class Document:
    def __init__(self):
        self._path = None

    def save(self, path=None):
        path = path or self._path
        self._path = path
        Path(path).write_text("fake psx", encoding="utf-8")

    def addChunk(self):
        return Chunk()
