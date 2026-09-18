"""Modulo 'arcpy' FALSO usado solo en tests.

Simula un subconjunto minimo de la API publica de arcpy.management /
arcpy.analysis / arcpy.mp con funciones dummy, para poder probar el
dispatcher generico, las tools curadas y el protocolo Layer A <-> Layer B
end-to-end en una maquina sin ArcGIS Pro instalado (que no existe en este
entorno de desarrollo).
"""

from __future__ import annotations


class _Result:
    def __init__(self, value):
        self._value = value

    def getOutput(self, index):  # noqa: D401 - firma que imita arcpy.Result
        return self._value

    def __str__(self):
        return f"Result<{self._value}>"


class _Management:
    @staticmethod
    def CreateFeatureclass(out_path, out_name, geometry_type, spatial_reference=None):
        return _Result(f"{out_path}/{out_name}::{geometry_type}")

    @staticmethod
    def Copy(in_data, out_data):
        return _Result(out_data)

    @staticmethod
    def Delete(in_data):
        return _Result(in_data)

    @staticmethod
    def Project(in_dataset, out_dataset, out_coor_system):
        return _Result(f"{out_dataset}@{out_coor_system}")

    @staticmethod
    def GetCount(in_rows):
        return _Result(42)

    @staticmethod
    def Boom(**kwargs):
        """Simula una falla real dentro de arcpy (para probar ArcpyExecutionError)."""
        raise RuntimeError("simulated arcpy failure")


class _Analysis:
    @staticmethod
    def Buffer(in_features, out_feature_class, buffer_distance_or_field):
        return _Result(out_feature_class)

    @staticmethod
    def Clip(in_features, clip_features, out_feature_class):
        return _Result(out_feature_class)


class _FakeLayer:
    def __init__(self, name, is_feature_layer=True):
        self.name = name
        self.isFeatureLayer = is_feature_layer


class _FakeMap:
    def __init__(self, name):
        self.name = name

    def listLayers(self):
        return [_FakeLayer("roads"), _FakeLayer("parcels")]


class _FakeLayout:
    def __init__(self, name):
        self.name = name
        self.exported: list[tuple[str, str]] = []

    def exportToPDF(self, out_path):
        self.exported.append(("PDF", out_path))

    def exportToPNG(self, out_path):
        self.exported.append(("PNG", out_path))

    def exportToJPEG(self, out_path):
        self.exported.append(("JPEG", out_path))

    def exportToTIFF(self, out_path):
        self.exported.append(("TIFF", out_path))


class _ArcGISProject:
    def __init__(self, path):
        self.path = path

    def listMaps(self, wildcard=None):
        return [_FakeMap("Map")]

    def listLayouts(self, wildcard=None):
        return [_FakeLayout(wildcard or "Layout1")]


class _Mp:
    ArcGISProject = _ArcGISProject


management = _Management()
analysis = _Analysis()
mp = _Mp()


def GetInstallInfo():
    return {"Version": "3.99-fake"}
