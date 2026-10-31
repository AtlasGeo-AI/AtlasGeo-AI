"""Ver un asset de GEE en el mapa: bbox y tipos no dibujables (sin red)."""
from atlasgeo_ai.tools import gee_asset_view as v


def test_bounds_de_un_poligono():
    g = {"type": "Polygon", "coordinates": [[[-74, -13], [-73, -13], [-73, -12], [-74, -13]]]}
    assert v._bounds(g) == [-74, -13, -73, -12]
    assert v._bounds({}) is None


def test_tipo_no_dibujable_da_error_claro():
    class Data:
        @staticmethod
        def getAsset(_):
            return {"type": "CLASSIFIER"}

    class EE:
        data = Data

    assert "no se pueden dibujar" in v.preview_asset(EE, "projects/p/assets/x")["error"]


def test_error_de_ee_se_devuelve_sin_romper():
    class Data:
        @staticmethod
        def getAsset(_):
            raise RuntimeError("sin permisos")

    class EE:
        data = Data

    assert v.preview_asset(EE, "projects/p/assets/x") == {"error": "sin permisos"}
