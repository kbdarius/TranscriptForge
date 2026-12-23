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


@dataclass(frozen=True)
class CaptureArea:
    left: int
    top: int
    width: int
    height: int

    @classmethod
    def from_drag(cls, start, end):
        x, y = start
        u, v = end
        if abs(u - x) < 2 or abs(v - y) < 2:
            return None
        return cls(min(x, u), min(y, v), abs(u - x), abs(v - y))


def select_area(parent) -> CaptureArea | None:
    """Draw on a translucent virtual-desktop overlay, without saving an image."""
    import tkinter as tk

    displays = available_displays()
    if not displays:
        raise RuntimeError("No displays found.")
    left = min(d.left for d in displays)
    top = min(d.top for d in displays)
    width = max(d.left + d.width for d in displays) - left
    height = max(d.top + d.height for d in displays) - top
    overlay = tk.Toplevel(parent)
    result = start = None
    try:
        overlay.overrideredirect(True)
        overlay.attributes("-topmost", True, "-alpha", 0.38)
        overlay.geometry(f"{width}x{height}+{left}+{top}")
        canvas = tk.Canvas(overlay, bg="black", cursor="crosshair", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        for d in displays:
            canvas.create_text(d.left - left + d.width // 2, d.top - top + 40,
                               text="Drag to select an area  •  Esc to cancel",
                               font=("Segoe UI", 16, "bold"), fill="white")
        outline = canvas.create_rectangle(0, 0, 0, 0, outline="white", width=3)

        def begin(event):
            nonlocal start
            start = (event.x_root, event.y_root)

        def draw(event):
            if start is not None:
                canvas.coords(outline, start[0] - left, start[1] - top, event.x, event.y)

        def finish(event):
            nonlocal result
            if start is not None:
                result = CaptureArea.from_drag(start, (event.x_root, event.y_root))
                overlay.destroy()

        canvas.bind("<ButtonPress-1>", begin)
        canvas.bind("<B1-Motion>", draw)
        canvas.bind("<ButtonRelease-1>", finish)
        overlay.bind("<Escape>", lambda _: overlay.destroy())
        overlay.bind("<Button-3>", lambda _: overlay.destroy())
        overlay.wait_visibility()
        overlay.grab_set()
        canvas.focus_force()
        parent.wait_window(overlay)
        if result and not any(
            d.left <= result.left and d.top <= result.top
            and result.left + result.width <= d.left + d.width
            and result.top + result.height <= d.top + d.height
            for d in displays
        ):
            raise RuntimeError("Draw the box within one screen.")
        return result
    finally:
        if overlay.winfo_exists():
            overlay.destroy()


def capture_display(index: int | CaptureArea, destination: Path) -> tuple[int, int]:
    """Capture a selected rectangle or a whole physical display as PNG."""
    try:
        import mss
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Screen capture requires the mss and Pillow packages. Install the application dependencies and try again.") from exc

    with mss.mss() as capture:
        if isinstance(index, CaptureArea):
            area = index
            if not any(m["left"] <= area.left and m["top"] <= area.top
                       and area.left + area.width <= m["left"] + m["width"]
                       and area.top + area.height <= m["top"] + m["height"]
                       for m in capture.monitors[1:]):
                raise RuntimeError("Select an area within one connected screen and try again.")
            region = vars(area).copy()
        else:
            if index < 1 or index >= len(capture.monitors):
                raise RuntimeError("That display is no longer available. Select a new area.")
            region = capture.monitors[index]
        frame = capture.grab(region)
        image = Image.frombytes("RGB", frame.size, frame.rgb)
    destination.parent.mkdir(parents=True, exist_ok=True)
    image.save(destination, format="PNG")
    return image.size
