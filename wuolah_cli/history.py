"""Historial local de descargas para evitar duplicados y detectar actualizaciones."""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from .config import HISTORY_FILE
from .metadata import DocumentContext

_HISTORY_LOCK = threading.Lock()


def _parse_iso(ts: str | None) -> datetime.datetime | None:
    if not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_iso(ts: str | None) -> str:
    dt = _parse_iso(ts)
    if dt is None:
        return "?"
    return dt.astimezone().strftime("%Y-%m-%d %H:%M")


def load_history() -> dict[str, dict[str, Any]]:
    """Carga el índice de descargas desde history.json."""
    if not HISTORY_FILE.is_file():
        return {}
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_history(data: dict[str, dict[str, Any]]) -> None:
    """Guarda el historial de forma atómica con permisos privados."""
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(HISTORY_FILE.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(
        dir=HISTORY_FILE.parent, prefix=".history.", suffix=".tmp"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, HISTORY_FILE)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def get_entry(file_id: int) -> dict[str, Any] | None:
    """Devuelve la entrada guardada para un fileId si existe."""
    entry = load_history().get(str(file_id))
    return entry if isinstance(entry, dict) else None


def is_remote_newer(entry: dict[str, Any], remote_updated_at: str | None) -> bool:
    """Indica si el documento remoto tiene un updatedAt más reciente que el local."""
    remote_dt = _parse_iso(remote_updated_at)
    local_dt = _parse_iso(entry.get("updatedAt"))
    if remote_dt is None or local_dt is None:
        return False
    return remote_dt > local_dt


def record_download(ctx: DocumentContext, dest: Path) -> None:
    """Registra o actualiza un archivo descargado en el historial."""
    resolved = dest.resolve()
    size = resolved.stat().st_size if resolved.is_file() else 0
    with _HISTORY_LOCK:
        data = load_history()
        data[str(ctx.file_id)] = {
            "fileId": ctx.file_id,
            "path": str(resolved),
            "subject": ctx.subject_name,
            "updatedAt": ctx.updated_at,
            "downloadedAt": datetime.datetime.now()
            .astimezone()
            .isoformat(timespec="seconds"),
            "sizeBytes": size,
        }
        save_history(data)


def check_duplicate(
    ctx: DocumentContext, force: bool, allow_prompt: bool = True
) -> bool:
    """Comprueba si el fileId ya fue descargado. Devuelve True si se debe descargar."""
    if force:
        return True

    with _HISTORY_LOCK:
        entry = get_entry(ctx.file_id)
    if not entry:
        return True

    saved_path = Path(str(entry.get("path") or ""))
    if not saved_path.is_file():
        return True

    if is_remote_newer(entry, ctx.updated_at):
        print(
            f"[!] Hay una versión más reciente en Wuolah "
            f"(actualizada: {_format_iso(ctx.updated_at)}, "
            f"local: {_format_iso(entry.get('updatedAt'))})."
        )
        print(f"    Archivo local: {saved_path}")
        if not allow_prompt or not sys.stdin.isatty():
            print("    Usa -f/--force para actualizar en modo no interactivo.")
            return False
        choice = input("¿Descargar la versión actualizada? [S/n] ").strip().lower()
        return choice in ("", "s", "si", "sí", "y", "yes")

    print(
        f"[historial] Ya descargaste este archivo (fileId={ctx.file_id}): {saved_path}"
    )
    if not allow_prompt or not sys.stdin.isatty():
        print("            Se omite la descarga (usa -f/--force para repetir).")
        return False

    choice = input("¿Volver a descargar igualmente? [s/N] ").strip().lower()
    return choice in ("s", "si", "sí", "y", "yes")


def print_history(query: str | None = None) -> None:
    """Muestra las descargas registradas, opcionalmente filtradas por texto."""
    data = load_history()
    if not data:
        print("El historial de descargas está vacío.")
        return

    items = sorted(
        data.values(),
        key=lambda item: str(item.get("downloadedAt") or ""),
        reverse=True,
    )
    needle = query.lower().strip() if query else ""
    shown = 0
    for item in items:
        subject = str(item.get("subject") or "")
        path_str = str(item.get("path") or "")
        file_id = str(item.get("fileId") or "")
        if (
            needle
            and needle not in subject.lower()
            and needle not in path_str.lower()
            and needle not in file_id
        ):
            continue
        shown += 1
        exists_tag = "" if Path(path_str).is_file() else " [no encontrado en disco]"
        when = _format_iso(item.get("downloadedAt"))
        print(f"- [{when}] fileId={file_id} | {subject or '-'}")
        print(f"  {path_str}{exists_tag}")

    if shown == 0:
        print(f"No hay entradas en el historial que coincidan con '{query}'.")


def clear_history() -> int:
    """Elimina el historial guardado."""
    if not HISTORY_FILE.exists():
        print("El historial ya estaba vacío.")
        return 0
    HISTORY_FILE.unlink()
    print(f"Historial eliminado ({HISTORY_FILE}).")
    return 0
