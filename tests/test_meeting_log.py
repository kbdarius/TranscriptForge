import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from transcriptforge.meeting_log import (
    configure_meeting_log, index_saved_meeting, meeting_log_location, meeting_log_status,
)


class MeetingLogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "settings.json"
        patcher = patch("transcriptforge.meeting_log._config_path", return_value=self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_moves_history_rebases_links_and_continues_logging(self):
        log = self.root / "MEETING_LOG.md"
        transcript = self.root / "Daily (1).md"
        transcript.write_text("# Transcript", encoding="utf-8")
        configure_meeting_log(log)
        self.assertIn("linked", index_saved_meeting(transcript))
        self.assertIn("already linked", index_saved_meeting(transcript))
        subfolder = self.root / "new location"
        subfolder.mkdir()
        new_log = subfolder / log.name
        configure_meeting_log(new_log)
        self.assertFalse(log.exists())
        self.assertIn("../Daily%20%281%29.md", new_log.read_text(encoding="utf-8"))
        self.assertIn("already linked", index_saved_meeting(transcript))
        next_transcript = self.root / "Next.md"
        next_transcript.write_text("# Transcript", encoding="utf-8")
        index_saved_meeting(next_transcript)
        self.assertIn("../Next.md", new_log.read_text(encoding="utf-8"))

    def test_move_never_overwrites_an_existing_file(self):
        log = self.root / "MEETING_LOG.md"
        other = self.root / "other.md"
        other.write_text("keep me", encoding="utf-8")
        configure_meeting_log(log)
        with self.assertRaises(FileExistsError):
            configure_meeting_log(other)
        self.assertEqual(meeting_log_location(), log)
        self.assertTrue(log.exists())
        self.assertEqual(other.read_text(encoding="utf-8"), "keep me")

    def test_management_intake_preserves_review_history_and_checkpoint(self):
        logs = self.root / "logs"
        logs.mkdir()
        state = self.root / ".automation-state"
        state.mkdir()
        checkpoint = state / "weekly-meeting-log.json"
        checkpoint.write_bytes(b"checkpoint unchanged")
        lock = state / "weekly-meeting-log.json.lock"
        lock.write_bytes(b"other review")
        log = logs / "MEETING_LOG.md"
        original = b"# Meeting Log\r\n\r\n## Scope and maintenance\r\n\r\nInstructions.\r\n\r\n## Prior review\r\n\r\nOlder entry.\r\n"
        log.write_bytes(original)
        transcript = self.root / "Standup.md"
        transcript.write_bytes(b"# Transcript")
        configure_meeting_log(log, [self.root])
        self.assertIn("Warning", meeting_log_status(transcript))
        self.assertEqual(lock.read_bytes(), b"other review")
        self.assertEqual(log.read_bytes(), original)
        lock.unlink()
        index_saved_meeting(transcript)
        updated = log.read_bytes()
        self.assertIn(b"../Standup.md", updated)
        self.assertTrue(updated.endswith(b"## Prior review\r\n\r\nOlder entry.\r\n"))
        self.assertEqual(checkpoint.read_bytes(), b"checkpoint unchanged")
        self.assertFalse(lock.exists())
