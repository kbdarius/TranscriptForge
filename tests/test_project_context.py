import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from transcriptforge.app import App
from transcriptforge.project_context import candidates, excerpt, remember


class ProjectContextTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        settings = patch("transcriptforge.project_context.settings_dir", return_value=self.root)
        settings.start()
        self.addCleanup(settings.stop)
        self.projects = []
        for name in ("DIU", "BESS"):
            path = self.root / "Code" / name / "PROJECT_CONTEXT.yaml"
            path.parent.mkdir(parents=True)
            path.write_text("project: " + name)
            self.projects.append(path)

    def test_nested_project_and_remembered_override(self):
        folder = self.projects[0].parent / "Meetings" / "Daily"
        self.assertEqual(candidates(folder, "")[1][0], self.projects[0])
        remember(folder, self.projects[1])
        with patch("transcriptforge.project_context._files", side_effect=AssertionError):
            self.assertEqual(candidates(folder, "")[1], [self.projects[1]])
        self.assertEqual(candidates(folder.parent, "")[1][0], self.projects[0])
        self.projects[1].unlink()
        self.assertEqual(candidates(folder, "")[1][0], self.projects[0])

    def test_matching_outside_code_and_ambiguous_title(self):
        folder = self.root / "Management" / "Daily"
        self.assertEqual(candidates(folder, "DIU review")[1][0], self.projects[0])
        self.assertTrue(candidates(folder, "DIU and BESS")[0].startswith("Choose"))

    def test_bounded_preview_includes_local_reference_not_paths(self):
        project = self.projects[0]
        ref = project.parent / "agent" / "references" / "scope.yaml"
        ref.parent.mkdir(parents=True)
        ref.write_text("description: charger\n" + "x" * 10000)
        project.write_text("api_key: private\n  path: agent/references/scope.yaml\n  path: ../outside.yaml\n")
        text = excerpt(project)
        self.assertIn("charger", text)
        self.assertNotIn("private", text)
        self.assertNotIn("path:", text)
        self.assertLessEqual(len(text), 8600)

    @patch("transcriptforge.app.choose_context")
    def test_job_choice_respects_folder_and_master_switch(self, choose):
        def var(value):
            return SimpleNamespace(get=lambda: value)
        app = SimpleNamespace(_job_summary=None, _ai_summary_features_are_enabled=Mock(return_value=True),
                              generate_copilot_summary=var(True), folder_var=var(self.root),
                              summary_provider_var=var("chatgpt"), copilot_model_var=var("chosen"),
                              input_var=var("input"), selected_outlook_meeting=None,
                              filename_var=var("meeting.md"), summary_project_context_var=var("aliases"))
        choose.side_effect = [(True, "approved"), (True, ""), (False, "")]
        self.assertIn("approved", App._choose_summary(app)[1])
        self.assertIn("approved", App._choose_summary(app)[1])
        app.folder_var = var(self.root / "other")
        self.assertEqual(App._choose_summary(app), (True, "aliases"))
        self.assertFalse(App._choose_summary(app, force=True)[0])
        app._ai_summary_features_are_enabled.return_value = False
        self.assertEqual(App._choose_summary(app), (False, ""))
        self.assertEqual(choose.call_count, 3)
