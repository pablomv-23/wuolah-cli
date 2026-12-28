"""Utilidades de portapapeles, nombres de archivo y rutas de salida."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


def is_http_url(text: str | None) -> bool:
    """Comprueba si el texto comienza con http:// o https://."""
    return bool(text and text.strip().startswith(("http://", "https://")))


def read_clipboard() -> str:
    """Lee texto del portapapeles (Wayland, X11 o macOS)."""
    commands = [
        ["wl-paste", "--no-newline"],
        ["xclip", "-o", "-selection", "clipboard"],
        ["xsel", "-ob"],
        ["pbpaste"],
    ]
    found_any = False
    for cmd in commands:
        if not shutil.which(cmd[0]):
            continue
        found_any = True
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()

    if not found_any:
        raise RuntimeError(
            "No se encontró herramienta de portapapeles "
            "(instala wl-clipboard en Wayland o xclip/xsel en X11)."
        )
    raise RuntimeError("El portapapeles está vacío o no contiene texto.")


def extract_filename(
    content_disposition: str | None,
    download_url: str,
    fallback_name: str,
    keep_prefix: bool,
) -> str:
    """Extrae un nombre de archivo seguro desde Content-Disposition o la URL."""
    candidates = [content_disposition or ""]
    query = parse_qs(urlparse(download_url).query)
    if "response-content-disposition" in query:
        candidates.extend(query["response-content-disposition"])

    filename = Path(fallback_name).name
    for header in candidates:
        match_ext = re.search(r"filename\*=UTF-8''([^;\r\n]+)", header, re.I)
        if match_ext:
            name = Path(unquote(match_ext.group(1).strip().strip('"'))).name
            if name:
                filename = name
                break
        match = re.search(r'filename="?([^";\r\n]+)"?', header, re.I)
        if match:
            name = Path(unquote(match.group(1).strip())).name
            if name:
                filename = name
                break

    if not keep_prefix and filename.startswith("wuolah-free-"):
        stripped = filename[len("wuolah-free-") :]
        if stripped:
            filename = stripped
    return filename


def resolve_destination(
    raw_output: str | None, default_filename: str, extension: str
) -> Path:
    """Resuelve la ruta final añadiendo extensión o nombre por defecto si falta."""
    if not raw_output:
        return Path.cwd() / default_filename

    expanded = os.path.expanduser(raw_output)
    is_dir_hint = expanded.endswith(("/", os.sep))
    target = Path(expanded)

    if is_dir_hint or target.is_dir():
        return target / default_filename

    if not target.suffix:
        target = target.with_name(f"{target.name}.{extension}")
    return target


def ensure_writable_destination(
    dest: Path,
    force: bool,
    extension: str,
    auto_rename: bool = False,
    reserved_paths: set[Path] | None = None,
    path_lock: threading.Lock | None = None,
) -> Path:
    """Evita sobrescribir o colisionar rutas en descargas paralelas."""

    def _is_taken(path: Path) -> bool:
        resolved = path.resolve()
        if reserved_paths is not None and resolved in reserved_paths:
            return True
        return path.exists() and not force

    def _pick_and_reserve() -> Path:
        nonlocal dest
        if auto_rename and _is_taken(dest):
            counter = 2
            while True:
                candidate = dest.with_name(f"{dest.stem} ({counter}){dest.suffix}")
                if not _is_taken(candidate):
                    dest = candidate
                    break
                counter += 1

        while _is_taken(dest):
            if not sys.stdin.isatty() or reserved_paths is not None:
                raise FileExistsError(
                    f"El archivo ya existe o está en cola: {dest} "
                    "(usa -f/--force para sobrescribir)."
                )
            choice = input(
                f"'{dest}' ya existe. ¿Sobrescribir [s], renombrar [r] o cancelar [N]? "
            ).strip().lower()
            if choice == "s":
                break
            if choice == "r":
                new_name = input("Nuevo nombre o ruta: ").strip()
                if not new_name:
                    raise RuntimeError("Descarga cancelada.")
                dest = resolve_destination(new_name, dest.name, extension)
                continue
            raise RuntimeError("Descarga cancelada.")

        if reserved_paths is not None:
            reserved_paths.add(dest.resolve())
        return dest

    if path_lock is not None:
        with path_lock:
            return _pick_and_reserve()
    return _pick_and_reserve()
