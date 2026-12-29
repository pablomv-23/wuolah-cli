"""Permite ejecutar el paquete directamente con `python -m wuolah_cli`."""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
