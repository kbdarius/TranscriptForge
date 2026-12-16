import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from transcriptforge.screenshots import available_displays, capture_display


class _FakeMss:
    def __init__(self):
        self.monitors = [
            {"left": -1280, "top": 0, "width": 2560, "height": 1080},
            {"left": 0, "top": 0, "width": 1280, "height": 1080},
            {"left": -1280, "top": 0, "width": 1280, "height": 1024},
        ]

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def grab(self, monitor):
        self.grabbed = monitor
        return types.SimpleNamespace(size=(2, 1), rgb=bytes((255, 0, 0, 0, 255, 0)))


class ScreenshotTests(unittest.TestCase):
    def test_available_displays_excludes_virtual_combined_monitor(self):
        module = types.SimpleNamespace(mss=_FakeMss)
        with patch.dict(sys.modules, {"mss": module}):
            displays = available_displays()

        self.assertEqual([display.label for display in displays], ["Display 1 (1280 x 1080)", "Display 2 (1280 x 1024)"])
        self.assertEqual((displays[1].left, displays[1].width), (-1280, 1280))

    def test_capture_display_writes_png(self):
        module = types.SimpleNamespace(mss=_FakeMss)
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {"mss": module}):
            target = Path(directory) / "capture.png"
            dimensions = capture_display(2, target)
            self.assertEqual(dimensions, (2, 1))
            self.assertTrue(target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_capture_rejects_a_display_that_disappeared(self):
        module = types.SimpleNamespace(mss=_FakeMss)
        with patch.dict(sys.modules, {"mss": module}):
            with self.assertRaisesRegex(RuntimeError, "no longer available"):
                capture_display(3, Path("not-created.png"))


if __name__ == "__main__":
    unittest.main()
