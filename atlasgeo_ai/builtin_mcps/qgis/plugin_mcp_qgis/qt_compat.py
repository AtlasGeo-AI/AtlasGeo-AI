"""Acceso a enumeraciones de QGIS y Qt con sus nombres en ambas versiones."""


def enum_member(owner, group: str, name: str):
    """Obtiene el miembro del grupo de Qt6 o su equivalente directo de Qt5."""
    scoped = getattr(owner, group, None)
    if scoped is not None:
        value = getattr(scoped, name, None)
        if value is not None:
            return value
    return getattr(owner, name)
