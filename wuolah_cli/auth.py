"""Gestión de tokens JWT (accessToken 24h y refreshToken 30d)."""

from __future__ import annotations

import base64
import datetime
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import requests

from .config import (
    MACHINE_ID_FILE,
    REFRESH_FILE,
    REFRESH_URL,
    TOKEN_FILE,
    USER_AGENT,
)
from .files import read_clipboard


def normalize_token(raw: str) -> str:
    """Limpia espacios, comillas y prefijo 'Bearer ' de un token JWT."""
    token = raw.strip().strip('"').strip("'")
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    return token


def decode_jwt_payload(token: str) -> dict[str, Any] | None:
    """Decodifica el payload base64 de un JWT sin verificar firma."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def write_secret_file(path: Path, value: str) -> None:
    """Guarda un secreto en disco con permisos restringidos (700/600)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    path.write_text(value + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def get_machine_id() -> str:
    """Obtiene o genera un UUID4 persistente para esta instalación."""
    if MACHINE_ID_FILE.is_file():
        existing = MACHINE_ID_FILE.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    new_id = str(uuid.uuid4())
    write_secret_file(MACHINE_ID_FILE, new_id)
    return new_id


def is_jwt_valid(token: str, margin_seconds: int = 60) -> bool:
    """Comprueba si un JWT tiene fecha exp válida con un margen de seguridad."""
    payload = decode_jwt_payload(token)
    if not payload:
        return False
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)):
        return True
    return time.time() + margin_seconds < exp


def resolve_token(cli_token: str | None) -> tuple[str | None, str | None]:
    """Obtiene el accessToken activo y su origen según prioridad."""
    if cli_token:
        return normalize_token(cli_token), "--token"
    env_token = os.environ.get("WUOLAH_TOKEN")
    if env_token:
        return normalize_token(env_token), "WUOLAH_TOKEN"
    if TOKEN_FILE.is_file():
        saved = normalize_token(TOKEN_FILE.read_text(encoding="utf-8"))
        if saved:
            return saved, str(TOKEN_FILE)
    return None, None


def read_saved_refresh_token() -> str | None:
    """Lee el refreshToken guardado si existe."""
    if not REFRESH_FILE.is_file():
        return None
    saved = normalize_token(REFRESH_FILE.read_text(encoding="utf-8"))
    return saved or None


def print_token_info(token: str, source: str, label: str = "Access token") -> None:
    """Muestra información básica y caducidad del token JWT."""
    payload = decode_jwt_payload(token)
    if not payload:
        print(f"[{label}] Origen: {source} (no parece un JWT válido)", file=sys.stderr)
        return
    exp = payload.get("exp")
    email = payload.get("email")
    uid = payload.get("id", "?")
    cuenta = f"{email} (id={uid})" if email else f"id={uid}"
    print(f"[{label}]")
    print(f"  Origen : {source}")
    print(f"  Cuenta : {cuenta}")
    if isinstance(exp, (int, float)):
        exp_dt = datetime.datetime.fromtimestamp(exp).astimezone()
        remaining = exp - time.time()
        if remaining <= 0:
            estado = (
                f"CADUCADO hace {int(-remaining // 3600)}h "
                f"{int((-remaining % 3600) // 60)}m"
            )
        else:
            days, rem_sec = divmod(int(remaining), 86400)
            hours, rem_sec = divmod(rem_sec, 3600)
            mins = rem_sec // 60
            time_str = f"{days}d {hours}h {mins}m" if days else f"{hours}h {mins}m"
            estado = f"válido ({time_str} restantes)"
        print(f"  Caduca : {exp_dt.strftime('%Y-%m-%d %H:%M:%S %Z')} [{estado}]")


def save_secret_command(raw_arg: str, target_file: Path, label: str) -> int:
    """Guarda un JWT (accessToken o refreshToken) en archivo con permisos 600."""
    if raw_arg == "__FROM_CLIPBOARD_OR_PROMPT__":
        raw_value = ""
        try:
            clip = normalize_token(read_clipboard())
            if decode_jwt_payload(clip):
                raw_value = clip
                print(f"{label} detectado en el portapapeles.")
        except RuntimeError:
            pass
        if not raw_value:
            raw_value = input(f"Pega el {label} JWT: ")
    else:
        raw_value = raw_arg

    token = normalize_token(raw_value)
    if not decode_jwt_payload(token):
        print("Error: el texto indicado no es un JWT válido.", file=sys.stderr)
        return 1

    write_secret_file(target_file, token)
    print(f"{label} guardado en {target_file}")
    print_token_info(token, str(target_file), label=label)
    return 0


def refresh_access_token(
    session: requests.Session,
    refresh_token: str,
    timeout: int,
    verbose: bool,
) -> str:
    """Renueva accessToken (y refreshToken si rota) llamando a POST /login/refresh."""
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": "https://wuolah.com",
        "Referer": "https://wuolah.com/",
        "User-Agent": USER_AGENT,
    }
    resp = session.post(
        REFRESH_URL,
        json={"refreshToken": refresh_token},
        headers=headers,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    new_access = normalize_token(str(data.get("accessToken") or ""))
    if not decode_jwt_payload(new_access):
        raise RuntimeError(f"Respuesta inesperada de /login/refresh: {data}")
    write_secret_file(TOKEN_FILE, new_access)

    new_refresh = data.get("refreshToken")
    if isinstance(new_refresh, str) and decode_jwt_payload(normalize_token(new_refresh)):
        write_secret_file(REFRESH_FILE, normalize_token(new_refresh))

    if verbose:
        print("[auth] Access token renovado automáticamente via /login/refresh.")
    return new_access


def ensure_active_token(
    session: requests.Session,
    cli_token: str | None,
    timeout: int,
    verbose: bool,
    force_refresh: bool = False,
) -> tuple[str, str]:
    """Devuelve un accessToken vigente, renovándolo con refreshToken si hace falta."""
    if (cli_token or os.environ.get("WUOLAH_TOKEN")) and not force_refresh:
        tok, src = resolve_token(cli_token)
        assert tok is not None and src is not None
        return tok, src

    token, source = resolve_token(None)
    if not force_refresh and token and source and is_jwt_valid(token, margin_seconds=60):
        return token, source

    refresh_token = read_saved_refresh_token()
    if refresh_token and is_jwt_valid(refresh_token, margin_seconds=0):
        new_access = refresh_access_token(
            session, refresh_token, timeout=timeout, verbose=verbose
        )
        return new_access, str(TOKEN_FILE)

    if force_refresh:
        raise RuntimeError(
            "No hay un refreshToken válido guardado.\n"
            "Cópialo de DevTools (cookie 'refreshToken') y ejecuta: wuolah --set-refresh"
        )

    if token is None:
        raise RuntimeError(
            "No tienes ningún token configurado todavía.\n"
            "Copia la cookie 'refreshToken' desde wuolah.com en tu navegador y ejecuta:\n"
            "  wuolah --set-refresh"
        )

    raise RuntimeError(
        "Tu accessToken y refreshToken han caducado.\n"
        "Copia de nuevo la cookie 'refreshToken' desde wuolah.com y ejecuta:\n"
        "  wuolah --set-refresh"
    )


def check_jwt_expiration(token: str) -> None:
    """Advierte si el token JWT ya ha caducado."""
    payload = decode_jwt_payload(token)
    if not payload:
        return
    exp = payload.get("exp")
    if isinstance(exp, (int, float)) and time.time() >= exp:
        print(
            "[!] Aviso: el token ha caducado. "
            "Guarda tu cookie 'refreshToken' (30 días) con: wuolah --set-refresh",
            file=sys.stderr,
        )
