"""Suite de pruebas multiplataforma (Linux, macOS y Windows) para wuolah_cli."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from wuolah_cli import auth, cleaner, config, desktop, files, history, metadata


def _make_jwt(payload: dict[str, object]) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256","typ":"JWT"}').rstrip(b"=").decode()
    body = (
        base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8"))
        .rstrip(b"=")
        .decode()
    )
    return f"{header}.{body}.signature"


class ConfigTests(unittest.TestCase):
    def test_state_dir_respects_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"WUOLAH_STATE_DIR": tmp}):
                self.assertEqual(config.get_state_dir(), Path(tmp))

    def test_windows_paths_use_localappdata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items() if k != "WUOLAH_STATE_DIR"}
            env["LOCALAPPDATA"] = tmp
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
                config.sys, "platform", "win32"
            ):
                self.assertEqual(config.get_state_dir(), Path(tmp) / "wuolah" / "state")
                self.assertEqual(config.get_share_dir(), Path(tmp) / "wuolah" / "app")


class FileUtilsTests(unittest.TestCase):
    def test_extract_filename_strips_wuolah_prefix_and_reads_utf8(self) -> None:
        cd = "attachment; filename*=UTF-8''wuolah-free-Tema%201%20Resumen.pdf"
        self.assertEqual(
            files.extract_filename(cd, "https://cdn.example/f", "1.pdf", keep_prefix=False),
            "Tema 1 Resumen.pdf",
        )
        self.assertEqual(
            files.extract_filename(cd, "https://cdn.example/f", "1.pdf", keep_prefix=True),
            "wuolah-free-Tema 1 Resumen.pdf",
        )

    def test_sanitize_filename_windows_rules(self) -> None:
        self.assertEqual(
            files.sanitize_filename('Tema 1: "¿Qué es *?" . ', windows_safe=True),
            "Tema 1- -¿Qué es ---",
        )
        self.assertEqual(
            files.sanitize_filename("CON.pdf", windows_safe=True),
            "_CON.pdf",
        )
        self.assertEqual(
            files.sanitize_filename("nul.pdf", windows_safe=True),
            "_nul.pdf",
        )

    def test_resolve_destination_adds_extension_and_handles_dir_hints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dir_path = Path(tmp) / "Apuntes"
            dir_path.mkdir()
            self.assertEqual(
                files.resolve_destination(str(dir_path), "nota.pdf", "pdf"),
                dir_path / "nota.pdf",
            )
            self.assertEqual(
                files.resolve_destination(f"{dir_path}/Tema 2", "nota.pdf", "pdf"),
                dir_path / "Tema 2.pdf",
            )
            self.assertEqual(
                files.resolve_destination(f"{dir_path}{os.sep}", "nota.pdf", "pdf"),
                dir_path / "nota.pdf",
            )

    def test_ensure_writable_destination_auto_rename(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "apuntes.pdf"
            target.write_bytes(b"%PDF-1.4")
            chosen = files.ensure_writable_destination(
                target, force=False, extension="pdf", auto_rename=True
            )
            self.assertEqual(chosen, Path(tmp) / "apuntes (2).pdf")


class AuthAndHistoryTests(unittest.TestCase):
    def test_jwt_validation_and_machine_id(self) -> None:
        valid_jwt = _make_jwt({"id": 1, "exp": int(time.time()) + 3600})
        expired_jwt = _make_jwt({"id": 1, "exp": int(time.time()) - 3600})
        self.assertEqual(auth.normalize_token(f'  "Bearer {valid_jwt}"  '), valid_jwt)
        self.assertTrue(auth.is_jwt_valid(valid_jwt))
        self.assertFalse(auth.is_jwt_valid(expired_jwt))

        with tempfile.TemporaryDirectory() as tmp:
            machine_file = Path(tmp) / "machine_id"
            with mock.patch.object(auth, "MACHINE_ID_FILE", machine_file):
                first = auth.get_machine_id()
                second = auth.get_machine_id()
                self.assertEqual(first, second)
                self.assertEqual(len(first), 36)

    def test_history_records_and_detects_updates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            hist_file = Path(tmp) / "history.json"
            pdf_file = Path(tmp) / "tema1.pdf"
            pdf_file.write_bytes(b"%PDF-1.7 test")
            ctx = metadata.DocumentContext(
                file_id=999,
                center_id=1,
                community_id=2,
                course=1,
                study_id=3,
                subject_id=4,
                subject_slug="calculo",
                subject_name="Cálculo",
                updated_at="2026-12-01T10:00:00Z",
            )
            with mock.patch.object(history, "HISTORY_FILE", hist_file):
                history.record_download(ctx, pdf_file)
                entry = history.get_entry(999)
                self.assertIsNotNone(entry)
                assert entry is not None
                self.assertEqual(entry["path"], str(pdf_file.resolve()))
                self.assertFalse(history.is_remote_newer(entry, "2026-12-01T10:00:00Z"))
                self.assertTrue(history.is_remote_newer(entry, "2026-12-02T10:00:00Z"))
                self.assertEqual(history.clear_history(), 0)
                self.assertFalse(hist_file.exists())


class DesktopAndCliTests(unittest.TestCase):
    def test_open_cmd_per_platform(self) -> None:
        sample = Path("apuntes.pdf")
        with mock.patch.object(desktop.sys, "platform", "win32"):
            self.assertEqual(desktop._open_cmd(sample), ["cmd", "/c", "start", "", "apuntes.pdf"])
        with mock.patch.object(desktop.sys, "platform", "darwin"):
            self.assertEqual(desktop._open_cmd(sample), ["open", "apuntes.pdf"])
        with mock.patch.object(desktop.sys, "platform", "linux"):
            self.assertEqual(desktop._open_cmd(sample), ["xdg-open", "apuntes.pdf"])

    def test_cli_help_and_token_info_run_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["WUOLAH_STATE_DIR"] = tmp
            for flag in ("--help", "--token-info"):
                res = subprocess.run(
                    [sys.executable, "-m", "wuolah_cli", flag],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                self.assertEqual(res.returncode, 0, msg=res.stderr)

    def test_cleaner_assets_exist_and_node_loads_module(self) -> None:
        self.assertTrue(config.CLEANER_SCRIPT.is_file())
        wasm = config.CLEANER_SCRIPT.with_name("gulagcleaner_wasm_bg.wasm")
        self.assertTrue(wasm.is_file())
        node = cleaner._find_node_binary()
        if node:
            res = subprocess.run(
                [node, str(config.CLEANER_SCRIPT)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
