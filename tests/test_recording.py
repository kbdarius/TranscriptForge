import threading
import unittest
import wave
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from transcriptforge.recording import PlaybackAudioRecorder, _new_recording_path


class _SequencedCapture:
    def __init__(self, count=6):
        self.read_started = [threading.Event() for _ in range(count)]
        self.release_read = [threading.Event() for _ in range(count)]
        self._index = 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def record(self, numframes):
        index = self._index
        self._index += 1
        self.read_started[index].set()
        self.release_read[index].wait(timeout=2)
        return np.full((numframes, 2), (index + 1) / 10, dtype=np.float32)


class PlaybackAudioRecorderTests(unittest.TestCase):
    def test_recording_path_is_safe_and_unique(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            timestamp = datetime(2026, 9, 30, 12, 34, 56)
            first = _new_recording_path(folder, timestamp)
            first.touch()

            second = _new_recording_path(folder, timestamp)

            self.assertEqual(first.name, "system-recording-20260930-123456.wav")
            self.assertEqual(second.name, "system-recording-20260930-123456-1.wav")
            self.assertNotIn("/", second.name)

    def test_fake_loopback_capture_writes_a_finalized_pcm_wav(self):
        with TemporaryDirectory() as directory:
            capture = _SequencedCapture()
            started = threading.Event()
            finished = threading.Event()
            events = []

            def callback(kind, value):
                events.append((kind, value))
                if kind == "started":
                    started.set()
                if kind in {"completed", "error"}:
                    finished.set()

            recorder = PlaybackAudioRecorder(
                Path(directory),
                callback,
                recorder_factory=lambda _rate, _blocksize: (capture, 2),
            )
            output_path = recorder.start()
            try:
                self.assertTrue(started.wait(timeout=2))
                self.assertTrue(capture.read_started[0].wait(timeout=2))
                capture.release_read[0].set()
                self.assertTrue(capture.read_started[1].wait(timeout=2))
                self.assertAlmostEqual(recorder.recorded_seconds, 2048 / recorder.sample_rate)
                recorder.stop()
                capture.release_read[1].set()
                self.assertTrue(finished.wait(timeout=2))
            finally:
                recorder.stop()
                for gate in capture.release_read:
                    gate.set()
                recorder.join(timeout=2)

            self.assertEqual([kind for kind, _value in events], ["started", "completed"])
            with wave.open(str(output_path), "rb") as recording:
                self.assertEqual(recording.getnchannels(), 2)
                self.assertEqual(recording.getsampwidth(), 2)
                self.assertEqual(recording.getframerate(), 48_000)
                self.assertGreater(recording.getnframes(), 0)

    def test_pause_discards_paused_and_transition_audio_then_resume_writes(self):
        with TemporaryDirectory() as directory:
            capture = _SequencedCapture()
            finished = threading.Event()
            events = []

            def callback(kind, value):
                events.append((kind, value))
                if kind in {"completed", "error"}:
                    finished.set()

            recorder = PlaybackAudioRecorder(
                Path(directory),
                callback,
                recorder_factory=lambda _rate, _blocksize: (capture, 2),
            )
            output_path = recorder.start()
            try:
                self.assertTrue(capture.read_started[0].wait(timeout=2))
                capture.release_read[0].set()
                self.assertTrue(capture.read_started[1].wait(timeout=2))
                self.assertTrue(recorder.pause())
                self.assertTrue(recorder.pause())
                capture.release_read[1].set()
                self.assertTrue(capture.read_started[2].wait(timeout=2))
                self.assertTrue(recorder.resume())
                self.assertTrue(recorder.resume())
                capture.release_read[2].set()
                self.assertTrue(capture.read_started[3].wait(timeout=2))
                capture.release_read[3].set()
                self.assertTrue(capture.read_started[4].wait(timeout=2))
                recorder.stop()
                capture.release_read[4].set()
                self.assertTrue(finished.wait(timeout=2))
            finally:
                recorder.stop()
                for gate in capture.release_read:
                    gate.set()
                recorder.join(timeout=2)

            self.assertEqual([kind for kind, _value in events], ["started", "completed"])
            self.assertFalse(recorder.pause())
            self.assertFalse(recorder.resume())
            with wave.open(str(output_path), "rb") as recording:
                self.assertEqual(recording.getnframes(), 4096)
                self.assertAlmostEqual(recorder.recorded_seconds, recording.getnframes() / recording.getframerate())

    def test_stop_finishes_while_recording_is_paused(self):
        with TemporaryDirectory() as directory:
            capture = _SequencedCapture()
            finished = threading.Event()
            recorder = PlaybackAudioRecorder(
                Path(directory),
                lambda kind, _value: finished.set() if kind in {"completed", "error"} else None,
                recorder_factory=lambda _rate, _blocksize: (capture, 2),
            )
            recorder.start()
            try:
                self.assertTrue(capture.read_started[0].wait(timeout=2))
                capture.release_read[0].set()
                self.assertTrue(capture.read_started[1].wait(timeout=2))
                self.assertTrue(recorder.pause())
                recorder.stop()
                capture.release_read[1].set()
                self.assertTrue(finished.wait(timeout=2))
            finally:
                recorder.stop()
                for gate in capture.release_read:
                    gate.set()
                recorder.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
