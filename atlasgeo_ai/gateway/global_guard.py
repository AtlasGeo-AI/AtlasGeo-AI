# ==============================================================================
# SCRIPT_ID: gateway_global_guard
# DESCRIPTION: Defensa en profundidad para BDs GLOBALES (registradas, fuera de los workspaces activos):
#   mensaje de rechazo uniforme, respaldo automatico previo a cualquier escritura confirmada (API backup de
#   SQLite: consistente aun con WAL) con rotacion, y bitacora de auditoria (JSONL) de cada escritura global.
#   El respaldo nunca bloquea la escritura confirmada por el usuario, pero si no se pudo hacer se informa.
# INPUTS: {"db_path": "str ruta .gpkg/.sqlite", "tool": "str"}
# OUTPUTS: {"backup": "dict {ruta|omitido, motivo}", "audit": "linea JSONL en ~/.atlasgeo/logs/global_db_audit.log"}
# DEPENDENCIES: [sqlite3, atlasgeo_ai.paths]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.core.logs import redact
from atlasgeo_ai.paths import db_backups_dir, logs_dir

MAX_BACKUP_BYTES = 2 * 1024**3          # por encima no se copia (tardaria minutos): se avisa y se sigue
KEEP_BACKUPS = 3                         # respaldos conservados por BD


def refusal(tool: str, label: str, what: str = "modificaria") -> str:
    return (
        f"[gateway] {tool} NO se ejecuto: '{label}' es una BD GLOBAL (no esta dentro de un workspace activo) y no se "
        f"modifica salvo que el usuario lo pida. Si lo pidio, dile que base y que {what} y, solo con su confirmacion "
        "explicita, repite con confirm_global_write=true (se hara un respaldo automatico antes). Para trabajar sin "
        "tocarla, extrae lo que necesitas a una BD del workspace."
    )


def backups_dir() -> Path:
    return db_backups_dir()


def _backup_sync(db_path: Path) -> dict[str, Any]:
    if not db_path.is_file():
        return {"omitido": True, "motivo": "no es un archivo (no se respalda)"}
    size = db_path.stat().st_size
    if size > MAX_BACKUP_BYTES:
        return {"omitido": True, "motivo": f"la base pesa {size / 1024**3:.1f} GB (> {MAX_BACKUP_BYTES // 1024**3} GB): sin respaldo automatico"}
    folder = backups_dir()
    folder.mkdir(parents=True, exist_ok=True)
    # El prefijo lleva un hash de la ruta: dos bases con el mismo nombre en carpetas distintas (o `vias` y `vias-2024`)
    # no comparten ni se borran los respaldos.
    prefix = f"{db_path.stem}-{hashlib.sha1(str(db_path.resolve()).lower().encode()).hexdigest()[:8]}-"
    dest = folder / f"{prefix}{time.strftime('%Y%m%d-%H%M%S')}{db_path.suffix}"
    part = dest.with_name(dest.name + ".part")
    try:
        src = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(part)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        os.replace(part, dest)
    except BaseException:       # un respaldo a medias no se queda ni cuenta como respaldo
        part.unlink(missing_ok=True)
        raise
    olds = sorted(folder.glob(f"{prefix}*{db_path.suffix}"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in olds[KEEP_BACKUPS:]:
        try:
            old.unlink()
        except OSError:
            pass
    return {"ruta": str(dest), "bytes": dest.stat().st_size}


async def backup(db_path: str | Path) -> dict[str, Any]:
    """Respalda la BD antes de escribirla. Nunca lanza: devuelve ``{"omitido": True, "motivo": ...}`` si no pudo."""
    try:
        return await asyncio.to_thread(_backup_sync, Path(db_path))
    except Exception as exc:  # noqa: BLE001 - el respaldo no debe tumbar una escritura ya confirmada
        return {"omitido": True, "motivo": f"{type(exc).__name__}: {exc}"}


def audit(event: str, **fields: Any) -> None:
    """Una linea JSON por escritura global en ~/.atlasgeo/logs/global_db_audit.log (SQL recortado)."""
    try:
        sql = fields.get("sql")
        if isinstance(sql, str) and len(sql) > 500:
            fields["sql"] = sql[:500] + "..."
        folder = logs_dir()
        folder.mkdir(parents=True, exist_ok=True)
        record = redact({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields})
        line = json.dumps(record, ensure_ascii=False, default=str)
        with (folder / "global_db_audit.log").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
