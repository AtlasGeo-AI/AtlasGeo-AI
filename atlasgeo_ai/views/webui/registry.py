"""Registro de vistas de la WebUI de AtlasGeo AI. Cada herramienta de la interfaz (dashboard, skills, mcps,
databases, workspaces, projects, system) se define como un modulo que se auto-registra con `@view(...)`.
Anadir una herramienta nueva = crear un modulo en atlasgeo_ai/views/webui/views/ y decorarlo. Sin LLM."""

from __future__ import annotations

from typing import Any, Callable

VIEWS: dict[str, dict[str, Any]] = {}
ORDER: list[str] = []


def view(key: str, label: str, icon: str, title: str, crumb: str, order: int):
    """Decorador que registra una vista de la WebUI.

    `render` recibe el estado completo (dict) y devuelve el HTML del contenido
    de la seccion (fragmento). `key` es un slug unico usado en la URL y el nav.
    """

    def deco(render: Callable[[dict[str, Any]], str]) -> Callable:
        VIEWS[key] = {
            "key": key,
            "label": label,
            "icon": icon,
            "title": title,
            "crumb": crumb,
            "order": order,
            "render": render,
        }
        ORDER.append(key)
        ORDER.sort(key=lambda k: VIEWS[k]["order"])
        return render

    return deco


def _load_views() -> None:
    """Importa el paquete de vistas (cada modulo se registra al importarse): el registro no depende de que otro modulo
    lo haya importado antes. Una vez cargado, Python lo devuelve de su cache."""
    import atlasgeo_ai.views.webui.views  # noqa: F401


def all_views() -> list[dict[str, Any]]:
    _load_views()
    return [VIEWS[k] for k in ORDER]


def render(key: str, state: dict[str, Any]) -> str:
    _load_views()
    info = VIEWS.get(key)
    if info is None:
        raise KeyError(f"vista no registrada: {key}")
    return info["render"](state)


def icons() -> dict[str, str]:
    _load_views()
    return {k: VIEWS[k]["icon"] for k in ORDER}