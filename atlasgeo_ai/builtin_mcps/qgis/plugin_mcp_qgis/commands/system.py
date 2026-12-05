"""Estado de QGIS, mensajes al usuario y recarga del grupo AtlasGeo-AI de la Caja de herramientas."""

import os
import sys

from qgis.core import Qgis, QgsApplication, QgsProject

from .. import atlasgeo_provider
from ..atlas_paths import tools_path
from ..ui import MSG_CRITICAL, MSG_INFO, MSG_SUCCESS, MSG_WARNING, atlasgeo_icon

MESSAGE_TITLE = "AtlasGeo AI"
_LEVELS = {"info": MSG_INFO, "warning": MSG_WARNING, "error": MSG_CRITICAL, "success": MSG_SUCCESS}


def working_set_mb() -> float | None:
    """Memoria residente del proceso en MB via la API de Windows (None fuera de Windows o si falla).

    Alternativa a psutil, que no viene en el Python de QGIS."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage",
            )
        ]

    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(ProcessMemoryCounters)
    kernel32 = ctypes.windll.kernel32
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.windll.psapi
    # Sin argtypes, ctypes pasa el HANDLE (64 bits) como int de C y lanza OverflowError.
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return counters.WorkingSetSize / (1024 * 1024) if ok else None


class SystemCommands:
    """Requiere en la clase final: `iface` (None si el servidor no se inicio desde el plugin)."""

    def ping(self, **kwargs):
        return {"pong": True}

    def show_message(self, text: str, level: str = "info", duration: int = 5, **kwargs) -> dict:
        """Muestra un mensaje en la barra de mensajes de QGIS."""
        if not self.iface:
            return {"error": "iface unavailable — the server was not started from the plugin"}
        self.iface.messageBar().pushMessage(MESSAGE_TITLE, text, level=_LEVELS.get(level.lower(), MSG_INFO),
                                            duration=duration)
        return {"status": "success", "message": f"Mostrado en QGIS: {text}"}

    def get_health_status(self, **kwargs):
        """Version de QGIS, memoria y CPU del proceso, tareas activas y proyecto abierto."""
        try:
            import psutil

            process = psutil.Process(os.getpid())
            memory_mb = process.memory_info().rss / (1024 * 1024)
            cpu_pct = process.cpu_percent()
        except ImportError:
            cpu_pct = None
            try:
                memory_mb = working_set_mb()
            except (OSError, AttributeError):
                memory_mb = None
        project = QgsProject.instance()
        return {
            "qgis_version": Qgis.QGIS_VERSION,
            "os": sys.platform,
            "memory_usage_mb": round(memory_mb, 2) if memory_mb is not None else None,
            "cpu_usage_percent": cpu_pct,
            "active_tasks_count": len(QgsApplication.taskManager().activeTasks()),
            "total_layers": project.count(),
            "project_path": project.fileName(),
        }

    def list_active_tasks(self, **kwargs):
        """Descripcion y progreso de las tareas en curso de QGIS."""
        return [
            {"description": task.description(), "progress": round(task.progress(), 1),
             "is_running": task.isActive(), "can_cancel": task.canCancel()}
            for task in QgsApplication.taskManager().activeTasks()
        ]

    def refresh_atlasgeo_tools(self, **kwargs):
        """Recarga el grupo AtlasGeo-AI de la Caja de herramientas (tras guardar o cambiar una tool, sin reiniciar QGIS)."""
        provider = QgsApplication.processingRegistry().providerById(atlasgeo_provider.PROVIDER_ID)
        if provider is None:
            provider = atlasgeo_provider.register(tools_path(), atlasgeo_icon())
        else:
            provider.refreshAlgorithms()
        return provider.summary()
