import unittest
from unittest.mock import Mock, patch

from transcriptforge import window_recovery as recovery


class WindowRecoveryTests(unittest.TestCase):
    def test_visible_window_keeps_its_position_and_size(self):
        self.assertEqual(recovery._recovered_bounds((60, 60, 1026, 779), (0, 0, 1920, 1032)),
                         (60, 60, 966, 719))

    def test_disconnected_monitor_position_moves_to_work_area(self):
        self.assertEqual(recovery._recovered_bounds((4500, 100, 5466, 819), (0, 0, 1920, 1032)),
                         (954, 100, 966, 719))

    def test_negative_monitor_origin_is_valid(self):
        self.assertEqual(recovery._recovered_bounds((-1800, 100, -834, 819), (-1920, 0, 0, 1080)),
                         (-1800, 100, 966, 719))

    def test_reachable_window_spanning_connected_monitors_is_preserved(self):
        self.assertTrue(recovery._title_reachable(
            (1500, 100, 2500, 800), [(0, 0, 1920, 1080), (1920, 0, 3840, 1080)]))

    def test_tiny_visible_edge_and_hidden_title_are_not_usable(self):
        self.assertFalse(recovery._title_reachable((1910, 100, 2410, 800), [(0, 0, 1920, 1080)]))
        self.assertFalse(recovery._title_reachable((100, -600, 900, 100), [(0, 0, 1920, 1080)]))

    def test_oversized_window_fits_smaller_display_and_taskbar(self):
        self.assertEqual(recovery._recovered_bounds((100, -900, 2100, 800), (0, 40, 1280, 720)),
                         (0, 40, 1280, 680))

    def test_fit_ignores_minimized_coordinates_and_maximized_windows(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        for iconic, zoomed in [(True, False), (False, True)]:
            windows.api.IsIconic.return_value = iconic
            windows.api.IsZoomed.return_value = zoomed
            windows.fit(123)
        windows.api.GetWindowRect.assert_not_called()
        windows.api.SetWindowPos.assert_not_called()

    def test_manual_activation_preserves_visible_window_state(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.IsIconic.return_value = False
        windows.api.IsWindowVisible.return_value = True
        windows.fit = Mock()
        windows.usable = Mock(return_value=True)
        windows.restore(123)
        windows.api.ShowWindowAsync.assert_not_called()
        windows.fit.assert_called_once_with(123)

    def test_manual_activation_follows_modal_chain(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.GetLastActivePopup.side_effect = [456, 789, 789]
        windows.api.IsWindowVisible.return_value = True
        windows.restore = Mock()
        windows.activate(123)
        self.assertEqual([call.args[0] for call in windows.restore.call_args_list], [123, 456, 789])
        windows.api.SetForegroundWindow.assert_called_once_with(789)

    def test_modal_chain_is_captured_before_owner_activation_changes_it(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.GetLastActivePopup.side_effect = lambda hwnd: {123: 456, 456: 456}[hwnd]
        windows.api.IsWindowVisible.return_value = True

        def restore(hwnd):
            if hwnd == 123:
                windows.api.GetLastActivePopup.side_effect = lambda hwnd: hwnd
            return True

        windows.restore = Mock(side_effect=restore)
        windows.activate(123)
        windows.api.SetForegroundWindow.assert_called_once_with(456)

    def test_hidden_dialog_is_not_resurrected(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.GetLastActivePopup.side_effect = [456, 456]
        windows.api.IsWindowVisible.return_value = False
        windows.api.IsIconic.return_value = False
        windows.restore = Mock()
        windows.activate(123)
        windows.restore.assert_called_once_with(123)
        windows.api.SetForegroundWindow.assert_called_once_with(123)

    def test_failed_restore_does_not_report_success(self):
        windows = Mock()
        windows.find_main_window.return_value = 123
        windows.activate.return_value = False
        with (
            patch.object(recovery.os, "name", "nt"),
            patch.object(recovery, "_Windows", return_value=windows),
        ):
            self.assertFalse(recovery.restore_existing_window())

    def test_native_show_failure_is_reported(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.IsIconic.return_value = True
        windows.api.ShowWindowAsync.return_value = False
        self.assertFalse(windows.restore(123))

    def test_restore_timeout_is_reported(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.IsIconic.return_value = True
        with patch.object(recovery.time, "sleep"):
            self.assertFalse(windows.restore(123))

    def test_position_failure_is_reported(self):
        windows = recovery._Windows.__new__(recovery._Windows)
        windows.api = Mock()
        windows.api.IsIconic.return_value = False
        windows.api.IsWindowVisible.return_value = True
        windows.fit = Mock(return_value=False)
        self.assertFalse(windows.restore(123))

    def test_manual_relaunch_waits_for_window_creation(self):
        windows = Mock()
        windows.find_main_window.side_effect = [None, None, 123]
        with (
            patch.object(recovery.os, "name", "nt"),
            patch.object(recovery, "_Windows", return_value=windows),
            patch.object(recovery.time, "sleep"),
        ):
            self.assertTrue(recovery.restore_existing_window())
        windows.activate.assert_called_once_with(123)

    def test_manual_relaunch_has_bounded_wait_if_window_is_missing(self):
        windows = Mock()
        windows.find_main_window.return_value = None
        with (
            patch.object(recovery.os, "name", "nt"),
            patch.object(recovery, "_Windows", return_value=windows),
            patch.object(recovery.time, "sleep"),
        ):
            self.assertFalse(recovery.restore_existing_window())
        windows.activate.assert_not_called()
        self.assertEqual(windows.find_main_window.call_count, 20)


if __name__ == "__main__":
    unittest.main()
