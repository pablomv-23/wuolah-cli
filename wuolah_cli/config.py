"""Constantes, rutas locales y endpoints de wuolah."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def get_state_dir() -> Path:
    """Devuelve el directorio de estado persistente según el sistema operativo."""
    override = os.environ.get("WUOLAH_STATE_DIR")
    if override:
        return Path(os.path.expanduser(override))
    if sys.platform == "win32":
        base = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
        return base / "wuolah" / "state"
    return Path.home() / ".local" / "state" / "wuolah"


def get_share_dir() -> Path:
    """Devuelve el directorio de recursos compartidos según el sistema operativo."""
    if sys.platform == "win32":
        base = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
        return base / "wuolah" / "app"
    return Path.home() / ".local" / "share" / "wuolah"


STATE_DIR = get_state_dir()
TOKEN_FILE = STATE_DIR / "token"
REFRESH_FILE = STATE_DIR / "refresh_token"
MACHINE_ID_FILE = STATE_DIR / "machine_id"
HISTORY_FILE = STATE_DIR / "history.json"

_LOCAL_CLEANER = Path(__file__).resolve().parent.parent / "cleaner" / "clean.mjs"
_INSTALLED_CLEANER = get_share_dir() / "cleaner" / "clean.mjs"
CLEANER_SCRIPT = _LOCAL_CLEANER if _LOCAL_CLEANER.is_file() else _INSTALLED_CLEANER

AD_UNITS = [
    "a-pdf-download",
    "a-pdf-download-titlepage",
    "a-pdf-download-exclusive",
    "a-pdf-download-cover",
    "a-pdf-download-footer",
    "a-pdf-download-frame",
    "pdf-download-ia-powered-by",
    "a-pdf-download-fallback-titlepage",
    "a-pdf-download-fallback-cover",
    "a-pdf-download-fallback-frame",
    "a-pdf-download-fallback-footer",
]

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
)
SEC_CH_UA = '"Google Chrome";v="159", "Not/A)Brand";v="8", "Chromium";v="159"'

WUOLADS_URL = "https://wuolads-api.wuolahservices.com/v2/a-d-s"
DOWNLOAD_URL = "https://api.wuolah.com/v2/download"
REFRESH_URL = "https://api.wuolah.com/login/refresh"
