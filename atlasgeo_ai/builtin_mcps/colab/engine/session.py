# ==============================================================================
# SCRIPT_ID: colab_session
# DESCRIPTION: Sesion de Colab compartida por el usuario (WebUI, CLI) y el LLM (MCP): UNA maquina y UN kernel por
#   usuario, con su estado en ~/.atlasgeo/gateway/colab/session.json (archivo privado, bloqueo entre procesos). Conecta o
#   reutiliza la maquina, prepara cada kernel nuevo (bootstrap + Earth Engine), renueva el token del proxy, ejecuta
#   codigo dejando cada ejecucion en ~/.atlasgeo/gateway/colab/executions/<id>/ (la WebUI la ve en vivo, sea de quien sea),
#   interrumpe, reinicia y apaga la maquina por inactividad o a pedido.
# INPUTS: {"code": "Python", "accelerator": "CPU | T4 | V5E1 ...", "source": "user | llm | workflow"}
# OUTPUTS: {"dict": "estado de la sesion o registro de una ejecucion"}
# DEPENDENCIES: [google-colab-cli, filelock]
# EPSG_TARGET: n/a
# ==============================================================================
"""Sesion compartida de Colab: maquina, kernel y ejecuciones."""

from __future__ import annotations

import logging
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable

from atlasgeo_ai.builtin_mcps.colab.engine import auth, bootstrap, drive, geo, outputs, runtimes, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import HTTP_NOT_FOUND, ColabError
from atlasgeo_ai.builtin_mcps.colab.engine.kernel import Kernel
from atlasgeo_ai.builtin_mcps.colab.engine.transfer import Contents
from atlasgeo_ai.paths import colab_runtime_dir

log = logging.getLogger(__name__)

SOURCES = ("user", "llm", "workflow")
# Estado de una ejecucion: corriendo, termino sin error, termino con un error de Python, o se perdio la maquina.
STATUS_RUNNING, STATUS_OK, STATUS_ERROR, STATUS_FAILED = "running", "ok", "error", "failed"
TOKEN_REFRESH_MARGIN_S = 5 * 60
LIVE_WRITE_EVERY_S = 0.5
MAX_EXECUTIONS = 300
LOCK_TIMEOUT_S = 120
STALE_RUN_S = 12 * 3600                 # una ejecucion sin señales por mas que la sesion maxima de Colab: proceso muerto
SETUP_TIMEOUT_S = 120                   # preparar el kernel o iniciar Earth Engine
RECORD_FILE = "record.json"
RAW_FILE = "outputs.json"
SETUP_FOLDER = "bootstrap"              # salidas del codigo de preparacion (no van al historial)


def validate_code(code: str) -> str:
    """El codigo a ejecutar, o ColabError si esta vacio."""
    if not str(code or "").strip():
        raise ColabError("No hay codigo que ejecutar.")
    return code


def _error_of_internal(raw: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Error de un codigo de AtlasGeo; sus salidas quedan aparte del historial (SETUP_FOLDER)."""
    return outputs.error_of(outputs.to_records(raw, colab_runtime_dir() / SETUP_FOLDER))


def new_execution_id() -> str:
    """Id que ordena por fecha hasta el milisegundo (dos ejecuciones del mismo segundo no se desordenan)."""
    now = time.time()
    return f"{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}{int(now * 1000) % 1000:03d}-{secrets.token_hex(3)}"


class ColabSession:
    """Acceso a la sesion compartida desde ESTE proceso (su propio cliente del kernel, mismo kernel_id)."""

    def __init__(self, *, http_session: Callable[[], Any] = auth.authorized_session,
                 kernel_factory: Callable[..., Kernel] = Kernel,
                 ee_token: Callable[[], tuple[str, str] | None] = bootstrap.local_ee_token,
                 clock: Callable[[], float] = time.time) -> None:
        self._http_session = http_session
        self._kernel_factory = kernel_factory
        self._ee_token = ee_token
        self._clock = clock
        self._kernel: Kernel | None = None
        self._run_lock = threading.Lock()          # un cliente del kernel ejecuta de a una

    # ------------------------------------------------------------------ estado compartido
    @staticmethod
    def _read() -> dict[str, Any]:
        return settings.read_json(settings.state_path())

    @staticmethod
    def _write(state: dict[str, Any]) -> None:
        settings.write_json(settings.state_path(), state, private=True)

    def _update(self, **changes: Any) -> dict[str, Any]:
        with self._locked():
            state = self._read()
            state.update(changes)
            self._write(state)
            return state

    @staticmethod
    def _locked() -> Any:
        from filelock import FileLock

        colab_runtime_dir().mkdir(parents=True, exist_ok=True)
        return FileLock(str(settings.lock_path()), timeout=LOCK_TIMEOUT_S)

    def _runtimes(self) -> runtimes.Runtimes:
        return runtimes.Runtimes(self._http_session(), auth.quota_project())

    # ------------------------------------------------------------------ consulta
    def status(self) -> dict[str, Any]:
        """Estado sin llamar a Google: maquina, kernel, inactividad y ejecucion en curso."""
        state = self._read()
        cfg = settings.read_settings()
        out: dict[str, Any] = {"connected": bool(state.get("runtime")), "idle_minutes": cfg["idle_minutes"],
                               "llm_accelerators": cfg["llm_accelerators"], "drive_autosave": cfg["drive_autosave"]}
        if state.get("runtime"):
            idle = max(0.0, self._clock() - float(state.get("last_activity") or self._clock()))
            out.update({"accelerator": state.get("accelerator"), "since": state.get("created_at"),
                        "kernel_id": state.get("kernel_id"), "idle_s": round(idle),
                        "shutdown_in_s": max(0, round(cfg["idle_minutes"] * 60 - idle)),
                        "running": state.get("running") or []})
        return out

    # ------------------------------------------------------------------ maquina
    def connect(self, accelerator: str = runtimes.CPU, *, source: str = "user") -> dict[str, Any]:
        """Usa la maquina encendida o crea una. El LLM solo pide GPU/TPU si el usuario lo permitio."""
        accelerator = (accelerator or runtimes.CPU).strip().upper()
        if source == "llm" and runtimes.is_accelerated(accelerator) and not settings.read_settings()["llm_accelerators"]:
            raise ColabError("El usuario no permite que el LLM pida GPU/TPU: usa CPU o pidele que lo habilite en "
                             "la configuracion de Colab (llm_accelerators).")
        with self._locked():
            state = self._read()
            if state.get("runtime") and not self._runtime_alive(state):
                state = {}
                self._write(state)
            if state.get("runtime"):
                if state.get("accelerator") != accelerator and source == "user":
                    raise ColabError(f"Ya hay una maquina {state.get('accelerator')} encendida: detenla para usar {accelerator}.")
            else:
                runtime = self._runtimes().create(accelerator)
                info = runtime.get("connectionInfo") or {}
                spec = runtime.get("runtimeSpec")
                now = self._clock()
                state = {"runtime": runtime["name"], "accelerator": runtimes.label_of(spec) if spec else accelerator,
                         "url": info["url"], "token": info["token"], "expire_time": info.get("expireTime"),
                         "created_at": now, "last_activity": now, "running": []}
                self._write(state)
                log.info("maquina de Colab creada: %s (%s)", state["runtime"], state["accelerator"])
        self._ensure_kernel()
        return self.status()

    def _runtime_alive(self, state: dict[str, Any]) -> bool:
        try:
            return any(r.get("name") == state["runtime"] for r in self._runtimes().list())
        except ColabError as exc:
            log.warning("no se pudo comprobar la maquina de Colab: %s", exc)
            return True                              # sin red: no se borra el estado por las dudas

    def stop(self, reason: str = "a pedido") -> dict[str, Any]:
        """Apaga y borra la maquina (deja de consumir cuota). Con `drive_autosave`, antes guarda en Drive su carpeta de
        trabajo; si no se puede, la maquina se apaga igual y el resultado lo dice."""
        saved = self._autosave()
        with self._locked():
            state = self._read()
            name = state.get("runtime")
            if name:
                try:
                    self._runtimes().delete(name)
                except ColabError as exc:
                    if exc.status != HTTP_NOT_FOUND:            # 404: Google ya la habia borrado
                        raise
                log.info("maquina de Colab detenida (%s): %s", reason, name)
            self._write({})
        self.close()
        return {"stopped": bool(name), "reason": reason, **({"drive": saved} if saved else {}), **self.status()}

    def _autosave(self) -> dict[str, Any] | None:
        state = self._read()
        if not (state.get("runtime") and settings.read_settings()["drive_autosave"]):
            return None
        if state.get("running"):
            log.warning("no se guardo en Drive antes de apagar: habia una ejecucion en curso")
            return {"skipped": "habia una ejecucion en curso"}
        try:
            return drive.save(self)
        except Exception as exc:  # noqa: BLE001 - sin red o sin acceso a Drive: apagar igual
            log.warning("no se pudo guardar en Drive antes de apagar la maquina: %s", exc)
            return {"skipped": str(exc)[:300]}

    def enforce_idle(self) -> bool:
        """Apaga la maquina si lleva mas de `idle_minutes` sin actividad y no ejecuta nada. True si la apago."""
        state = self._read()
        if not state.get("runtime"):
            return False
        idle = self._clock() - float(state.get("last_activity") or 0)
        limit = settings.read_settings()["idle_minutes"] * 60
        # Una ejecucion "en curso" cuyo proceso murio no debe dejar la maquina encendida para siempre.
        if state.get("running") and idle < limit + STALE_RUN_S:
            return False
        if idle < limit:
            return False
        self.stop(reason=f"inactividad ({int(idle // 60)} min)")
        return True

    # ------------------------------------------------------------------ kernel
    def _fresh_token(self, state: dict[str, Any]) -> dict[str, Any]:
        """Renueva el token del proxy si caduca pronto (el anterior sigue valido: no corta el websocket)."""
        if runtimes.seconds_left(state.get("expire_time")) > TOKEN_REFRESH_MARGIN_S:
            return state
        info = self._runtimes().get(state["runtime"]).get("connectionInfo") or {}
        if not info.get("token"):
            return state
        state = self._update(token=info["token"], expire_time=info.get("expireTime"), url=info.get("url") or state["url"])
        if self._kernel is not None:
            self._kernel.token = state["token"]
        return state

    def _ensure_kernel(self) -> Kernel:
        state = self._read()
        if not state.get("runtime"):
            raise ColabError("No hay una maquina de Colab encendida: conecta una (CPU, T4...).")
        state = self._fresh_token(state)
        kernel = self._kernel
        if kernel is None or kernel.url != state["url"].rstrip("/") or (state.get("kernel_id") and kernel.kernel_id != state["kernel_id"]):
            self.close()
            kernel = self._kernel_factory(state["url"], state["token"], state.get("kernel_id"))
            self._kernel = kernel
        try:
            kernel_id = kernel.connect()
        except ColabError as exc:
            self.close()
            raise ColabError(self._explain_lost(str(exc))) from exc
        if kernel_id != state.get("kernel_id"):
            state = self._update(kernel_id=kernel_id)
        if state.get("bootstrapped_kernel") != kernel_id:
            self._bootstrap(kernel, kernel_id)
        return kernel

    def close(self) -> None:
        """Cierra el cliente del kernel de este proceso; la maquina y el kernel siguen para los demas."""
        if self._kernel is not None:
            self._kernel.close()
            self._kernel = None

    @staticmethod
    def _run_setup(kernel: Kernel, code: str) -> dict[str, Any] | None:
        """Ejecuta codigo de preparacion de AtlasGeo (fuera del historial). Devuelve su error, si lo hubo."""
        return _error_of_internal(kernel.execute(code, idle_timeout=SETUP_TIMEOUT_S))

    def run_internal(self, code: str, idle_timeout: float) -> list[dict[str, Any]]:
        """Ejecuta codigo de AtlasGeo en el kernel compartido, fuera del historial, y devuelve sus salidas crudas.
        ColabError si fallo."""
        with self._run_lock:
            kernel = self._ensure_kernel()
            outs = kernel.execute(code, idle_timeout=idle_timeout)
        failed = _error_of_internal(outs)
        if failed:
            raise ColabError(f"{failed['ename']}: {failed['evalue'][:300]}")
        self._update(last_activity=self._clock())
        return outs

    def _bootstrap(self, kernel: Kernel, kernel_id: str) -> None:
        failed = self._run_setup(kernel, bootstrap.KERNEL_SETUP)
        if failed:
            raise ColabError(f"No se pudo preparar el kernel: {failed['ename']}: {failed['evalue']}")
        self._update(bootstrapped_kernel=kernel_id, ee_kernel=None, ee_at=0, geo_checks=None)

    def _sync_geo_checks(self, kernel: Kernel) -> None:
        """Instala los avisos geoespaciales en el kernel y los enciende o apaga segun el ajuste (solo si cambio:
        tambien sirve a un kernel que preparo una version anterior)."""
        wanted = f"{kernel.kernel_id}:{geo.checks_enabled()}"
        if self._read().get("geo_checks") == wanted:
            return
        failed = self._run_setup(kernel, geo.checks_setup_code() + "\n" + geo.checks_switch_code(geo.checks_enabled()))
        if failed:
            log.warning("No se pudieron ajustar los avisos geoespaciales: %s", failed.get("evalue"))
            return
        self._update(geo_checks=wanted)

    def _ensure_ee(self, kernel: Kernel) -> str | None:
        """Inicializa Earth Engine en el kernel (o renueva su token). Devuelve un aviso si no se pudo."""
        state = self._read()
        if state.get("ee_kernel") == kernel.kernel_id and self._clock() - float(state.get("ee_at") or 0) < bootstrap.EE_REFRESH_S:
            return None
        pair = self._ee_token()
        if pair is None:
            return None                              # GEE no configurado en este equipo: Colab sigue sin `ee`
        failed = self._run_setup(kernel, bootstrap.ee_init_code(*pair))
        if failed:
            return f"Earth Engine no se inicializo en Colab: {failed['evalue'][:200]}"
        self._update(ee_kernel=kernel.kernel_id, ee_at=self._clock())
        return None

    def _rest_kernel(self) -> Kernel:
        """Cliente del kernel solo para su API REST (interrumpir/reiniciar): no abre websocket, sirve desde
        cualquier proceso aunque la ejecucion la haya lanzado otro."""
        state = self._read()
        if not (state.get("runtime") and state.get("kernel_id")):
            raise ColabError("No hay un kernel de Colab activo.")
        state = self._fresh_token(state)
        return self._kernel_factory(state["url"], state["token"], state["kernel_id"])

    def interrupt(self) -> dict[str, Any]:
        self._rest_kernel().interrupt()
        return {"interrupted": True}

    def restart(self) -> dict[str, Any]:
        """Reinicia el kernel: se pierden las variables; el siguiente uso lo vuelve a preparar."""
        self._rest_kernel().restart()
        self._update(bootstrapped_kernel=None, ee_kernel=None, running=[])
        self.close()
        return {"restarted": True, **self.status()}

    def contents(self) -> Contents:
        """Archivos de la carpeta de trabajo de la maquina (el kernel ya preparado la creo)."""
        self._ensure_kernel()
        state = self._read()
        return Contents(state["url"], state["token"])

    # ------------------------------------------------------------------ ejecucion
    def run(self, code: str, *, source: str = "user", idle_timeout: float | None = None,
            accelerator: str = runtimes.CPU, execution_id: str | None = None,
            lineage: dict[str, Any] | None = None) -> dict[str, Any]:
        """Ejecuta `code` en el kernel compartido. Conecta una maquina si no hay ninguna. Devuelve el registro.
        `lineage` (de donde vienen los datos que usa la celda) queda en el registro para el informe."""
        if source not in SOURCES:
            raise ColabError(f"source debe ser uno de {', '.join(SOURCES)}.")
        validate_code(code)
        if not self._read().get("runtime"):
            self.connect(accelerator, source=source)
        with self._run_lock:
            kernel = self._ensure_kernel()
            notice = self._ensure_ee(kernel)
            self._sync_geo_checks(kernel)
            exec_id = execution_id or new_execution_id()
            folder = settings.executions_dir() / exec_id
            folder.mkdir(parents=True, exist_ok=True)
            record: dict[str, Any] = {"id": exec_id, "source": source, "code": code, "status": STATUS_RUNNING,
                                      "started_at": self._clock(), "accelerator": self._read().get("accelerator"),
                                      "outputs": [], "notice": notice, **({"lineage": lineage} if lineage else {})}
            _write_record(folder, record)
            self._mark_running(exec_id, add=True)
            live: list[dict[str, Any]] = []
            last_write = [0.0]

            def on_output(output: dict[str, Any]) -> None:
                if not any(output is item for item in live):     # una actualizacion de display llega con el mismo objeto
                    live.append(output)
                if self._clock() - last_write[0] >= LIVE_WRITE_EVERY_S:
                    last_write[0] = self._clock()
                    _write_record(folder, {**record, "outputs": outputs.to_records(live, folder)})

            try:
                final = kernel.execute(code, on_output, idle_timeout)
                record["outputs"] = outputs.to_records(final, folder)
                record["status"] = status_of(record["outputs"])
                settings.write_json(folder / RAW_FILE, {"outputs": final})
            except ColabError as exc:
                record["outputs"] = outputs.to_records(live, folder)
                record["status"] = STATUS_FAILED
                record["message"] = self._explain_lost(str(exc))
            finally:
                record["ended_at"] = self._clock()
                _write_record(folder, record)
                self._mark_running(exec_id, add=False)
        _prune_executions()
        return record

    def _mark_running(self, exec_id: str, *, add: bool) -> None:
        with self._locked():
            state = self._read()
            if not state.get("runtime"):
                return
            running = [r for r in state.get("running") or [] if r != exec_id]
            state["running"] = running + [exec_id] if add else running
            state["last_activity"] = self._clock()
            self._write(state)

    def _explain_lost(self, message: str) -> str:
        """Si Google apago la maquina (inactividad, limite de la cuenta gratuita), lo dice y limpia el estado."""
        state = self._read()
        if state.get("runtime") and not self._runtime_alive(state):
            self._write({})
            self.close()
            return ("Google apago la maquina de Colab (inactividad o limite de la cuenta gratuita). Conecta otra y "
                    "vuelve a ejecutar: las variables se perdieron.")
        return message


# ---------------------------------------------------------------------- historial de ejecuciones

def _write_record(folder: Path, record: dict[str, Any]) -> None:
    settings.write_json(folder / RECORD_FILE, record)


def record_failure(exec_id: str, code: str, message: str, *, source: str = "user") -> dict[str, Any]:
    """Registra una ejecucion que fallo antes de llegar al kernel (sin maquina, sin sesion...)."""
    folder = settings.executions_dir() / exec_id
    folder.mkdir(parents=True, exist_ok=True)
    record = {"id": exec_id, "source": source, "code": code, "status": "failed", "message": message, "outputs": []}
    _write_record(folder, record)
    return record


def status_of(records: list[dict[str, Any]]) -> str:
    """Estado de una celda terminada segun sus salidas: error si alguna es un error de Python."""
    return STATUS_ERROR if outputs.error_of(records) else STATUS_OK


def record_imported(code: str, raw: list[dict[str, Any]]) -> str:
    """Celda de un cuaderno abierto: queda con sus salidas guardadas (no se ejecuta) para que el cuaderno las muestre
    y, al volver a guardarlo, conserve las originales. No entra al historial de ejecuciones. Devuelve su id."""
    exec_id = new_execution_id()
    folder = settings.executions_dir() / exec_id
    folder.mkdir(parents=True, exist_ok=True)
    records = outputs.to_records(raw, folder)
    now = time.time()
    _write_record(folder, {"id": exec_id, "source": "user", "code": code, "imported": True,
                           "status": status_of(records),
                           "started_at": now, "ended_at": now, "outputs": records})
    settings.write_json(folder / RAW_FILE, {"outputs": raw})
    return exec_id


def read_execution(exec_id: str) -> dict[str, Any] | None:
    folder = execution_folder(exec_id)
    record = settings.read_json(folder / RECORD_FILE) if folder else {}
    return record or None


def execution_folder(exec_id: str) -> Path | None:
    """Carpeta de una ejecucion (None si el id no es valido o no existe)."""
    if not exec_id or any(ch in exec_id for ch in "/\\.:"):
        return None
    folder = settings.executions_dir() / exec_id
    return folder if folder.is_dir() else None


def list_executions(limit: int = 50, since: float = 0.0) -> list[dict[str, Any]]:
    """Ejecuciones recientes (de todos: usuario, LLM y workflows), de la mas nueva a la mas vieja. Las celdas de un
    cuaderno abierto no cuentan: no se ejecutaron."""
    root = settings.executions_dir()
    if not root.is_dir():
        return []
    records = []
    for folder in sorted(root.iterdir(), reverse=True)[: max(1, limit) * 2]:
        record = settings.read_json(folder / RECORD_FILE)
        if not record or record.get("imported"):
            continue
        recent = float(record.get("ended_at") or record.get("started_at") or 0) >= since
        if recent or record.get("status") == STATUS_RUNNING:
            records.append(record)
    records.sort(key=lambda r: float(r.get("started_at") or 0), reverse=True)
    return records[:limit]


def _prune_executions() -> None:
    root = settings.executions_dir()
    folders = sorted((p for p in root.iterdir() if p.is_dir()), reverse=True) if root.is_dir() else []
    for old in folders[MAX_EXECUTIONS:]:
        shutil.rmtree(old, ignore_errors=True)


_shared: ColabSession | None = None


def shared() -> ColabSession:
    """La sesion de este proceso (un cliente del kernel por proceso)."""
    global _shared
    if _shared is None:
        _shared = ColabSession()
    return _shared


def release_shared() -> None:
    """Cierra el cliente del kernel de este proceso (la maquina y el kernel siguen para los demas). Lo usa un proceso
    de vida corta, como la CLI: el socket del cliente no lo dejaria terminar."""
    if _shared is not None:
        _shared.close()
