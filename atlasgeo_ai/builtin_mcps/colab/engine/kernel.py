# ==============================================================================
# SCRIPT_ID: colab_kernel
# DESCRIPTION: Kernel Python de la maquina de Colab (servidor Jupyter detras del proxy de Google). Conecta por
#   websocket con el cliente del paquete oficial (verificado en vivo), ejecuta codigo entregando cada salida en el
#   momento y, por la API REST de Jupyter, interrumpe o reinicia el kernel. Varios procesos (WebUI, MCP, CLI) pueden
#   conectarse al MISMO kernel con su kernel_id.
# INPUTS: {"url": "servidor Jupyter de la maquina", "token": "token del proxy (1 h)", "kernel_id": "opcional"}
# OUTPUTS: {"list": "salidas en formato nbformat (stream, display_data, execute_result, error)"}
# DEPENDENCIES: [google-colab-cli (jupyter-kernel-client), requests]
# EPSG_TARGET: n/a
# ==============================================================================
"""Conexion con el kernel de la maquina de Colab."""

from __future__ import annotations

import logging
from typing import Any, Callable

import requests

from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError

log = logging.getLogger(__name__)

PROXY_HEADER = "X-Colab-Runtime-Proxy-Token"
PROXY_PARAM = "colab-runtime-proxy-token"
CLIENT_HEADER = "X-Colab-Client-Agent"
CLIENT_AGENT = "atlasgeo-ai"
REST_TIMEOUT_S = 60

OutputHook = Callable[[dict[str, Any]], None]


class Kernel:
    """Un cliente del kernel. `token` se actualiza cuando la sesion lo renueva (el anterior sigue valido)."""

    def __init__(self, url: str, token: str, kernel_id: str | None = None,
                 runtime_factory: Callable[..., Any] | None = None) -> None:
        self.url = url.rstrip("/")
        self.token = token
        self.kernel_id = kernel_id
        self._factory = runtime_factory
        self._runtime: Any = None

    # -------------------------------------------------------------- conexion
    def _new_runtime(self) -> Any:
        if self._factory is not None:
            return self._factory(url=self.url, token=self.token, kernel_id=self.kernel_id)
        from colab_cli.runtime import ColabRuntime

        return ColabRuntime(url=self.url, token=self.token, kernel_id=self.kernel_id)

    def connect(self) -> str:
        """Abre el websocket (crea el kernel si no hay kernel_id). Devuelve el kernel_id."""
        if self._runtime is None:
            runtime = self._new_runtime()
            try:
                _ = runtime.kernel_client                 # leer la propiedad conecta y, si hace falta, crea el kernel
            except Exception as exc:  # noqa: BLE001 - red o proxy: se explica
                raise ColabError(f"No se pudo conectar con el kernel de la maquina: {exc}") from exc
            self._runtime = runtime
            self.kernel_id = runtime.kernel_id
        return str(self.kernel_id)

    def close(self) -> None:
        if self._runtime is not None:
            try:
                self._runtime.stop(shutdown_kernel=False)
            except Exception as exc:  # noqa: BLE001 - cerrar un socket caido no debe fallar
                log.debug("cierre del kernel: %s", exc)
            self._runtime = None

    # -------------------------------------------------------------- ejecucion
    def execute(self, code: str, on_output: OutputHook | None = None, idle_timeout: float | None = None) -> list[dict[str, Any]]:
        """Ejecuta `code`; `on_output` recibe cada salida nueva o actualizada. Devuelve todas las salidas finales.

        `idle_timeout`: segundos maximos sin ningun mensaje del kernel (no limita una ejecucion que sigue imprimiendo)."""
        self.connect()
        try:
            return list(self._runtime.execute_code(code, output_hook=on_output, timeout=idle_timeout))
        except TimeoutError as exc:
            raise ColabError(f"El kernel no respondio en {int(idle_timeout or 0)} s sin mensajes: {exc}") from exc
        except RuntimeError as exc:                       # conexion perdida o kernel reiniciado durante la ejecucion
            self.close()
            raise ColabError(f"Se perdio la ejecucion: {exc}") from exc

    # -------------------------------------------------------------- control por REST
    def _rest(self, method: str, path: str) -> requests.Response:
        headers = {PROXY_HEADER: self.token, CLIENT_HEADER: CLIENT_AGENT}
        try:
            return requests.request(method, f"{self.url}{path}", headers=headers, params={PROXY_PARAM: self.token},
                                    timeout=REST_TIMEOUT_S)
        except requests.RequestException as exc:
            raise ColabError(f"No se pudo contactar la maquina de Colab: {exc}") from exc

    def interrupt(self) -> None:
        if not self.kernel_id:
            raise ColabError("No hay kernel al que interrumpir.")
        resp = self._rest("POST", f"/api/kernels/{self.kernel_id}/interrupt")
        if resp.status_code not in (200, 204):
            raise ColabError(f"No se pudo interrumpir el kernel ({resp.status_code}).")

    def restart(self) -> None:
        """Reinicia el kernel (se pierden las variables) y reconecta este cliente."""
        if not self.kernel_id:
            raise ColabError("No hay kernel que reiniciar.")
        resp = self._rest("POST", f"/api/kernels/{self.kernel_id}/restart")
        if resp.status_code != 200:
            raise ColabError(f"No se pudo reiniciar el kernel ({resp.status_code}).")
        self.close()

    def alive(self) -> bool:
        """El kernel sigue existiendo en la maquina."""
        if not self.kernel_id:
            return False
        try:
            return self._rest("GET", f"/api/kernels/{self.kernel_id}").status_code == 200
        except ColabError:
            return False
