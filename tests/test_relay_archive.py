import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from transcriptforge.output import save_transcript
from transcriptforge.relay_archive import capture_recording


class RelayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "Original's one.wav"
        self.source.write_bytes(b"recording")
        self.output = self.root / "Meeting.md"
        self.target = self.root / "Processed" / self.source.name
        self.sha = hashlib.sha256(b"recording").hexdigest()

    def test_opt_in_and_scope(self):
        with patch("transcriptforge.relay_archive.PreferencesSettings") as prefs, \
                patch("transcriptforge.relay_archive.LiveRecordingFolderSettings") as live, \
                patch("transcriptforge.relay_archive.RecordingFolderSettings") as scheduled:
            live.return_value.folder = None
            scheduled.return_value.folder = str(self.root)
            prefs.return_value.values = {}
            self.assertIsNone(capture_recording(self.source))
            prefs.return_value.values = {"archive_through_relay": True}
            self.assertEqual(capture_recording(self.source), self.sha)
            self.assertIsNone(capture_recording(self.target))

    def test_after_save_only(self):
        with patch("transcriptforge.output.atomic_write", side_effect=OSError("disk full")), \
                patch("transcriptforge.output.archive") as request:
            with self.assertRaises(OSError):
                save_transcript(self.source, self.output, str, self.fail, archive_sha=self.sha)
            request.assert_not_called()
            self.assertTrue(self.source.exists())

    def test_move_and_pending(self):
        for success in (False, True):
            def run(argv, **kwargs):
                self.assertTrue(self.source.exists())
                self.assertEqual(self.output.read_text(), str(self.target))
                if argv[1] == "pairs":
                    return SimpleNamespace(returncode=0, stdout=json.dumps({"ok": True, "data": [
                        {"id": "right", "localFolder": str(self.root), "enabled": True},
                        {"id": "wrong", "localFolder": str(self.root.parent), "enabled": True}]}))
                self.assertEqual(argv[1:], ["archive", "--pair", "right", "--file", self.source.name,
                                             "--sha256", self.sha, "--apply"])
                if success:
                    self.target.parent.mkdir()
                    self.source.rename(self.target)
                return SimpleNamespace(returncode=int(not success), stdout=json.dumps({"ok": success,
                    "code": "complete" if success else "cloud_moved_local_pending"}))

            logs = []
            with patch("transcriptforge.relay_archive._cli", return_value=Path("relay")), \
                    patch("transcriptforge.relay_archive.subprocess.run", side_effect=run):
                result = save_transcript(self.source, self.output, str, logs.append, rename=True, archive_sha=self.sha)
            self.assertEqual(result, self.target if success else self.source)
            self.assertEqual(self.output.read_text(), str(result))
            self.assertEqual(result.read_bytes(), b"recording")
            if not success:
                self.assertIn("cloud_moved_local_pending", logs[-1])

    def test_ambiguous_pair_keeps_original(self):
        pair = {"id": "ambiguous", "localFolder": str(self.root), "enabled": True}
        with patch("transcriptforge.relay_archive._cli", return_value=Path("relay")), \
                patch("transcriptforge.relay_archive._run", return_value={"data": [pair, pair]}) as run:
            save_transcript(self.source, self.output, str, lambda _: None, archive_sha=self.sha)
            self.assertEqual(run.call_count, 1)
        self.assertTrue(self.source.is_file())
        self.assertFalse(self.target.exists())
