"""Limpieza local de anuncios en PDFs con qpdf y GulagCleaner WASM."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import CLEANER_SCRIPT


def _find_node_binary() -> str | None:
    """Localiza node en PATH o en gestores habituales (mise, nvm, fnm, Homebrew)."""
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found

    static_candidates = [
        Path("/opt/homebrew/bin/node"),
        Path("/usr/local/bin/node"),
        Path("/usr/bin/node"),
        Path("/usr/bin/nodejs"),
        Path.home() / ".volta" / "bin" / "node",
        Path.home() / ".local" / "share" / "mise" / "shims" / "node",
    ]
    for candidate in static_candidates:
        if candidate.is_file():
            return str(candidate)

    glob_patterns = [
        Path.home() / ".local" / "share" / "mise" / "installs" / "node" / "*" / "bin" / "node",
        Path.home() / ".nvm" / "versions" / "node" / "*" / "bin" / "node",
        Path.home() / ".local" / "share" / "fnm" / "node-versions" / "*" / "installation" / "bin" / "node",
    ]
    for pattern in glob_patterns:
        parent_str, rest = str(pattern).split("/*/", 1)
        parent = Path(parent_str)
        if parent.is_dir():
            matches = sorted(parent.glob(f"*/{rest}"))
            if matches:
                return str(matches[-1])
    return None


def clean_pdf_file(input_pdf: Path, output_pdf: Path, verbose: bool) -> bool:
    """Desencripta con qpdf y limpia anuncios en local con gulagcleaner_wasm."""
    node_bin = _find_node_binary()
    if not node_bin or not CLEANER_SCRIPT.is_file():
        print(
            "[!] Aviso: limpiador GulagCleaner no disponible (falta node o cleaner); "
            "se guarda el PDF original.",
            file=sys.stderr,
        )
        return False

    with tempfile.TemporaryDirectory() as tmpdir:
        wasm_input = input_pdf
        qpdf_bin = shutil.which("qpdf") or (
            "/usr/bin/qpdf"
            if Path("/usr/bin/qpdf").is_file()
            else (
                "/opt/homebrew/bin/qpdf"
                if Path("/opt/homebrew/bin/qpdf").is_file()
                else None
            )
        )
        if qpdf_bin:
            decrypted = Path(tmpdir) / "decrypted.pdf"
            qres = subprocess.run(
                [
                    qpdf_bin,
                    "--password=",
                    "--decrypt",
                    "--remove-unreferenced-resources=yes",
                    str(input_pdf),
                    str(decrypted),
                ],
                capture_output=True,
            )
            if (
                qres.returncode in (0, 3)
                and decrypted.is_file()
                and decrypted.stat().st_size > 0
            ):
                wasm_input = decrypted

        nres = subprocess.run(
            [node_bin, str(CLEANER_SCRIPT), str(wasm_input), str(output_pdf)],
            capture_output=True,
            text=True,
        )
        if nres.returncode != 0 or not output_pdf.is_file():
            if verbose and nres.stderr:
                print(f"[!] Error GulagCleaner: {nres.stderr.strip()}", file=sys.stderr)
            return False

        with output_pdf.open("rb") as fh:
            if fh.read(5) != b"%PDF-":
                return False

    if verbose:
        raw_kb = input_pdf.stat().st_size / 1024
        clean_kb = output_pdf.stat().st_size / 1024
        print(f"[5/5] GulagCleaner local -> {raw_kb:.0f} KB -> {clean_kb:.0f} KB")
    return True
