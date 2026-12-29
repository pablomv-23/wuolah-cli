"""Limpieza local de anuncios en PDFs con qpdf y GulagCleaner WASM."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .config import CLEANER_SCRIPT


def _first_existing_file(paths: list[Path]) -> str | None:
    for candidate in paths:
        if candidate.is_file():
            return str(candidate)
    return None


def _find_glob_match(patterns: list[tuple[Path, str]]) -> str | None:
    for parent, glob_pattern in patterns:
        if parent.is_dir():
            matches = sorted(parent.glob(glob_pattern))
            if matches:
                return str(matches[-1])
    return None


def _find_node_binary() -> str | None:
    """Localiza node en PATH o en ubicaciones comunes de Linux, macOS y Windows."""
    for name in ("node", "nodejs"):
        found = shutil.which(name)
        if found:
            return found

    if sys.platform == "win32":
        program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        program_files_x86 = Path(
            os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
        )
        local_app_data = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
        app_data = Path(
            os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
        )
        choco = Path(os.environ.get("ChocolateyInstall") or r"C:\ProgramData\chocolatey")
        nvm_home = Path(os.environ.get("NVM_HOME") or (app_data / "nvm"))

        static_hit = _first_existing_file(
            [
                program_files / "nodejs" / "node.exe",
                program_files_x86 / "nodejs" / "node.exe",
                local_app_data / "Programs" / "nodejs" / "node.exe",
                local_app_data / "Volta" / "bin" / "node.exe",
                Path.home() / "scoop" / "shims" / "node.exe",
                choco / "bin" / "node.exe",
            ]
        )
        if static_hit:
            return static_hit

        return _find_glob_match(
            [
                (nvm_home, "*/node.exe"),
                (app_data / "fnm" / "node-versions", "*/installation/node.exe"),
                (local_app_data / "mise" / "installs" / "node", "*/node.exe"),
                (local_app_data / "mise" / "installs" / "node", "*/bin/node.exe"),
            ]
        )

    static_hit = _first_existing_file(
        [
            Path("/opt/homebrew/bin/node"),
            Path("/usr/local/bin/node"),
            Path("/usr/bin/node"),
            Path("/usr/bin/nodejs"),
            Path.home() / ".volta" / "bin" / "node",
            Path.home() / ".local" / "share" / "mise" / "shims" / "node",
        ]
    )
    if static_hit:
        return static_hit

    return _find_glob_match(
        [
            (Path.home() / ".local" / "share" / "mise" / "installs" / "node", "*/bin/node"),
            (Path.home() / ".nvm" / "versions" / "node", "*/bin/node"),
            (
                Path.home() / ".local" / "share" / "fnm" / "node-versions",
                "*/installation/bin/node",
            ),
        ]
    )


def _find_qpdf_binary() -> str | None:
    """Localiza qpdf en PATH o en rutas habituales de instalación."""
    found = shutil.which("qpdf")
    if found:
        return found

    if sys.platform == "win32":
        program_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        program_files_x86 = Path(
            os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
        )
        local_app_data = Path(
            os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        )
        choco = Path(os.environ.get("ChocolateyInstall") or r"C:\ProgramData\chocolatey")

        static_hit = _first_existing_file(
            [
                Path.home() / "scoop" / "shims" / "qpdf.exe",
                choco / "bin" / "qpdf.exe",
                Path(r"C:\msys64\ucrt64\bin\qpdf.exe"),
                Path(r"C:\msys64\mingw64\bin\qpdf.exe"),
            ]
        )
        if static_hit:
            return static_hit

        return _find_glob_match(
            [
                (program_files, "qpdf*/bin/qpdf.exe"),
                (program_files_x86, "qpdf*/bin/qpdf.exe"),
                (
                    local_app_data / "Microsoft" / "WinGet" / "Packages",
                    "*QPDF*/**/qpdf.exe",
                ),
            ]
        )

    return _first_existing_file(
        [
            Path("/usr/bin/qpdf"),
            Path("/opt/homebrew/bin/qpdf"),
            Path("/usr/local/bin/qpdf"),
        ]
    )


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
        qpdf_bin = _find_qpdf_binary()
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
            encoding="utf-8",
            errors="replace",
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
