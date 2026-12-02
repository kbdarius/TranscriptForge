import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from transcriptforge.controller import TranscriptionController
from transcriptforge.media import (
    FILE_ATTRIBUTE_OFFLINE,
    FILE_ATTRIBUTE_RECALL_ON_OPEN,
    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
    source_requires_download,
    wait_for_local_media,
)


class MediaDownloadTests(unittest.TestCase):
    def test_detects_windows_cloud_placeholder_attributes(self):
        source = Mock()
        source.stat.return_value = SimpleNamespace(
            st_file_attributes=FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
        )

        self.assertTrue(source_requires_download(source))

    def test_local_source_does_not_start_hydration(self):
        reader = Mock()
        source = Path("local-recording.mp4")

        with patch("transcriptforge.media.source_requires_download", return_value=False):
            wait_for_local_media(source, threading.Event(), hydration_reader=reader)

        reader.assert_not_called()

    def test_placeholder_is_hydrated_and_wait_reports_status(self):
        source = Path("online-recording.mp4")
        ready = threading.Event()
        statuses = []

        def reader(_source, _cancel_event):
            ready.set()

        with patch("transcriptforge.media.source_requires_download", side_effect=lambda _source: not ready.is_set()):
            wait_for_local_media(
                source,
                threading.Event(),
                statuses.append,
                poll_interval=0.001,
                hydration_reader=reader,
            )

        self.assertTrue(ready.is_set())
        self.assertTrue(any("Select Cancel" in status for status in statuses))

    def test_each_cloud_placeholder_attribute_is_detected(self):
        source = Mock()
        for attribute in (
            FILE_ATTRIBUTE_OFFLINE,
            FILE_ATTRIBUTE_RECALL_ON_OPEN,
            FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS,
        ):
            with self.subTest(attribute=attribute):
                source.stat.return_value = SimpleNamespace(st_file_attributes=attribute)
                self.assertTrue(source_requires_download(source))

    def test_missing_windows_attributes_is_local(self):
        source = Mock()
        source.stat.return_value = SimpleNamespace()

        self.assertFalse(source_requires_download(source))

    def test_cancelled_wait_returns_promptly(self):
        source = Path("online-recording.mp4")
        cancel_event = threading.Event()
        cancel_event.set()

        with patch("transcriptforge.media.source_requires_download", return_value=True):
            with self.assertRaisesRegex(InterruptedError, "try again later"):
                wait_for_local_media(source, cancel_event)

    def test_hydration_error_is_actionable(self):
        source = Path("online-recording.mp4")

        def reader(_source, _cancel_event):
            raise OSError("network unavailable")

        with patch("transcriptforge.media.source_requires_download", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "Make the file available offline"):
                wait_for_local_media(source, threading.Event(), poll_interval=0.001, hydration_reader=reader)

    def test_cancellation_does_not_wait_for_blocked_hydration_reader(self):
        source = Path("online-recording.mp4")
        cancel_event = threading.Event()
        reader_started = threading.Event()
        release_reader = threading.Event()
        errors = []

        def reader(_source, _cancel_event):
            reader_started.set()
            release_reader.wait(2)

        def wait():
            try:
                wait_for_local_media(source, cancel_event, poll_interval=0.001, hydration_reader=reader)
            except Exception as exc:
                errors.append(exc)

        with patch("transcriptforge.media.source_requires_download", return_value=True):
            waiter = threading.Thread(target=wait)
            waiter.start()
            self.assertTrue(reader_started.wait(1))
            cancel_event.set()
            waiter.join(1)
            release_reader.set()

        self.assertFalse(waiter.is_alive())
        self.assertIsInstance(errors[0], InterruptedError)

    def test_controller_cancels_before_decode_when_download_wait_is_cancelled(self):
        events = []
        controller = TranscriptionController(lambda kind, value=None: events.append((kind, value)))

        with (
            patch("transcriptforge.controller.source_requires_download", return_value=True),
            patch("transcriptforge.controller.wait_for_local_media", side_effect=InterruptedError("wait cancelled")),
            patch("transcriptforge.controller.decode_to_wav") as decode,
        ):
            controller._run(
                Path("online.mp4"), Path("output.md"), "small.en", "en", False, True,
                False, True, False, None, None, False, False, "", "", "", "github_copilot",
            )

        decode.assert_not_called()
        self.assertIn(("cancelled", "wait cancelled"), events)

    def test_controller_waits_for_download_before_decode(self):
        order = []
        controller = TranscriptionController()

        def waited(*_args, **_kwargs):
            order.append("wait")

        def decoded(*_args, **_kwargs):
            order.append("decode")
            raise RuntimeError("stop after ordering check")

        with (
            patch("transcriptforge.controller.source_requires_download", return_value=True),
            patch("transcriptforge.controller.wait_for_local_media", side_effect=waited),
            patch("transcriptforge.controller.decode_to_wav", side_effect=decoded),
        ):
            controller._run(
                Path("online.mp4"), Path("output.md"), "small.en", "en", False, True,
                False, True, False, None, None, False, False, "", "", "", "github_copilot",
            )

        self.assertEqual(order, ["wait", "decode"])


if __name__ == "__main__":
    unittest.main()
