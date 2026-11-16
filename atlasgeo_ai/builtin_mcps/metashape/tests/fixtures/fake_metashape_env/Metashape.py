"""Modulo `Metashape` SIMULADO para probar el runtime de AtlasGeo sin Agisoft (imita la API 2.x que se usa).

SOLO PARA TESTS: lo carga tests/conftest.py. En produccion AtlasGeo siempre usa el Metashape real (este archivo
no se importa fuera de tests/). No reconstruye nada: imita lo justo para probar la logica de AtlasGeo.

El proyecto se guarda como JSON en el .psx para que el estado sobreviva entre procesos headless.
Variables de entorno de control:
  FAKE_METASHAPE_FAIL_ALIGN=1         -> deja < 3 camaras alineadas (fallo esperado)
  FAKE_METASHAPE_SLEEP=<seg>          -> duerme dentro de matchPhotos (para probar cancelacion)
  FAKE_METASHAPE_FAIL_TASK=<n>        -> la tarea `Tasks.<n>` falla al aplicarse (workflows: paso fallido y retomar)
  FAKE_METASHAPE_FOCAL_DRIFT=<frac>   -> la autocalibracion deja la focal en EXIF*(1+frac) (bloque degenerado)
"""
import csv
import json
import os
import time
from pathlib import Path

# enums (valores simples: el runtime solo los pasa de vuelta)
ElevationData, OrthomosaicData, PointCloudData = "ElevationData", "OrthomosaicData", "PointCloudData"
DepthMapsData, TiePointsData, ModelData = "DepthMapsData", "TiePointsData", "ModelData"
MildFiltering, AggressiveFiltering = "MildFiltering", "AggressiveFiltering"
MultiplaneLayout = "MultiplaneLayout"
ReferenceFormatCSV, ReferenceItemsMarkers = "ReferenceFormatCSV", "ReferenceItemsMarkers"
RasterTransformValue, RasterTransformNone = "RasterTransformValue", "RasterTransformNone"
CircularTarget12bit = "CircularTarget12bit"


class _App:
    version = "fake-2.1"
    gpu_mask = 1
    cpu_enable = True

    def __init__(self):
        self.document = Document()

    def enumGPUDevices(self):
        return [{"name": "FakeGPU", "vendor": "Fake", "mem_size": 2 ** 31}]


class License:
    valid = True
    floating = False


class CoordinateSystem:
    def __init__(self, wkt=""):
        self.name = wkt
        self.authority = wkt
        code = wkt.rsplit(":", 1)[-1]
        utm = code.isdigit() and (32601 <= int(code) <= 32660 or 32701 <= int(code) <= 32760)
        self.wkt = f'PROJCS["WGS 84 / UTM ({wkt})"]' if utm else f'GEOGCS["{wkt}"]'

    def project(self, v):
        return v

    @staticmethod
    def transform(point, source, target):
        """Simula lat/lon -> UTM: devuelve metros grandes y marca el punto como transformado."""
        return Vector([500000.0 + point[0], 8800000.0 + point[1], point[2]])


class Vector(list):
    pass


class _Ref:
    def __init__(self, location=None, enabled=True):
        self.location = location
        self.enabled = enabled


class _Projections(dict):
    pass


class _Camera:
    def __init__(self, path):
        self.label = Path(path).stem
        self.path = path
        self.transform = None
        self.reference = _Ref()
        self.center = None


class _Marker:
    def __init__(self, label, location, enabled=True):
        self.label = label
        self.reference = _Ref(Vector(location), enabled)
        self.projections = _Projections()
        self.position = None


class Calibration:
    def __init__(self):
        self.width = self.height = 0
        self.f = self.cx = self.cy = 0.0


class _Sensor:
    def __init__(self, bands):
        self.label = "sensor"
        self.bands = bands
        self.width, self.height = 100, 100
        self.normalize_to_float = False
        self.focal_length, self.pixel_width = 8.8, 0.0024     # EXIF: mm y mm/pixel
        self.calibration = self.user_calib = None
        self.fixed_calibration = False


class _Product:
    def __init__(self, label, resolution=0.05):
        self.label = label
        self.resolution = resolution
        self.width = self.height = 10


class _TiePoints:
    def __init__(self, n):
        self.points = list(range(n))

    class Filter:
        ReprojectionError, ReconstructionUncertainty, ImageCount = "re", "ru", "ic"

        def init(self, chunk, criterion=None):
            self.values = [0.5, 1.0, 1.5]


TiePoints = _TiePoints


class _Transform:
    matrix = None


class _RasterTransform:
    def __init__(self):
        self.formula = []
        self.enabled = False

    def calibrateRange(self):
        pass


def _p(progress):
    if progress:
        for pct in (30, 100):
            progress(pct)


class Chunk:
    def __init__(self, label="Chunk 1"):
        self.label = label
        self.key = 0
        self.enabled = True
        self.cameras, self.markers, self.sensors = [], [], []
        self.crs = None
        self.transform = _Transform()
        self.tie_points = None
        self.depth_maps = self.point_cloud = self.model = self.tiled_model = None
        self.elevation = self.orthomosaic = None
        self.raster_transform = _RasterTransform()
        self.primary_channel = -1

    # ---- procesamiento
    def addPhotos(self, filenames=None, filegroups=None, layout=None, progress=None, **kw):
        self.cameras = [_Camera(p) for p in filenames]
        for cam in self.cameras:                      # GPS del EXIF: lon/lat en el CRS del chunk (WGS84)
            cam.reference.location = Vector([-75.37, -10.61, 3445.0])
        self.crs = CoordinateSystem("EPSG::4326")     # como Metashape 2.2.1: el EXIF pisa el CRS del chunk
        self.sensors = [_Sensor(["Blue", "Green", "Red", "RedEdge", "NIR"] if filegroups else ["R", "G", "B"])]
        _p(progress)

    def matchPhotos(self, progress=None, **kw):
        time.sleep(float(os.environ.get("FAKE_METASHAPE_SLEEP", "0") or 0))
        _p(progress)

    def alignCameras(self, progress=None, **kw):
        self.align_kwargs = kw
        keep = 1 if os.environ.get("FAKE_METASHAPE_FAIL_ALIGN") else len(self.cameras)
        for i, c in enumerate(self.cameras):
            c.transform = 1 if i < keep else None
        self.tie_points = _TiePoints(100)
        deriva = float(os.environ.get("FAKE_METASHAPE_FOCAL_DRIFT", "0") or 0)   # autocalibracion degenerada
        for s in self.sensors:
            if s.fixed_calibration and s.user_calib is not None:
                s.calibration = s.user_calib
            else:
                s.calibration = Calibration()
                s.calibration.f = s.focal_length / s.pixel_width * (1 + deriva)
        _p(progress)

    def optimizeCameras(self, progress=None, **kw):
        _p(progress)

    def buildDepthMaps(self, progress=None, **kw):
        self.depth_maps = _Product("depth")
        _p(progress)

    def buildPointCloud(self, progress=None, **kw):
        self.point_cloud = _Product("cloud")
        self.point_cloud.point_count = 1000
        _p(progress)

    def buildModel(self, progress=None, **kw):
        self.model = _Product("model")
        _p(progress)

    def buildUV(self, progress=None, **kw):
        _p(progress)

    def buildTexture(self, progress=None, **kw):
        _p(progress)

    def buildDem(self, source_data=None, progress=None, **kw):
        self.elevation = _Product("dem", 0.1)
        _p(progress)

    def buildOrthomosaic(self, surface_data=None, progress=None, **kw):
        self.orthomosaic = _Product("ortho", 0.05)
        _p(progress)

    def locateReflectancePanels(self, progress=None):
        _p(progress)

    def calibrateReflectance(self, use_reflectance_panels=True, use_sun_sensor=False, progress=None):
        _p(progress)

    def detectMarkers(self, target_type=None, tolerance=50, progress=None, **kw):
        self.markers.append(_Marker(f"target {len(self.markers) + 1}", [0, 0, 0]))
        _p(progress)

    # ---- importar / exportar
    def importRaster(self, path="", raster_type=None, crs=None, progress=None, **kw):
        if raster_type == OrthomosaicData:
            self.orthomosaic = _Product(Path(path).stem)
        else:
            self.elevation = _Product(Path(path).stem)
        _p(progress)

    def importReference(self, path="", columns="nxyz", delimiter=",", skip_rows=0, create_markers=False,
                        progress=None, **kw):
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f, delimiter=delimiter))[skip_rows:]
        for row in rows:
            self.markers.append(_Marker(row[0], [float(v) for v in row[1:4]]))
        _p(progress)

    def exportRaster(self, path="", source_data=None, progress=None, **kw):
        Path(path).write_bytes(b"II*\x00fake-raster-" + str(source_data).encode())
        _p(progress)

    def exportPointCloud(self, path="", source_data=None, progress=None, **kw):
        Path(path).write_bytes(b"LASF fake")

    def exportReport(self, path="", progress=None, **kw):
        Path(path).write_bytes(b"%PDF-1.4 fake")

    # ---- persistencia del simulador
    def dump(self):
        return {"label": self.label, "crs": self.crs.name if self.crs else None,
                "cameras": [[c.path, c.transform is not None] for c in self.cameras],
                "markers": [[m.label, list(m.reference.location or []), m.reference.enabled] for m in self.markers],
                "bands": self.sensors[0].bands if self.sensors else None,
                "products": {k: getattr(self, k) is not None for k in
                             ("depth_maps", "point_cloud", "model", "elevation", "orthomosaic")},
                "tie_points": len(self.tie_points.points) if self.tie_points else None}

    @classmethod
    def load(cls, d):
        ch = cls(d["label"])
        ch.crs = CoordinateSystem(d["crs"]) if d.get("crs") else None
        for path, aligned in d["cameras"]:
            cam = _Camera(path)
            cam.transform = 1 if aligned else None
            ch.cameras.append(cam)
        ch.markers = [_Marker(lbl, loc, en) for lbl, loc, en in d["markers"]]
        ch.sensors = [_Sensor(d["bands"])] if d.get("bands") else []
        for k, present in d["products"].items():
            setattr(ch, k, _Product(k) if present else None)
        ch.tie_points = _TiePoints(d["tie_points"]) if d.get("tie_points") else None
        return ch


class Document:
    def __init__(self):
        self.path = ""
        self.chunks = []
        self.chunk = None
        self.modified = False
        self.read_only = False

    def open(self, path, read_only=False, **kw):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        self.chunks = [Chunk.load(c) for c in data["chunks"]]
        self.chunk = self.chunks[0] if self.chunks else None
        self.path, self.read_only = path, read_only

    def save(self, path=None, **kw):
        if self.read_only and not path:
            raise RuntimeError("Document is read-only")
        self.path = path or self.path
        Path(self.path).write_text(json.dumps({"chunks": [c.dump() for c in self.chunks]}), encoding="utf-8")

    def addChunk(self):
        ch = Chunk(f"Chunk {len(self.chunks) + 1}")
        self.chunks.append(ch)
        self.chunk = self.chunk or ch
        return ch

    def clear(self):
        self.__init__()


class OrthoProjection:
    Planar, Cylindrical = "Planar", "Cylindrical"

    def __init__(self):
        self.crs = None
        self.type = self.Planar
        self.radius = 1.0


class _Task:
    """Tarea simulada: atributos con valores por defecto y `apply` que llama al metodo del chunk equivalente."""
    method = ""
    defaults: dict = {}
    target = "Metashape.Tasks.TargetType.ChunkTarget"

    def __init__(self):
        for k, v in self.defaults.items():
            setattr(self, k, v)

    def apply(self, obj, progress=None):
        if os.environ.get("FAKE_METASHAPE_FAIL_TASK") == type(self).__name__:
            raise RuntimeError(f"fallo simulado en {type(self).__name__}")
        getattr(obj, self.method)(progress=progress)


def _task(name, method, **defaults):
    return type(name, (_Task,), {"method": method, "defaults": defaults})


class Tasks:
    MatchPhotos = _task("MatchPhotos", "matchPhotos", downscale=1, mask_tiepoints=True, keypoint_limit=40000)
    AlignCameras = _task("AlignCameras", "alignCameras", adaptive_fitting=False, reset_alignment=False)
    BuildDepthMaps = _task("BuildDepthMaps", "buildDepthMaps", downscale=4, reuse_depth=False)
    BuildPointCloud = _task("BuildPointCloud", "buildPointCloud", point_confidence=False, uniform_sampling=True)
    BuildModel = _task("BuildModel", "buildModel", source_data=DepthMapsData)
    BuildUV = _task("BuildUV", "buildUV", texture_size=8192)
    BuildTexture = _task("BuildTexture", "buildTexture", texture_size=8192)
    BuildDem = _task("BuildDem", "buildDem", source_data=PointCloudData, projection=None)
    BuildOrthomosaic = _task("BuildOrthomosaic", "buildOrthomosaic", surface_data=ModelData, projection=None,
                             refine_seamlines=False)


app = _App()
