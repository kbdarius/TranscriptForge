"""Timestamped desktop screenshots for live meeting recordings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Display:
    index: int
    label: str
    left: int
    top: int
    width: int
    height: int


def available_displays() -> list[Display]:
    """Return physical displays as shown by the current desktop session."""
    try:
        import mss
    except ImportError as exc:
        raise RuntimeError("Screen capture requires the mss package. Install the application dependencies and try again.") from exc

    with mss.mss() as capture:
        displays = []
        for index, monitor in enumerate(capture.monitors[1:], start=1):
            left, top = int(monitor["left"]), int(monitor["top"])
            width, height = int(monitor["width"]), int(monitor["height"])
            displays.append(Display(index, f"Display {index} ({width} x {height})", left, top, width, height))
    return displays


def capture_display(index: int, destination: Path) -> tuple[int, int]:
    """Capture one physical display as PNG and return its dimensions."""
    try:
        import mss
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Screen capture requires the mss and Pillow packages. Install the application dependencies and try again.") from exc

    with mss.mss() as capture:
        if index < 1 or index >= len(capture.monitors):
            raise RuntimeError("That display is no longer available. Refresh the display list and try again.")
        frame = capture.grab(capture.monitors[index])
        image = Image.frombytes("RGB", frame.size, frame.rgb)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, format="PNG")
    return image.size
