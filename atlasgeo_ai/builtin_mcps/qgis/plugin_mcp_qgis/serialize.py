"""Conversion de valores de QGIS/Qt a JSON (sin lanzar)."""

from qgis.PyQt.QtCore import QDate, QDateTime, Qt, QTime

_PLAIN = (int, float, str, bool, type(None))


def jsonable(value):
    """Convierte a algo serializable (QVariant NULL, enums, CRS...) sin lanzar."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    try:
        if value.isNull():  # QVariant / QDate NULL
            return None
    except AttributeError:
        pass
    if isinstance(value, (QDateTime, QDate, QTime)):
        return value.toString(Qt.DateFormat.ISODate)
    return str(value)


def enum_value(value):
    """int si el enum lo permite (QGIS 3), si no su nombre (QGIS 4)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return getattr(value, "name", None) or str(value)


def feature_attributes(feature, fields: list[str]) -> dict:
    """Atributos de una entidad: los tipos simples tal cual, el resto como texto."""
    out = {}
    for field in fields:
        value = feature[field]
        out[field] = value if isinstance(value, _PLAIN) else str(value)
    return out
