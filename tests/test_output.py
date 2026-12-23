import tempfile
import unittest
from unittest.mock import patch
from transcriptforge.output import save_transcript
from pathlib import Path
from transcriptforge.models import Segment, ProcessingStats
from transcriptforge.output import append_markdown_content, render_markdown, atomic_write, rename_media_to_match_output, sanitize_output_filename, save_screenshots

class OutputTests(unittest.TestCase):
    def test_archive_only_after_save_and_preserve_collisions(self):
        with tempfile.TemporaryDirectory() as d, patch("transcriptforge.output.LiveRecordingFolderSettings") as settings:
            inbox = Path(d)
            settings.return_value.folder = d
            source = inbox / "raw.mp4"
            source.write_bytes(b"new")
            output = inbox / "notes.md"
            with patch("transcriptforge.output.atomic_write", side_effect=OSError("full")):
                with self.assertRaises(OSError):
                    save_transcript(source, output, str, self.fail, rename=True)
            self.assertEqual(source.read_bytes(), b"new")
            first = save_transcript(source, output, str, lambda _: None, rename=True)
            self.assertEqual(first, inbox / "Processed" / "notes.mp4")
            self.assertFalse(source.exists())
            source.write_bytes(b"second")
            second = save_transcript(source, output, str, lambda _: None, rename=True)
            self.assertEqual(second.name, "notes (2).mp4")
            self.assertEqual(output.read_text(), str(second))
            self.assertEqual(first.read_bytes(), b"new")
            self.assertEqual(second.read_bytes(), b"second")
            self.assertEqual(save_transcript(second, output, str, self.fail), second)

    def test_archive_failure_keeps_original_and_corrects_source(self):
        with tempfile.TemporaryDirectory() as d, patch("transcriptforge.output.LiveRecordingFolderSettings") as settings:
            settings.return_value.folder = d
            source = Path(d) / "raw.wav"
            source.touch()
            (Path(d) / "Processed").touch()
            output = Path(d) / "notes.md"
            logs = []
            self.assertEqual(save_transcript(source, output, str, logs.append), source)
            self.assertTrue(source.exists())
            self.assertEqual(output.read_text(), str(source))
            self.assertIn("Warning", logs[0])

    def test_render_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "meeting.md"; content = render_markdown(Path("meeting.mp4"), "small.en", "en", 9.64, [Segment(0, 2.5, "Hello")], ProcessingStats(), Path(d) / "models"); atomic_write(path, content)
            rendered = path.read_text(encoding="utf-8"); self.assertIn("# Transcript: meeting.mp4", rendered); self.assertIn("[00:00:00.00 - 00:00:02.50] Hello", rendered); self.assertNotIn("## Processing Notes", rendered); self.assertFalse(list(Path(d).glob("*.tmp")))

    def test_summary_is_rendered_before_metadata_and_transcript(self):
        rendered = render_markdown(
            Path("meeting.mp4"),
            "small.en",
            "en",
            9.64,
            [Segment(0, 2.5, "Hello")],
            ProcessingStats(),
            Path("models"),
            summary="- **DIU:** Verification planning",
        )
        self.assertLess(rendered.index("## Summary"), rendered.index("**Generated:**"))
        self.assertLess(rendered.index("## Summary"), rendered.index("## Transcript"))
        self.assertIn("- **DIU:** Verification planning", rendered)

    def test_screenshots_are_copied_and_embedded_with_recording_timestamps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / "recordings" / "system-recording_screenshots" / "screenshot-001.png"
            capture.parent.mkdir(parents=True)
            capture.write_bytes(b"png bytes")
            output = root / "meeting notes.md"

            saved = save_screenshots([(capture, 12.345)], output)
            rendered = render_markdown(
                Path("recording.wav"), "small.en", "en", 15,
                [Segment(12, 13, "This slide matters")], ProcessingStats(), root / "models",
                screenshots=saved,
            )

            image = root / "meeting notes_images" / capture.name
            self.assertEqual(image.read_bytes(), b"png bytes")
            self.assertIn("## Screenshots", rendered)
            self.assertIn("Time in recording: 00:00:12.35", rendered)
            self.assertIn("![Screen capture at 00:00:12.35](meeting%20notes_images/screenshot-001.png)", rendered)
            self.assertLess(rendered.index("## Screenshots"), rendered.index("## Transcript"))

    def test_media_is_moved_to_match_transcript_stem(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / "original.mp4"; output = root / "Meeting Notes.md"; source.write_bytes(b"media")
            renamed = rename_media_to_match_output(source, output)
            self.assertEqual(renamed, root / "Meeting Notes.mp4"); self.assertTrue(renamed.is_file()); self.assertFalse(source.exists())

    def test_media_is_renamed_in_original_folder_when_output_is_elsewhere(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source_dir = root / "recordings"; output_dir = root / "transcripts"; source_dir.mkdir(); output_dir.mkdir()
            source = source_dir / "original.mp4"; source.write_bytes(b"media")
            renamed = rename_media_to_match_output(source, output_dir / "Meeting Notes.md")
            self.assertEqual(renamed, source_dir / "Meeting Notes.mp4"); self.assertTrue(renamed.is_file()); self.assertFalse((output_dir / "Meeting Notes.mp4").exists())

    def test_append_markdown_content_attributes_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meeting.md"; atomic_write(path, "# Transcript\n")
            append_markdown_content(path, "Alex", "Follow-up message")
            text = path.read_text(encoding="utf-8")
            self.assertIn("## Additional content", text); self.assertIn("**Provided by:** Alex", text); self.assertIn("Follow-up message", text)

    def test_output_filename_replaces_slashes_and_other_windows_invalid_characters(self):
        self.assertEqual(
            sanitize_output_filename("TB CI/CD using TeamCity-20260930.md"),
            "TB CI-CD using TeamCity-20260930.md",
        )
        self.assertEqual(sanitize_output_filename(r"bad\name:?.txt"), "bad-name--.md")

    def test_output_filename_cannot_be_a_windows_device_name(self):
        self.assertEqual(sanitize_output_filename("CON.txt"), "-CON.md")

    def test_empty_output_filename_remains_invalid(self):
        self.assertEqual(sanitize_output_filename("   "), "")
