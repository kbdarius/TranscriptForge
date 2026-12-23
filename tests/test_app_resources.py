import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from transcriptforge import app_resources


class ApplicationIconPathTests(unittest.TestCase):
    def test_prefers_icon_bundled_by_pyinstaller(self):
        with tempfile.TemporaryDirectory() as directory:
            icon = Path(directory) / "assets" / app_resources.ICON_NAME
            icon.parent.mkdir()
            icon.touch()
            with patch.object(app_resources.sys, "_MEIPASS", directory, create=True):
                self.assertEqual(app_resources.application_icon_path(), icon)

    def test_uses_icon_next_to_installed_executable_when_bundle_copy_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            icon = Path(directory) / app_resources.ICON_NAME
            icon.touch()
            with patch.object(app_resources.sys, "_MEIPASS", str(Path(directory) / "missing"), create=True):
                with patch.object(app_resources.sys, "executable", str(Path(directory) / "TranscriptForge.exe")):
                    self.assertEqual(app_resources.application_icon_path(), icon)
