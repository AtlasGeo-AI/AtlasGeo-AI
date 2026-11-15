"""Contexto de una operacion: documento, chunk, progreso, cancelacion y latido del puente."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Optional

from .jsonio import write_json

_PROGRESS_EVERY_S = 1.0


class Cancelled(Exception):
    """El usuario cancelo el job (archivo `cancel` en su carpeta)."""


class OpError(Exception):
    """Error esperado (dato o estado incorrecto): se devuelve como mensaje, sin traceback."""


class Context:
    def __init__(self, M: Any, doc: Any, live: bool, chunk_sel: Any = None, job_dir: Optional[str] = None,
                 heartbeat: Optional[Callable[[], None]] = None, pump: Optional[Callable[[], None]] = None) -> None:
        self.M = M
        self.doc = doc
        self.live = live
        self.chunk_sel = chunk_sel
        self.job_dir = Path(job_dir) if job_dir else None
        self._heartbeat = heartbeat
        self._pump = pump
        self._last = 0.0
        self.dirty = True   # una op de escritura que no cambio nada (p. ej. leer una propiedad) lo pone en False
        self.data = {"state": "running", "stage": "", "percent": 0.0, "message": "", "products": {},
                     "error": None, "updated_at": time.time()}

    # ---- chunk -------------------------------------------------------------------------------------------
    def chunk(self, sel: Any = None, required: bool = True) -> Any:
        """Chunk por etiqueta, indice o el activo del documento."""
        sel = self.chunk_sel if sel is None else sel
        chunks = list(self.doc.chunks)
        if sel is None or sel == "":
            ch = self.doc.chunk or (chunks[0] if chunks else None)
        elif isinstance(sel, int) or (isinstance(sel, str) and sel.isdigit()):
            idx = int(sel)
            ch = chunks[idx] if 0 <= idx < len(chunks) else None
        else:
            ch = next((c for c in chunks if c.label == sel), None)
        if ch is None and required:
            labels = [c.label for c in chunks]
            raise OpError(f"No hay chunk '{sel}' en el proyecto (chunks: {labels or 'ninguno'}).")
        return ch

    def save(self) -> bool:
        """Guarda el proyecto si ya tiene ruta (un documento sin guardar no tiene donde escribir)."""
        if getattr(self.doc, "path", ""):
            self.doc.save()
            return True
        return False

    # ---- progreso ----------------------------------------------------------------------------------------
    def _check_cancel(self) -> None:
        if self.job_dir is not None and (self.job_dir / "cancel").exists():
            raise Cancelled("cancelado por el usuario")

    def update(self, force: bool = False, **kw: Any) -> None:
        self.data.update(kw, updated_at=time.time())
        now = time.time()
        if self.job_dir is not None and (force or now - self._last >= _PROGRESS_EVERY_S):
            self._last = now
            write_json(self.job_dir / "progress.json", self.data)
        if self._heartbeat:
            self._heartbeat()
        if self._pump:
            self._pump()
        self._check_cancel()

    def stage(self, name: str, lo: float, message: str = "") -> None:
        self.update(force=True, stage=name, percent=round(lo, 1), message=message)

    def callback(self, name: str, lo: float, hi: float) -> Callable[[float], None]:
        """Callback de progreso de Metashape (0-100) mapeado al tramo [lo, hi] del job."""
        def _cb(pct: float) -> None:
            self.update(stage=name, percent=round(lo + (hi - lo) * float(pct) / 100.0, 1))
        return _cb

    def finish(self, products: dict, message: str = "ok") -> None:
        self.update(force=True, state="done", stage="Terminado", percent=100.0, message=message, products=products)

    def fail(self, error: str, state: str = "error") -> None:
        self.data.update(state=state, error=error[:800], message="fallo" if state == "error" else error,
                         updated_at=time.time())
        if self.job_dir is not None:
            write_json(self.job_dir / "progress.json", self.data)
