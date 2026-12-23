"""Locate bundled resources used by the Windows desktop application."""

import sys
from pathlib import Path


ICON_NAME = "TranscriptForge.ico"


def application_icon_path() -> Path | None:
    """Return the desktop icon path for source runs and PyInstaller builds."""
    candidates: list[Path] = []

    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        candidates.append(Path(bundle_root) / "assets" / ICON_NAME)

    executable = getattr(sys, "executable", None)
    if executable:
        candidates.append(Path(executable).resolve().parent / ICON_NAME)

    candidates.append(Path(__file__).resolve().parent.parent / "assets" / ICON_NAME)
    return next((path for path in candidates if path.is_file()), None)
