import os
import sys
import logging
from logging.handlers import RotatingFileHandler
from atlas_ai.builtin_mcps import get_logger as _shared_get_logger, DIR_LOG


def get_logger(name: str) -> logging.Logger:
    return _shared_get_logger(name, server_name="qgis")