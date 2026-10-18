# ==============================================================================
# SCRIPT_ID: metashape_worker
# DESCRIPTION: Worker que corre DENTRO del Python de Agisoft Metashape (modulo
#   `Metashape`, licencia Pro requerida): lee un spec JSON, ejecuta el pipeline
#   fotogrametrico (alinear -> nube densa -> DEM -> ortomosaico -> exportar) y
#   escribe su progreso en progress.json (escritura atomica) para que el servidor
#   MCP lo consulte sin bloquearse. Tambien `--check`: informa version/licencia.
#   Se lanza como `python worker.py spec.json` (modulo pip) o
#   `metashape.exe -r worker.py spec.json` (headless). Compatible con las API
#   1.x (buildDenseCloud) y 2.x (buildPointCloud) por deteccion en tiempo de
#   ejecucion. NO importa nada de atlasgeo_ai (el interprete de Metashape no lo tiene).
# INPUTS: {"spec": "json: photos_dir, output_dir, name, quality, products, crs_epsg, job_dir"}
# OUTPUTS: {"progress.json": "state, stage, percent, message, products", "productos": "en output_dir"}
# DEPENDENCIES: [Metashape (Agisoft)]
# EPSG_TARGET: dynamic (crs_epsg opcional del spec)
# ==============================================================================

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".dng"}
MATCH_DOWNSCALE = {"low": 4, "medium": 2, "high": 1}
DEPTH_DOWNSCALE = {"low": 8, "medium": 4, "high": 2}
STAGES = ("Añadir fotos", "Alinear cámaras", "Nube densa", "DEM", "Ortomosaico", "Exportar")


class Progress:
    """Escribe progress.json de forma atómica; el servidor MCP lo lee en cada consulta."""

    def __init__(self, job_dir: Path) -> None:
        self.path = job_dir / "progress.json"
        self.data = {"state": "running", "stage": "", "percent": 0.0, "message": "",
                     "products": {}, "error": None, "updated_at": time.time()}

    def update(self, **kw) -> None:
        self.data.update(kw, updated_at=time.time())
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def stage(self, index: int, message: str = "") -> None:
        self.update(stage=STAGES[index], percent=round(100.0 * index / len(STAGES), 1), message=message)

    def callback(self, index: int):
        """Callback de progreso de una llamada de Metashape (0-100) mapeado al tramo de su etapa."""
        span = 100.0 / len(STAGES)

        def _cb(pct: float) -> None:
            self.update(stage=STAGES[index], percent=round(span * index + span * float(pct) / 100.0, 1))

        return _cb


def check() -> int:
    try:
        import Metashape
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"available": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    licensed = None
    try:
        licensed = bool(Metashape.License().valid)
    except Exception:  # noqa: BLE001
        pass
    print(json.dumps({"available": True, "version": getattr(Metashape.app, "version", None)
                      or getattr(Metashape, "version", None), "licensed": licensed}))
    return 0


def _pick(M, *names):
    for n in names:
        if hasattr(M, n):
            return getattr(M, n)
    raise AttributeError(f"Metashape no expone ninguno de {names}")


def run(spec_path: Path) -> int:
    import Metashape as M

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    job_dir = Path(spec["job_dir"])
    out = Path(spec["output_dir"])
    name = spec.get("name", "proyecto")
    quality = spec.get("quality", "medium")
    products = set(spec.get("products") or ["dem", "orthomosaic", "point_cloud", "report"])
    prog = Progress(job_dir)
    try:
        photos = sorted(str(p) for p in Path(spec["photos_dir"]).iterdir() if p.suffix.lower() in IMAGE_EXTS)
        if not photos:
            raise RuntimeError("no hay fotos en photos_dir")
        out.mkdir(parents=True, exist_ok=True)

        doc = M.Document()
        project_path = out / f"{name}.psx"
        doc.save(str(project_path))
        chunk = doc.addChunk()

        prog.stage(0, f"{len(photos)} fotos")
        chunk.addPhotos(photos)
        if spec.get("crs_epsg"):
            chunk.crs = M.CoordinateSystem(f"EPSG::{int(spec['crs_epsg'])}")

        prog.stage(1, "matchPhotos + alignCameras")
        chunk.matchPhotos(downscale=MATCH_DOWNSCALE.get(quality, 2), generic_preselection=True,
                          reference_preselection=True, progress=prog.callback(1))
        chunk.alignCameras()
        aligned = sum(1 for c in chunk.cameras if getattr(c, "transform", None) is not None)
        prog.update(message=f"{aligned}/{len(photos)} cámaras alineadas")
        if aligned < 3:
            raise RuntimeError(f"solo {aligned} cámaras alineadas: revisa el solape entre fotos")
        doc.save()

        prog.stage(2, "buildDepthMaps + nube densa")
        chunk.buildDepthMaps(downscale=DEPTH_DOWNSCALE.get(quality, 4), progress=prog.callback(2))
        if hasattr(chunk, "buildPointCloud"):
            chunk.buildPointCloud()
            cloud_source = _pick(M, "PointCloudData", "DenseCloudData")
        else:
            chunk.buildDenseCloud()
            cloud_source = _pick(M, "DenseCloudData", "PointCloudData")
        doc.save()

        prog.stage(3, "buildDem")
        chunk.buildDem(source_data=cloud_source, progress=prog.callback(3))
        prog.stage(4, "buildOrthomosaic")
        chunk.buildOrthomosaic(surface_data=M.ElevationData, progress=prog.callback(4))
        doc.save()

        prog.stage(5, "exportando productos")
        produced: dict[str, str] = {"project": str(project_path)}
        if "dem" in products:
            p = out / f"{name}_dem.tif"
            chunk.exportRaster(str(p), source_data=M.ElevationData)
            produced["dem"] = str(p)
        if "orthomosaic" in products:
            p = out / f"{name}_ortomosaico.tif"
            chunk.exportRaster(str(p), source_data=M.OrthomosaicData)
            produced["orthomosaic"] = str(p)
        if "point_cloud" in products:
            p = out / f"{name}_nube.las"
            exporter = getattr(chunk, "exportPointCloud", None) or getattr(chunk, "exportPoints")
            exporter(str(p), source_data=cloud_source, save_colors=True)
            produced["point_cloud"] = str(p)
        if "report" in products:
            p = out / f"{name}_reporte.pdf"
            chunk.exportReport(str(p))
            produced["report"] = str(p)
        prog.update(state="done", stage="Terminado", percent=100.0, message="ok", products=produced)
        return 0
    except BaseException as exc:  # noqa: BLE001
        (job_dir / "worker.log").open("a", encoding="utf-8").write(traceback.format_exc())
        prog.update(state="error", error=f"{type(exc).__name__}: {exc}"[:500], message="falló")
        return 1


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("-")]
    if "--check" in argv:
        return check()
    if not args:
        print("uso: worker.py spec.json | --check", file=sys.stderr)
        return 2
    return run(Path(args[-1]))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
