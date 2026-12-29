"""Interfaz de línea de comandos (CLI) para wuolah."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import requests

from .api import DownloadOptions, download_document
from .auth import (
    check_jwt_expiration,
    ensure_active_token,
    print_token_info,
    read_saved_refresh_token,
    resolve_token,
    save_secret_command,
)
from .batch import run_batch
from .config import REFRESH_FILE, TOKEN_FILE
from .desktop import run_hotkey, run_tui
from .files import is_http_url, read_clipboard
from .history import clear_history, print_history


def build_parser() -> argparse.ArgumentParser:
    """Define los argumentos y opciones del CLI."""
    parser = argparse.ArgumentParser(
        prog="wuolah",
        description="Descarga y limpia apuntes de Wuolah desde la terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Ejemplos rápidos:\n"
            '  wuolah "https://wuolah.com/apuntes/..."\n'
            '  wuolah "https://wuolah.com/apuntes/..." "Tema 4"\n'
            '  wuolah -p "Tema 4"         # pega la URL del portapapeles y renombra\n'
            "  wuolah -p -i               # pega del portapapeles y pregunta el nombre\n"
            '  wuolah <url> ./Apuntes/    # guarda dentro de la carpeta indicada\n'
            "  wuolah -b urls.txt -j 3    # lote en paralelo\n"
            "  wuolah --set-refresh       # guarda la cookie refreshToken (30 días)\n"
        ),
    )
    parser.add_argument("url", nargs="?", default=None, help="URL del apunte en Wuolah")
    parser.add_argument(
        "name",
        nargs="?",
        default=None,
        help="Nuevo nombre o carpeta destino (opcional; añade extensión si falta)",
    )
    parser.add_argument(
        "-o", "--output", default=None, help="Ruta o nombre de salida explícito"
    )
    parser.add_argument(
        "-p",
        "--paste",
        action="store_true",
        help="Leer la URL del portapapeles (Windows, wl-paste, xclip, xsel o pbpaste)",
    )
    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help="Preguntar el nombre del archivo antes de guardarlo",
    )
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Sobrescribir si el archivo de destino ya existe",
    )
    parser.add_argument(
        "--keep-prefix",
        action="store_true",
        help="Conservar el prefijo 'wuolah-free-' en el nombre automático",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="No limpiar anuncios del PDF con GulagCleaner",
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="No consultar ni registrar en el historial local",
    )
    parser.add_argument(
        "--history",
        nargs="?",
        const="",
        default=None,
        metavar="FILTRO",
        help="Mostrar descargas guardadas (opcional: filtrar por texto)",
    )
    parser.add_argument(
        "--clear-history",
        action="store_true",
        help="Eliminar el historial local de descargas",
    )
    parser.add_argument(
        "-b",
        "--batch",
        type=Path,
        default=None,
        help="Descargar varias URLs desde un archivo de texto ('<url> [nombre]')",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        help="Hilos simultáneos de descarga HTTP en modo -b (por defecto: 1 + limpieza paralela)",
    )
    parser.add_argument(
        "--clean-jobs",
        type=int,
        default=2,
        help="Workers paralelos para limpieza GulagCleaner en -b (por defecto: 2)",
    )
    parser.add_argument(
        "--file-id",
        type=int,
        default=None,
        help="Sobrescribir o indicar fileId numérico directo (ej. 12345678)",
    )
    parser.add_argument("--token", default=None, help="JWT Bearer puntual")
    parser.add_argument(
        "--set-token",
        nargs="?",
        const="__FROM_CLIPBOARD_OR_PROMPT__",
        default=None,
        metavar="JWT",
        help=f"Guardar un accessToken en {TOKEN_FILE}",
    )
    parser.add_argument(
        "--set-refresh",
        nargs="?",
        const="__FROM_CLIPBOARD_OR_PROMPT__",
        default=None,
        metavar="JWT",
        help="Guardar cookie refreshToken (30 días) para auto-renovar el acceso",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Forzar renovación inmediata usando el refreshToken guardado",
    )
    parser.add_argument(
        "--token-info",
        action="store_true",
        help="Mostrar estado y caducidad del token activo",
    )
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="Enviar también la petición OPTIONS CORS preflight",
    )
    parser.add_argument(
        "--hotkey",
        action="store_true",
        help="Descarga directa a Descargas/Downloads desde el portapapeles (sin ventana)",
    )
    parser.add_argument(
        "--tui",
        metavar="URL",
        default=None,
        help="Modo interactivo guiado para elegir carpeta y descargar una URL",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Mostrar detalle paso a paso de las peticiones",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=30,
        help="Timeout HTTP en segundos (por defecto: 30)",
    )
    return parser


def _handle_utility_commands(args: argparse.Namespace) -> int | None:
    """Ejecuta comandos de tokens o historial si se solicitaron; si no, None."""
    if args.history is not None:
        print_history(args.history or None)
        return 0

    if args.clear_history:
        return clear_history()

    if args.set_token is not None:
        return save_secret_command(args.set_token, TOKEN_FILE, "Access token")

    if args.set_refresh is not None:
        return save_secret_command(args.set_refresh, REFRESH_FILE, "Refresh token")

    if args.token_info:
        token, token_source = resolve_token(args.token)
        if token and token_source:
            print_token_info(token, token_source, label="Access token (24h)")
        else:
            print(
                "[Access token (24h)]\n"
                "  No configurado todavía (se genera solo si tienes refreshToken, "
                "o puedes fijarlo con: wuolah --set-token)"
            )
        refresh_tok = read_saved_refresh_token()
        if refresh_tok:
            print_token_info(
                refresh_tok, str(REFRESH_FILE), label="Refresh token (30d)"
            )
        else:
            print(
                "[Refresh token (30d)]\n"
                "  No configurado. Cópialo de la cookie 'refreshToken' y ejecuta: wuolah --set-refresh"
            )
        return 0

    if args.refresh:
        with requests.Session() as session:
            try:
                new_token, source = ensure_active_token(
                    session,
                    args.token,
                    timeout=args.timeout,
                    verbose=True,
                    force_refresh=True,
                )
                print_token_info(new_token, source, label="Access token (24h)")
                refresh_tok = read_saved_refresh_token()
                if refresh_tok:
                    print_token_info(
                        refresh_tok, str(REFRESH_FILE), label="Refresh token (30d)"
                    )
                return 0
            except (RuntimeError, requests.RequestException) as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1

    return None


def _resolve_input_args(args: argparse.Namespace) -> tuple[str | None, str | None]:
    """Determina la URL origen y el nombre/ruta de salida según los argumentos."""
    raw_output = args.output or args.name
    page_url = args.url

    if args.paste:
        if page_url is not None and not is_http_url(page_url):
            if raw_output is None:
                raw_output = page_url
            page_url = None
        if page_url is None:
            clip = read_clipboard()
            if not is_http_url(clip):
                raise ValueError(
                    f"El portapapeles no contiene una URL válida ({clip!r})."
                )
            page_url = clip
        return page_url, raw_output

    if page_url is not None and not is_http_url(page_url):
        if args.file_id is not None and raw_output is None:
            return None, page_url
        raise ValueError(
            f"'{page_url}' no parece una URL válida de Wuolah.\n"
            f'Si la URL está en el portapapeles, usa: wuolah -p "{page_url}"'
        )

    return page_url, raw_output


def _configure_stdio() -> None:
    """Fuerza UTF-8 en stdout/stderr para evitar errores en consolas Windows."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main() -> int:
    """Punto de entrada principal del CLI."""
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args()

    if args.hotkey:
        return run_hotkey()

    token_exit = _handle_utility_commands(args)
    if token_exit is not None:
        return token_exit

    if args.tui is not None:
        opts = DownloadOptions(
            cli_token=args.token,
            preflight=args.preflight,
            force=args.force,
            keep_prefix=args.keep_prefix,
            clean_ads=not args.no_clean,
            use_history=not args.no_history,
            timeout=args.timeout,
            verbose=args.verbose,
        )
        return run_tui(args.tui, opts)

    if not args.paste and not args.batch and args.url is None and args.file_id is None:
        parser.print_help()
        return 0

    try:
        page_url, raw_output = _resolve_input_args(args)
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    opts = DownloadOptions(
        raw_output=raw_output,
        cli_token=args.token,
        preflight=args.preflight,
        interactive=args.interactive,
        force=args.force,
        keep_prefix=args.keep_prefix,
        clean_ads=not args.no_clean,
        use_history=not args.no_history,
        timeout=args.timeout,
        verbose=args.verbose,
    )

    with requests.Session() as session:
        try:
            token, _ = ensure_active_token(
                session,
                args.token,
                timeout=args.timeout,
                verbose=args.verbose,
            )
            check_jwt_expiration(token)
            if args.batch is not None:
                return run_batch(
                    session,
                    token,
                    args.batch,
                    opts,
                    jobs=args.jobs,
                    clean_jobs=args.clean_jobs,
                )
            download_document(
                session=session,
                token=token,
                page_url=page_url,
                file_id=args.file_id,
                opts=opts,
            )
        except (ValueError, FileExistsError, RuntimeError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except requests.HTTPError as exc:
            resp = exc.response
            body = resp.text[:500] if resp is not None else ""
            status = resp.status_code if resp is not None else "?"
            print(f"Error HTTP {status}: {exc}\n{body}", file=sys.stderr)
            return 1
        except requests.RequestException as exc:
            print(f"Error de red: {exc}", file=sys.stderr)
            return 1

    return 0
