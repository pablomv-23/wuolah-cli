"""Integración de escritorio (descarga rápida por atajo y notificaciones)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from .api import DownloadOptions, download_document
from .auth import check_jwt_expiration, ensure_active_token
from .files import is_http_url, read_clipboard
from .history import get_entry, is_remote_newer
from .metadata import DocumentContext, fetch_context_from_url


def _find_omarchy_cmd(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    candidate = Path("/usr/share/omarchy/bin") / name
    if candidate.is_file():
        return str(candidate)
    return None


def _open_cmd(path: Path) -> list[str]:
    if sys.platform == "win32":
        return ["cmd", "/c", "start", "", str(path)]
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    return [opener, str(path)]


def _open_detached(path: Path) -> None:
    if sys.platform == "win32" and hasattr(os, "startfile"):
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    subprocess.Popen(
        _open_cmd(path),
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def notify(
    headline: str,
    description: str = "",
    urgency: str = "low",
    actions: list[tuple[str, list[str]]] | None = None,
    replace_id: int | None = None,
    print_id: bool = False,
    transient: bool = False,
) -> int | None:
    """Envía o actualiza una notificación de escritorio con Omarchy o notify-send."""
    omarchy_notify = _find_omarchy_cmd("omarchy-notification-send")
    if omarchy_notify:
        cmd = [omarchy_notify, "--app-name", "wuolah", "-u", urgency]
        if transient:
            cmd.append("--transient")
        if replace_id is not None:
            cmd.extend(["-r", str(replace_id)])
        if print_id:
            cmd.append("-p")
        cmd.append(headline)
        if description:
            cmd.append(description)
        if actions:
            for label, argv in actions[:3]:
                cmd.extend(["--action", label, *argv])
        res = subprocess.run(
            cmd,
            capture_output=print_id,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if print_id and res.returncode == 0:
            raw = res.stdout.strip()
            if raw.isdigit():
                return int(raw)
        return None

    notify_send = shutil.which("notify-send")
    if notify_send:
        cmd = [notify_send, "--app-name", "wuolah", "-u", urgency]
        if transient:
            cmd.extend(["-t", "1500"])
        if replace_id is not None:
            cmd.extend(["-r", str(replace_id)])
        if print_id:
            cmd.append("-p")
        cmd.append(headline)
        if description:
            cmd.append(description)
        res = subprocess.run(
            cmd,
            capture_output=print_id,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if print_id and res.returncode == 0:
            raw = res.stdout.strip()
            if raw.isdigit():
                return int(raw)
    return None


def dismiss_notifications(summary_substring: str) -> None:
    """Cierra en pantalla las notificaciones de Omarchy cuyo título contenga el texto."""
    omarchy_shell = _find_omarchy_cmd("omarchy-shell")
    if not omarchy_shell:
        return
    env = os.environ.copy()
    env.setdefault("OMARCHY_PATH", "/usr/share/omarchy")
    subprocess.run(
        [omarchy_shell, "-q", "notifications", "dismiss", summary_substring],
        env=env,
        check=False,
    )


def _is_wuolah_url(text: str) -> bool:
    if not is_http_url(text):
        return False
    host = urlparse(text).netloc.lower()
    return host == "wuolah.com" or host.endswith(".wuolah.com")


def _get_windows_shell_folder(value_name: str) -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        subkey = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            raw, _ = winreg.QueryValueEx(key, value_name)
        if isinstance(raw, str) and raw.strip():
            expanded = Path(os.path.expandvars(raw.strip()))
            if expanded != Path.home():
                return expanded
    except OSError:
        return None
    return None


def _get_xdg_dir(kind: str) -> Path | None:
    if sys.platform == "win32":
        win_keys = {
            "DOWNLOAD": "{374DE290-123F-4565-9164-39C4925E467B}",
            "DOCUMENTS": "Personal",
        }
        key_name = win_keys.get(kind)
        return _get_windows_shell_folder(key_name) if key_name else None

    xdg_user_dir = shutil.which("xdg-user-dir")
    if not xdg_user_dir:
        return None
    res = subprocess.run(
        [xdg_user_dir, kind],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    raw = res.stdout.strip()
    if res.returncode == 0 and raw:
        candidate = Path(raw)
        if candidate != Path.home():
            return candidate
    return None


def _get_downloads_dir() -> Path:
    xdg_dl = _get_xdg_dir("DOWNLOAD")
    if xdg_dl:
        return xdg_dl
    downloads = Path.home() / "Downloads"
    if not downloads.is_dir() and (Path.home() / "Descargas").is_dir():
        return Path.home() / "Descargas"
    return downloads


def _format_display_path(path: Path) -> str:
    try:
        return f"~{os.sep}{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)


def _build_folder_choices() -> list[tuple[str, Path]]:
    """Construye una lista genérica de carpetas sugeridas para el modo --tui."""
    downloads = _get_downloads_dir()
    choices: list[tuple[str, Path]] = [
        (f"{_format_display_path(downloads)} (por defecto)", downloads)
    ]
    seen = {downloads}

    candidates = [
        _get_xdg_dir("DOCUMENTS"),
        Path.home() / "Documents",
        Path.home() / "Documentos",
        Path.cwd(),
    ]
    for candidate in candidates:
        if (
            candidate
            and candidate not in seen
            and candidate != Path.home()
            and candidate.is_dir()
        ):
            seen.add(candidate)
            choices.append((_format_display_path(candidate), candidate))

    return choices[:10]


def run_hotkey() -> int:
    """Descarga directa a Descargas/Downloads desde el portapapeles sin abrir ventana."""
    try:
        clip = read_clipboard()
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        notify("Wuolah", str(exc), urgency="normal", transient=True)
        time.sleep(1.5)
        dismiss_notifications("Wuolah")
        return 1

    if not _is_wuolah_url(clip):
        msg = "Copia primero una URL de Wuolah en el navegador."
        print(f"Error: {msg}", file=sys.stderr)
        notify("Wuolah", msg, urgency="normal", transient=True)
        time.sleep(1.5)
        dismiss_notifications("Wuolah")
        return 1

    toast_id = notify(
        "Wuolah",
        "Obteniendo datos del apunte...",
        urgency="low",
        print_id=True,
        transient=True,
    )

    with requests.Session() as session:
        try:
            token, _ = ensure_active_token(
                session, None, timeout=30, verbose=False
            )
            ctx = fetch_context_from_url(session, clip, timeout=30, verbose=False)

            downloads_dir = _get_downloads_dir()
            raw_output = f"{downloads_dir}{os.sep}"
            force = False
            auto_rename = True
            label = ctx.subject_name or f"fileId {ctx.file_id}"
            status_text = f"Descargando ({label})..."

            entry = get_entry(ctx.file_id)
            if entry:
                saved_path = Path(str(entry.get("path") or ""))
                if saved_path.is_file():
                    if not is_remote_newer(entry, ctx.updated_at):
                        notify(
                            "Wuolah: ya descargado",
                            _format_display_path(saved_path),
                            urgency="low",
                            replace_id=toast_id,
                            transient=True,
                            actions=[
                                ("Abrir PDF", _open_cmd(saved_path)),
                                ("Carpeta", _open_cmd(saved_path.parent)),
                            ],
                        )
                        time.sleep(2.0)
                        dismiss_notifications("Wuolah")
                        return 0
                    status_text = f"Actualizando ({label})..."
                    raw_output = str(saved_path)
                    force = True
                    auto_rename = False

            notify(
                "Wuolah",
                status_text,
                urgency="low",
                replace_id=toast_id,
                transient=True,
            )

            opts = DownloadOptions(
                raw_output=raw_output,
                force=force,
                keep_prefix=False,
                clean_ads=True,
                use_history=True,
                check_history=False,
                auto_rename=auto_rename,
                timeout=30,
                verbose=False,
            )
            dest = download_document(
                session=session,
                token=token,
                page_url=clip,
                file_id=None,
                opts=opts,
                ctx=ctx,
            )
            if dest is None:
                dismiss_notifications("Wuolah")
                return 0

            size_mb = dest.stat().st_size / (1024 * 1024)
            notify(
                "Wuolah descargado",
                f"{dest.name} ({size_mb:.2f} MB)",
                urgency="low",
                replace_id=toast_id,
                transient=True,
                actions=[
                    ("Abrir PDF", _open_cmd(dest)),
                    ("Carpeta", _open_cmd(dest.parent)),
                ],
            )
            time.sleep(1.0)
            dismiss_notifications("Wuolah")
            return 0
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "?"
            notify(
                "Error en Wuolah",
                f"HTTP {status}: {exc}",
                urgency="critical",
                replace_id=toast_id,
            )
            return 1
        except Exception as exc:
            notify(
                "Error en Wuolah",
                str(exc),
                urgency="critical",
                replace_id=toast_id,
            )
            return 1


def _prompt_destination(ctx: DocumentContext) -> str:
    choices = _build_folder_choices()
    print(f"\nAsignatura : {ctx.subject_name or '-'}")
    print(f"Archivo ID : {ctx.file_id}\n")
    print("Carpetas:")
    for idx, (label, _) in enumerate(choices):
        print(f"  [{idx}] {label}")

    raw_folder = input("\nCarpeta [0] (o escribe otra ruta): ").strip()
    if not raw_folder:
        chosen_dir = choices[0][1]
    elif raw_folder.isdigit() and int(raw_folder) < len(choices):
        chosen_dir = choices[int(raw_folder)][1]
    else:
        chosen_dir = Path(os.path.expanduser(os.path.expandvars(raw_folder)))

    raw_name = input("Nombre (Enter = automático limpio, sin .pdf): ").strip()
    if not raw_name:
        return f"{chosen_dir}{os.sep}"
    return str(chosen_dir / raw_name)


def _handle_tui_duplicate(ctx: DocumentContext, opts: DownloadOptions) -> bool:
    """Comprueba en TUI si ya existe el archivo y ofrece abrirlo o actualizar."""
    if opts.force or not opts.use_history or not opts.check_history:
        return True

    entry = get_entry(ctx.file_id)
    if not entry:
        return True

    saved_path = Path(str(entry.get("path") or ""))
    if not saved_path.is_file():
        return True

    print(f"\nAsignatura : {ctx.subject_name or '-'}")
    print(f"Archivo ID : {ctx.file_id}")

    if is_remote_newer(entry, ctx.updated_at):
        print("\n[!] Hay una versión más reciente en Wuolah.")
        print(f"    Local: {saved_path}")
        choice = (
            input(
                "\n[S/Enter] Actualizar en misma ruta  [N] Elegir ruta  "
                "[O] Abrir actual  [C] Cancelar: "
            )
            .strip()
            .lower()
        )
        if choice in ("", "s", "si", "sí"):
            opts.check_history = False
            opts.force = True
            opts.raw_output = str(saved_path)
            return True
        if choice == "n":
            opts.check_history = False
            return True
        if choice == "o":
            _open_detached(saved_path)
        return False

    print(f"\n[historial] Ya descargaste este archivo en:\n  {saved_path}")
    choice = (
        input("\n[A] Abrir PDF  [R] Re-descargar  [Enter] Cerrar: ")
        .strip()
        .lower()
    )
    if choice == "a":
        _open_detached(saved_path)
        return False
    if choice == "r":
        opts.check_history = False
        return True
    return False


def run_tui(page_url: str, opts: DownloadOptions) -> int:
    """Flujo interactivo para elegir carpeta/nombre y descargar."""
    print("Conectando con Wuolah...")
    with requests.Session() as session:
        try:
            token, _ = ensure_active_token(
                session,
                opts.cli_token,
                timeout=opts.timeout,
                verbose=opts.verbose,
            )
            check_jwt_expiration(token)
            ctx = fetch_context_from_url(
                session, page_url, opts.timeout, verbose=False
            )
            if not _handle_tui_duplicate(ctx, opts):
                return 0
            if opts.raw_output is None:
                opts.raw_output = _prompt_destination(ctx)
            print()
            dest = download_document(
                session=session,
                token=token,
                page_url=page_url,
                file_id=None,
                opts=opts,
                ctx=ctx,
            )
            if dest is None:
                return 0
            size_mb = dest.stat().st_size / (1024 * 1024)
            notify(
                "Wuolah descargado",
                f"{dest.name} ({size_mb:.2f} MB)",
                urgency="low",
                actions=[
                    ("Abrir PDF", _open_cmd(dest)),
                    ("Carpeta", _open_cmd(dest.parent)),
                ],
            )
            return 0
        except requests.HTTPError as exc:
            resp = exc.response
            body = resp.text[:300] if resp is not None else ""
            status = resp.status_code if resp is not None else "?"
            msg = f"HTTP {status}: {exc}\n{body}".strip()
            print(f"\nError: {msg}", file=sys.stderr)
            notify("Error al descargar de Wuolah", f"HTTP {status}", urgency="critical")
            if sys.stdin.isatty():
                input("\nPulsa Enter para cerrar...")
            return 1
        except Exception as exc:
            msg = str(exc)
            print(f"\nError: {msg}", file=sys.stderr)
            notify("Error al descargar de Wuolah", msg, urgency="critical")
            if sys.stdin.isatty():
                input("\nPulsa Enter para cerrar...")
            return 1
