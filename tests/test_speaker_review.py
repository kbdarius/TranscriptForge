import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from transcriptforge.controller import TranscriptionController
from transcriptforge.speakers import SpeakerAnalysis, SpeakerCluster, SpeakerProfileStore


class SpeakerReviewTests(unittest.TestCase):
    def test_repeat_recheck_only_returns_uncertain_rows_and_only_saves_manual_learn_examples(self):
        vectors = [[1, 0, 0], [0, 1, 0], [.99, .1, 0], [.1, .99, 0], [0, 0, 1]]
        clusters = [
            SpeakerCluster(f"S{index}", vector, [(index, index + 1)], [(index, index + 1)])
            for index, vector in enumerate(vectors, 1)
        ]
        rounds = []

        def respond(kind, payload):
            if kind != "speaker_review":
                return
            rounds.append([cluster.identifier for cluster in payload["clusters"]])
            if len(rounds) == 1:
                controller.set_speaker_names({"S1": "Greg"}, {"S1": False}, recheck=True)
            elif len(rounds) == 2:
                controller.set_speaker_names({"S2": "Keivan"}, recheck=True)
            else:
                controller.set_speaker_names({"S5": ""})

        controller = TranscriptionController(respond)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile_path = root / "profiles.json"
            with patch("transcriptforge.speakers.profiles_path", return_value=profile_path):
                names = controller._review_speakers(
                    SpeakerAnalysis(clusters, []), root / "decoded.wav", root / "meeting.wav", None, False
                )
            self.assertEqual(rounds, [["S1", "S2", "S3", "S4", "S5"], ["S2", "S4", "S5"], ["S5"]])
            self.assertEqual(names, {"S1": "Greg", "S2": "Keivan", "S3": "Greg", "S4": "Keivan"})
            self.assertEqual(SpeakerProfileStore(profile_path).profiles, {"Keivan": [[0, 1, 0]]})
            self.assertFalse((root / "meeting-speaker-profiles.json").exists())
