"""Parte de AtlasGeo AI -- grupo "AtlasGeo-AI" de la Caja de herramientas de Processing.

Carga como algoritmos de Processing las tools guardadas en ``<perfil AtlasGeo>/tools/qgis/``: un archivo ``.py``
por tool con UNA clase ``QgsProcessingAlgorithm`` cuyo ``name()`` es el nombre del archivo, asi el id de la tool
es estable (``AtlasGeo-AI:<archivo>``) y se ejecuta con ``run_processing`` como cualquier algoritmo nativo.

Lo usan el plugin (QGIS abierto) y ``headless_worker.py`` (QGIS sin ventana), cargandolo por su ruta: una sola
fuente. Solo depende de PyQGIS y de la libreria estandar. Un archivo roto no tumba el grupo: se salta y queda en
``errors`` para quien lo pida.
"""

import importlib.util
import inspect
import sys
from pathlib import Path

from qgis.core import QgsApplication, QgsProcessingAlgorithm, QgsProcessingProvider

PROVIDER_ID = "AtlasGeo-AI"
PROVIDER_NAME = "AtlasGeo-AI"
TOOLS_SUBDIR = ("tools", "qgis")


def tools_dir(profile: Path) -> Path:
    """Carpeta de las tools de QGIS dentro del perfil de AtlasGeo."""
    return Path(profile).joinpath(*TOOLS_SUBDIR)


def load_algorithm(path: Path):
    """(algoritmo, None) si el archivo define una tool valida; (None, motivo) si no."""
    keep_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True       # sin __pycache__ dentro de la carpeta de tools del usuario
    try:
        spec = importlib.util.spec_from_file_location(f"atlasgeo_tool_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - un archivo roto se informa, no rompe el grupo
        return None, f"no se pudo importar: {type(exc).__name__}: {exc}"
    finally:
        sys.dont_write_bytecode = keep_bytecode
    classes = [obj for obj in vars(module).values()
               if inspect.isclass(obj) and issubclass(obj, QgsProcessingAlgorithm)
               and obj is not QgsProcessingAlgorithm and obj.__module__ == module.__name__]
    if len(classes) != 1:
        return None, f"debe definir exactamente una clase QgsProcessingAlgorithm (tiene {len(classes)})"
    try:
        algorithm = classes[0]()
        name = algorithm.name()
    except Exception as exc:  # noqa: BLE001
        return None, f"no se pudo crear el algoritmo: {type(exc).__name__}: {exc}"
    if name != path.stem:
        return None, f"name() devuelve '{name}' y debe devolver el nombre del archivo: '{path.stem}'"
    return algorithm, None


class AtlasGeoProvider(QgsProcessingProvider):
    """Proveedor de Processing con las tools de AtlasGeo del perfil del usuario."""

    def __init__(self, folder: Path, icon=None):
        super().__init__()
        self._folder = Path(folder)
        self._icon = icon
        self.errors: dict[str, str] = {}

    def id(self):
        return PROVIDER_ID

    def name(self):
        return PROVIDER_NAME

    def longName(self):
        return "AtlasGeo-AI: tools reutilizables creadas por AtlasGeo AI"

    def icon(self):
        return self._icon if self._icon is not None else super().icon()

    def loadAlgorithms(self):
        self.errors = {}
        if not self._folder.is_dir():
            return
        for path in sorted(self._folder.glob("*.py")):
            algorithm, error = load_algorithm(path)
            if error:
                self.errors[path.name] = error
            else:
                self.addAlgorithm(algorithm)

    def summary(self) -> dict:
        """Tools cargadas (ids de Processing) y archivos con error."""
        return {"folder": str(self._folder), "algorithms": sorted(a.id() for a in self.algorithms()),
                "errors": dict(self.errors)}


def register(folder: Path, icon=None) -> AtlasGeoProvider:
    """Registra el grupo AtlasGeo-AI en el registro de Processing. Si ya habia uno (p. ej. el plugin se recargo y su
    clase es otra), lo reemplaza: dos proveedores no pueden compartir id."""
    registry = QgsApplication.processingRegistry()
    current = registry.providerById(PROVIDER_ID)
    if current is not None:
        registry.removeProvider(current)
    provider = AtlasGeoProvider(folder, icon)
    registry.addProvider(provider)
    return provider


def unregister(provider: AtlasGeoProvider) -> None:
    QgsApplication.processingRegistry().removeProvider(provider)
