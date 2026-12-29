"""Cliente HTTP para el flujo de descarga de Wuolah."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import requests

from .auth import (
    ensure_active_token,
    get_machine_id,
    is_jwt_valid,
    read_saved_refresh_token,
    refresh_access_token,
)
from .cleaner import clean_pdf_file
from .config import (
    DOWNLOAD_URL,
    SEC_CH_UA,
    USER_AGENT,
    WUOLADS_URL,
)
from .files import (
    ensure_writable_destination,
    extract_filename,
    resolve_destination,
)
from .history import check_duplicate, record_download
from .metadata import DocumentContext, fetch_context_from_url

T = TypeVar("T")

PRINT_LOCK = threading.Lock()
_AUTH_LOCK = threading.Lock()


def log_msg(message: str, stderr: bool = False) -> None:
    """Imprime líneas de estado de forma segura entre hilos."""
    stream = sys.stderr if stderr else sys.stdout
    with PRINT_LOCK:
        print(message, file=stream)


@dataclass
class DownloadOptions:
    """Opciones que controlan una descarga individual."""

    raw_output: str | None = None
    cli_token: str | None = None
    preflight: bool = False
    interactive: bool = False
    force: bool = False
    keep_prefix: bool = False
    clean_ads: bool = True
    use_history: bool = True
    check_history: bool = True
    allow_prompt: bool = True
    auto_rename: bool = False
    timeout: int = 30
    verbose: bool = False
    log_prefix: str = ""
    reserved_paths: set[Path] | None = None
    path_lock: threading.Lock | None = None


@dataclass
class DownloadedArtifact:
    """Archivo descargado en un temporal, listo para limpiar y mover a destino."""

    tmpdir: tempfile.TemporaryDirectory[str]
    tmp_raw: Path
    dest: Path
    ctx: DocumentContext
    extension: str
    should_clean: bool
    total_bytes: int
    prefix: str = ""


def _api_headers(
    token: str, site: str, extra: dict[str, str] | None = None
) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Sec-Ch-Ua": SEC_CH_UA,
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Linux"',
        "Origin": "https://wuolah.com",
        "Sec-Fetch-Site": site,
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Referer": "https://wuolah.com/",
        "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
    }
    if extra:
        headers.update(extra)
    return headers


def _with_rate_limit_retry(
    fn: Callable[[], T], verbose: bool, prefix: str = "", max_retries: int = 2
) -> T:
    """Reintenta brevemente si el servidor devuelve HTTP 429."""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except requests.HTTPError as exc:
            resp = exc.response
            if resp is None or resp.status_code != 429 or attempt >= max_retries:
                raise
            retry_after = resp.headers.get("Retry-After", "")
            wait_s = int(retry_after) if retry_after.isdigit() else 3 * (attempt + 1)
            wait_s = min(max(wait_s, 2), 30)
            if verbose or prefix:
                log_msg(
                    f"{prefix}[!] Límite HTTP 429; esperando {wait_s}s...",
                    stderr=True,
                )
            time.sleep(wait_s)
    raise AssertionError("Unreachable")


def map_ad_item(item: dict[str, Any]) -> dict[str, Any]:
    """Convierte un elemento de /v2/a-d-s al formato esperado por /v2/download."""
    payload = item.get("payload") or {}
    ad: dict[str, Any] = {k: v for k, v in payload.items() if k != "pdfAdType"}
    ad.update(
        {
            "sponsored": 1,
            "creativeId": item.get("creativeId"),
            "orderId": item.get("campaignId"),
            "lineItemId": item.get("adSetId"),
            "advertiserId": item.get("advertiserId"),
            "creativeType": item.get("creativeType"),
            "requestId": item.get("requestId"),
        }
    )
    return {k: v for k, v in ad.items() if v is not None}


def preflight_ads(
    session: requests.Session,
    ad_params: dict[str, str],
    timeout: int,
    verbose: bool,
    prefix: str = "",
) -> None:
    """Petición opcional CORS preflight OPTIONS a wuolads-api."""
    headers = {
        "Accept": "*/*",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "authorization,content-type",
        "Origin": "https://wuolah.com",
        "User-Agent": USER_AGENT,
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Dest": "empty",
        "Referer": "https://wuolah.com/",
        "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
    }
    resp = session.options(
        WUOLADS_URL, params=ad_params, headers=headers, timeout=timeout
    )
    resp.raise_for_status()
    if verbose:
        log_msg(f"{prefix}[1/4] OPTIONS /v2/a-d-s -> {resp.status_code}")


def fetch_ads(
    session: requests.Session,
    token: str,
    ad_params: dict[str, str],
    timeout: int,
    verbose: bool,
    prefix: str = "",
) -> list[dict[str, Any]]:
    """GET /v2/a-d-s para obtener los anuncios asociados a la asignatura."""
    resp = session.get(
        WUOLADS_URL,
        params=ad_params,
        headers=_api_headers(token, "cross-site"),
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    items = data.get("items") or []
    if verbose:
        log_msg(
            f"{prefix}[2/4] GET /v2/a-d-s -> {resp.status_code} ({len(items)} anuncio(s))"
        )
    return [map_ad_item(item) for item in items]


def request_download(
    session: requests.Session,
    token: str,
    ctx: DocumentContext,
    ads: list[dict[str, Any]],
    machine_id: str,
    timeout: int,
    verbose: bool,
    prefix: str = "",
) -> dict[str, Any]:
    """POST /v2/download para generar la URL firmada del archivo."""
    body = {
        "fileId": ctx.file_id,
        "adblockDetected": False,
        "noAdsWithCoins": False,
        "qrData": ctx.to_qr_data(),
        "machineId": machine_id,
        "userTargetingsSnapshotId": "",
        "referralCode": "",
        "ads": ads,
        "fallbackAds": [],
        "avoidFallback": False,
    }
    resp = session.post(
        DOWNLOAD_URL,
        json=body,
        headers=_api_headers(token, "same-site", {"X-Seg-Machine-Id": machine_id}),
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    if verbose:
        log_msg(
            f"{prefix}[3/4] POST /v2/download -> {resp.status_code} "
            f"(downloadId={data.get('downloadId')})"
        )
    return data


def _is_directory_output(raw_output: str | None) -> bool:
    if not raw_output:
        return False
    expanded = os.path.expanduser(os.path.expandvars(raw_output))
    return expanded.endswith(("/", "\\", os.sep)) or Path(expanded).is_dir()


def _download_signed_to_temp(
    session: requests.Session,
    download_url: str,
    ctx: DocumentContext,
    extension: str,
    opts: DownloadOptions,
) -> DownloadedArtifact:
    """Descarga el binario desde la URL firmada a un directorio temporal."""
    raw_output = opts.raw_output
    suggested_name = extract_filename(
        None,
        download_url,
        f"{ctx.file_id}.{extension}",
        keep_prefix=opts.keep_prefix,
    )
    if opts.interactive and raw_output is None:
        chosen = input(f"Nombre [{suggested_name}]: ").strip()
        if chosen:
            raw_output = chosen

    dest = resolve_destination(raw_output, suggested_name, extension)
    dest = ensure_writable_destination(
        dest,
        force=opts.force,
        extension=extension,
        auto_rename=opts.auto_rename,
        reserved_paths=opts.reserved_paths,
        path_lock=opts.path_lock,
    )

    headers = {
        "Upgrade-Insecure-Requests": "1",
        "User-Agent": USER_AGENT,
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/jxl,image/avif,image/webp,image/apng,*/*;q=0.8,"
            "application/signed-exchange;v=b3;q=0.7"
        ),
        "Sec-Ch-Ua": SEC_CH_UA,
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Linux"',
        "Sec-Fetch-Site": "same-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Referer": "https://wuolah.com/",
        "Accept-Language": "en-GB,en-US;q=0.9,en;q=0.8",
    }

    tmpdir = tempfile.TemporaryDirectory()
    try:
        tmp_raw = Path(tmpdir.name) / f"raw.{extension}"
        with session.get(
            download_url, headers=headers, stream=True, timeout=opts.timeout
        ) as resp:
            resp.raise_for_status()
            if raw_output is None or _is_directory_output(raw_output):
                server_name = extract_filename(
                    resp.headers.get("Content-Disposition"),
                    download_url,
                    suggested_name,
                    keep_prefix=opts.keep_prefix,
                )
                if server_name != dest.name:
                    dest = ensure_writable_destination(
                        dest.with_name(server_name),
                        force=opts.force,
                        extension=extension,
                        auto_rename=opts.auto_rename,
                        reserved_paths=opts.reserved_paths,
                        path_lock=opts.path_lock,
                    )

            total = 0
            with tmp_raw.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=262144):
                    if chunk:
                        fh.write(chunk)
                        total += len(chunk)

        if opts.verbose:
            log_msg(
                f"{opts.log_prefix}[4/4] GET archivo -> {resp.status_code} ({total} bytes)"
            )

        return DownloadedArtifact(
            tmpdir=tmpdir,
            tmp_raw=tmp_raw,
            dest=dest,
            ctx=ctx,
            extension=extension,
            should_clean=opts.clean_ads and extension.lower() == "pdf",
            total_bytes=total,
            prefix=opts.log_prefix,
        )
    except Exception:
        tmpdir.cleanup()
        raise


def finalize_artifact(artifact: DownloadedArtifact, opts: DownloadOptions) -> Path:
    """Ejecuta la limpieza local WASM, mueve el archivo final y registra historial."""
    cleaned_ok = False
    try:
        final_src = artifact.tmp_raw
        if artifact.should_clean:
            tmp_clean = Path(artifact.tmpdir.name) / f"clean.{artifact.extension}"
            cleaned_ok = clean_pdf_file(
                artifact.tmp_raw, tmp_clean, verbose=opts.verbose
            )
            if cleaned_ok:
                final_src = tmp_clean
            else:
                log_msg(
                    f"{artifact.prefix}[!] Aviso: no se pudo limpiar con GulagCleaner; "
                    "se guarda el archivo original.",
                    stderr=True,
                )

        artifact.dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(final_src), str(artifact.dest))

        if opts.use_history:
            record_download(artifact.ctx, artifact.dest)

        final_bytes = artifact.dest.stat().st_size
        if opts.verbose:
            log_msg(
                f"{artifact.prefix}Guardado final: {artifact.dest} ({final_bytes} bytes)"
            )
        else:
            size_mb = final_bytes / (1024 * 1024)
            tag = (
                ", limpio"
                if cleaned_ok
                else (", sin limpiar" if not opts.clean_ads else "")
            )
            log_msg(f"{artifact.prefix}Guardado: {artifact.dest} ({size_mb:.2f} MB{tag})")
        return artifact.dest
    finally:
        artifact.tmpdir.cleanup()


def download_to_artifact(
    session: requests.Session,
    token: str,
    page_url: str | None,
    file_id: int | None,
    opts: DownloadOptions,
    ctx: DocumentContext | None = None,
) -> DownloadedArtifact | None:
    """Descarga el archivo hasta temporal (fase de red, solapable con limpieza)."""
    if ctx is None:
        if page_url:
            ctx = fetch_context_from_url(
                session, page_url, opts.timeout, verbose=opts.verbose
            )
        elif file_id is not None:
            ctx = DocumentContext(
                file_id=file_id,
                center_id=None,
                community_id=None,
                course=None,
                study_id=None,
                subject_id=None,
                subject_slug="",
                subject_name="",
            )
        else:
            raise ValueError("Debes indicar una URL de Wuolah o --file-id.")

    if file_id is not None:
        ctx.file_id = file_id

    if opts.use_history and opts.check_history:
        if not check_duplicate(
            ctx, force=opts.force, allow_prompt=opts.allow_prompt
        ):
            return None

    if not opts.verbose:
        label = ctx.subject_name or "Wuolah"
        log_msg(
            f"{opts.log_prefix}Descargando ({label}, fileId={ctx.file_id})..."
        )

    machine_id = get_machine_id()
    ad_params = ctx.to_ad_params()
    if opts.preflight:
        preflight_ads(
            session, ad_params, opts.timeout, verbose=opts.verbose, prefix=opts.log_prefix
        )

    def _fetch_and_request(active_token: str) -> dict[str, Any]:
        ads = _with_rate_limit_retry(
            lambda: fetch_ads(
                session,
                active_token,
                ad_params,
                opts.timeout,
                verbose=opts.verbose,
                prefix=opts.log_prefix,
            ),
            verbose=opts.verbose,
            prefix=opts.log_prefix,
        )
        return _with_rate_limit_retry(
            lambda: request_download(
                session=session,
                token=active_token,
                ctx=ctx,
                ads=ads,
                machine_id=machine_id,
                timeout=opts.timeout,
                verbose=opts.verbose,
                prefix=opts.log_prefix,
            ),
            verbose=opts.verbose,
            prefix=opts.log_prefix,
        )

    try:
        download_meta = _fetch_and_request(token)
    except requests.HTTPError as exc:
        if (
            exc.response is not None
            and exc.response.status_code == 401
            and not opts.cli_token
            and not os.environ.get("WUOLAH_TOKEN")
        ):
            fresh_tok: str | None = None
            with _AUTH_LOCK:
                try:
                    fresh_tok, _ = ensure_active_token(
                        session, None, timeout=opts.timeout, verbose=opts.verbose
                    )
                except RuntimeError:
                    fresh_tok = None
                if fresh_tok is None or fresh_tok == token:
                    refresh_tok = read_saved_refresh_token()
                    if refresh_tok and is_jwt_valid(refresh_tok, margin_seconds=0):
                        fresh_tok = refresh_access_token(
                            session,
                            refresh_tok,
                            timeout=opts.timeout,
                            verbose=opts.verbose,
                        )
                    else:
                        raise exc
            download_meta = _fetch_and_request(fresh_tok)
        else:
            raise

    download_url = download_meta.get("url")
    if not download_url:
        raise RuntimeError(
            f"La respuesta de /v2/download no incluyó 'url': {download_meta}"
        )
    if download_meta.get("isEncrypted"):
        log_msg(
            f"{opts.log_prefix}[!] Aviso: el archivo viene marcado como isEncrypted=true.",
            stderr=True,
        )

    extension = download_meta.get("extension") or "pdf"
    return _download_signed_to_temp(
        session=session,
        download_url=download_url,
        ctx=ctx,
        extension=extension,
        opts=opts,
    )


def download_document(
    session: requests.Session,
    token: str,
    page_url: str | None,
    file_id: int | None,
    opts: DownloadOptions,
    ctx: DocumentContext | None = None,
) -> Path | None:
    """Orquesta descarga y limpieza de un único documento."""
    artifact = download_to_artifact(
        session=session,
        token=token,
        page_url=page_url,
        file_id=file_id,
        opts=opts,
        ctx=ctx,
    )
    if artifact is None:
        return None
    return finalize_artifact(artifact, opts)
