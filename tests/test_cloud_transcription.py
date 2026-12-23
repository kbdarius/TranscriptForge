import io
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import numpy as np

from transcriptforge import cloud_transcription as cloud


class CloudTests(unittest.TestCase):
    def test_speaker_turns_and_long_audio_have_no_gaps(self):
        analysis = SimpleNamespace(interval_labels=[(0, 2, "a"), (2, 4, "b"), (4, 6, "c")])
        chunks = list(cloud.chunks(np.zeros(9800), 100, analysis, {"a": "A", "b": "A", "c": "B"}))
        self.assertEqual(chunks[0], (0, 400))
        self.assertEqual(chunks[-1][1], 9800)
        self.assertTrue(all(a[1] == b[0] for a, b in zip(chunks, chunks[1:])))
        self.assertTrue(all(0 < end - start <= 4500 for start, end in chunks))

    @patch("transcriptforge.cloud_transcription.api_key", return_value="example")
    @patch("transcriptforge.cloud_transcription.request.urlopen")
    def test_model_check_then_wav(self, send, _key):
        send.side_effect = [io.BytesIO(b'{"id":"gpt-transcribe"}'), io.BytesIO(b'{"text":"Example"}')]
        cloud.check_access("example")
        self.assertIsNone(send.call_args.args[0].data)
        progress = []
        segments, _ = cloud.transcribe_cloud(np.ones(16000), 16000, None, {}, "en",
                                             threading.Event(), lambda _: None, progress.append)
        req = send.call_args.args[0]
        self.assertEqual(req.full_url, "https://api.openai.com/v1/audio/transcriptions")
        self.assertIn(b"RIFF", req.data)
        self.assertIn(b"gpt-transcribe", req.data)
        self.assertIn(b'name="languages[]"', req.data)
        self.assertEqual((segments[0].text, segments[0].end), ("Example", 1))
        self.assertEqual(progress, [1])

    @patch("transcriptforge.cloud_transcription.request.urlopen")
    def test_rejected_key_is_not_echoed(self, send):
        send.side_effect = HTTPError("url", 401, "private-value", {}, None)
        with self.assertRaisesRegex(RuntimeError, "401") as caught:
            cloud.check_access("private-value")
        self.assertNotIn("private-value", str(caught.exception))

    @patch("transcriptforge.cloud_transcription.api_key", return_value="example")
    @patch("transcriptforge.cloud_transcription._upload")
    def test_cancel_stops_next_upload(self, upload, _key):
        cancel = threading.Event()
        upload.side_effect = lambda *_: cancel.set()
        with self.assertRaises(InterruptedError):
            cloud.transcribe_cloud(np.ones(960000), 16000, None, {}, "en", cancel, print, print)
        self.assertEqual(upload.call_count, 1)
