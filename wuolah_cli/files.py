"""Utilidades de portapapeles, nombres de archivo y rutas de salida."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

_WINDOWS_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def is_http_url(text: str | None) -> bool:
    """Comprueba si el texto comienza con http:// o https://."""
    return bool(text and text.strip().startswith(("http://", "https://")))


def _read_clipboard_windows_powershell() -> str | None:
    for exe in ("powershell", "pwsh"):
        found = shutil.which(exe)
        if not found:
            continue
        res = subprocess.run(
            [
                found,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; Get-Clipboard -Raw",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode == 0:
            return res.stdout.strip()
    return None


def _read_clipboard_windows() -> str:
    """Lee texto Unicode del portapapeles en Windows mediante Win32 API."""
    from ctypes import wintypes

    cf_unicodetext = 13
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.03)

    if not opened:
        ps_text = _read_clipboard_windows_powershell()
        if ps_text is not None:
            if ps_text:
                return ps_text
            raise RuntimeError("El portapapeles está vacío o no contiene texto.")
        raise RuntimeError("No se pudo abrir el portapapeles en Windows.")

    try:
        if not user32.IsClipboardFormatAvailable(cf_unicodetext):
            raise RuntimeError("El portapapeles está vacío o no contiene texto.")
        handle = user32.GetClipboardData(cf_unicodetext)
        if not handle:
            raise RuntimeError("El portapapeles está vacío o no contiene texto.")
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            raise RuntimeError("No se pudo leer el contenido del portapapeles.")
        try:
            text = ctypes.wstring_at(ptr).strip()
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()

    if not text:
        raise RuntimeError("El portapapeles está vacío o no contiene texto.")
    return text


def read_clipboard() -> str:
    """Lee texto del portapapeles (Windows, Wayland, X11 o macOS)."""
    if sys.platform == "win32":
        return _read_clipboard_windows()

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
        res = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()

    if not found_any:
        raise RuntimeError(
            "No se encontró herramienta de portapapeles "
            "(instala wl-clipboard en Wayland o xclip/xsel en X11)."
        )
    raise RuntimeError("El portapapeles está vacío o no contiene texto.")


def sanitize_filename(
    filename: str, fallback: str = "archivo.pdf", windows_safe: bool | None = None
) -> str:
    """Normaliza el nombre base y sustituye caracteres prohibidos en Windows."""
    clean = Path(filename).name.strip()
    use_win_rules = (os.name == "nt") if windows_safe is None else windows_safe
    if use_win_rules:
        clean = _WINDOWS_INVALID_CHARS.sub("-", clean)
        clean = clean.rstrip(". ").strip()
        if not clean:
            clean = Path(fallback).name
        stem = Path(clean).stem
        suffix = Path(clean).suffix
        if stem.upper() in _WINDOWS_RESERVED_NAMES:
            clean = f"_{stem}{suffix}"
    return clean or Path(fallback).name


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
    return sanitize_filename(filename, fallback=fallback_name)


def resolve_destination(
    raw_output: str | None, default_filename: str, extension: str
) -> Path:
    """Resuelve la ruta final añadiendo extensión o nombre por defecto si falta."""
    safe_default = sanitize_filename(default_filename)
    if not raw_output:
        return Path.cwd() / safe_default

    expanded = os.path.expanduser(os.path.expandvars(raw_output))
    is_dir_hint = expanded.endswith(("/", "\\", os.sep))
    target = Path(expanded)

    if is_dir_hint or target.is_dir():
        return target / safe_default

    if not target.suffix:
        target = target.with_name(f"{target.name}.{extension}")
    if os.name == "nt":
        target = target.with_name(sanitize_filename(target.name, fallback=safe_default))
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
