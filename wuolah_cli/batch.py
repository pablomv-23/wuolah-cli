"""Cola paralela de descarga en lote con limpieza WASM solapada."""

from __future__ import annotations

import shlex
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path

import requests

from .api import (
    DownloadOptions,
    download_to_artifact,
    finalize_artifact,
    log_msg,
)


def parse_batch_file(batch_file: Path) -> list[tuple[str, str | None]]:
    """Lee líneas '<url> [nombre]' ignorando líneas vacías y comentarios."""
    entries: list[tuple[str, str | None]] = []
    for raw_line in batch_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = shlex.split(line)
        entries.append((parts[0], " ".join(parts[1:]) if len(parts) > 1 else None))
    return entries


def run_batch(
    session: requests.Session,
    token: str,
    batch_file: Path,
    opts: DownloadOptions,
    jobs: int = 1,
    clean_jobs: int = 2,
) -> int:
    """Descarga en lote solapando descargas HTTP y limpieza local GulagCleaner."""
    if not batch_file.is_file():
        print(f"Error: no existe el archivo {batch_file}", file=sys.stderr)
        return 1

    entries = parse_batch_file(batch_file)
    if not entries:
        print("El archivo de lote no contiene URLs.", file=sys.stderr)
        return 1

    total = len(entries)
    dl_workers = max(1, jobs)
    cleaner_workers = max(1, clean_jobs, dl_workers)

    reserved_paths: set[Path] = set()
    path_lock = threading.Lock()
    state_lock = threading.Lock()
    stats = {"downloaded": 0, "skipped": 0, "failed": 0}
    cleaner_futures: list[tuple[str, Future[Path]]] = []

    thread_local = threading.local()
    extra_sessions: list[requests.Session] = []

    def _get_session() -> requests.Session:
        if dl_workers == 1:
            return session
        sess = getattr(thread_local, "session", None)
        if sess is None:
            sess = requests.Session()
            thread_local.session = sess
            with state_lock:
                extra_sessions.append(sess)
        return sess

    def _process_entry(
        idx: int, url: str, out_name: str | None, cleaner_pool: ThreadPoolExecutor
    ) -> None:
        prefix = f"[{idx}/{total}] "
        log_msg(f"{prefix}{url}")
        item_opts = replace(
            opts,
            raw_output=out_name,
            log_prefix=prefix,
            allow_prompt=(dl_workers == 1),
            auto_rename=not opts.force,
            reserved_paths=reserved_paths,
            path_lock=path_lock,
        )
        try:
            artifact = download_to_artifact(
                session=_get_session(),
                token=token,
                page_url=url,
                file_id=None,
                opts=item_opts,
            )
            if artifact is None:
                with state_lock:
                    stats["skipped"] += 1
                return
            fut = cleaner_pool.submit(finalize_artifact, artifact, item_opts)
            with state_lock:
                cleaner_futures.append((prefix, fut))
        except Exception as exc:
            with state_lock:
                stats["failed"] += 1
            log_msg(f"{prefix}Error: {exc}", stderr=True)

    try:
        with ThreadPoolExecutor(max_workers=cleaner_workers) as cleaner_pool:
            if dl_workers == 1:
                for idx, (url, out_name) in enumerate(entries, start=1):
                    _process_entry(idx, url, out_name, cleaner_pool)
            else:
                with ThreadPoolExecutor(max_workers=dl_workers) as dl_pool:
                    dl_futures = [
                        dl_pool.submit(
                            _process_entry, idx, url, out_name, cleaner_pool
                        )
                        for idx, (url, out_name) in enumerate(entries, start=1)
                    ]
                    for dfut in as_completed(dl_futures):
                        dfut.result()

            future_to_prefix = {fut: prefix for prefix, fut in cleaner_futures}
            for fut in as_completed(future_to_prefix):
                prefix = future_to_prefix[fut]
                try:
                    fut.result()
                    with state_lock:
                        stats["downloaded"] += 1
                except Exception as exc:
                    with state_lock:
                        stats["failed"] += 1
                    log_msg(f"{prefix}Error al limpiar/guardar: {exc}", stderr=True)
    finally:
        for sess in extra_sessions:
            sess.close()

    log_msg(
        f"Lote terminado: {stats['downloaded']} descargado(s), "
        f"{stats['skipped']} omitido(s), {stats['failed']} error(es)."
    )
    return 1 if stats["failed"] else 0
