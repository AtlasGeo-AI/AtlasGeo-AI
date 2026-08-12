import logging

from atlas_ai.builtin_mcps import get_logger as _shared_get_logger


def get_logger(name: str) -> logging.Logger:
    return _shared_get_logger(name, server_name="spatialite")
