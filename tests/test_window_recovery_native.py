"""Opt-in Windows/Tk smoke checks. Uses only disposable, empty test windows.

Run with TRANSCRIPTFORGE_NATIVE_WINDOW_TESTS=1 and no real TranscriptForge open.
"""

import ctypes
import os
import subprocess
import sys
import time
import tkinter as tk
import unittest
from ctypes import wintypes

from transcriptforge.window_recovery import _MonitorInfo, _Windows, install_window_recovery


@unittest.skipUnless(os.name == "nt" and os.environ.get("TRANSCRIPTFORGE_NATIVE_WINDOW_TESTS") == "1",
                     "opt-in Windows desktop test")
class NativeWindowRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.windows = _Windows()
        if self.windows.find_main_window():
            self.skipTest("A real TranscriptForge window is open; leave it undisturbed")
        self.root = tk.Tk()
        self.root.title("TranscriptForge v0.0.0")
        self.root.geometry("500x300+100+100")
        self.entry = tk.Entry(self.root)
        self.entry.pack()
        install_window_recovery(self.root)
        self.pump()
        self.hwnd = self.windows.api.GetAncestor(self.root.winfo_id(), 2)

    def tearDown(self):
        self.root.destroy()

    def pump(self, duration=0.15):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)

    def relaunch(self):
        # Restore from a separate process while Tk continues processing window messages.
        process = subprocess.Popen(
            [sys.executable, "-c", "from transcriptforge.window_recovery import restore_existing_window; "
             "raise SystemExit(0 if restore_existing_window() else 1)"],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            deadline = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < deadline:
                self.pump(0.02)
            self.assertEqual(process.poll(), 0, "Recovery helper did not finish successfully")
            self.pump()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

    def assert_on_screen(self, hwnd):
        rect = wintypes.RECT()
        self.assertTrue(self.windows.api.GetWindowRect(hwnd, ctypes.byref(rect)))
        self.assertFalse(self.windows.api.IsIconic(hwnd))
        self.assertTrue(self.windows.api.IsWindowVisible(hwnd))
        monitor = self.windows.api.MonitorFromWindow(hwnd, 0)
        self.assertTrue(monitor)
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        self.assertTrue(self.windows.api.GetMonitorInfoW(monitor, ctypes.byref(info)))
        work = info.rcWork
        self.assertGreaterEqual(rect.left, work.left)
        self.assertGreaterEqual(rect.top, work.top)
        self.assertLessEqual(rect.right, work.right)
        self.assertLessEqual(rect.bottom, work.bottom)
        self.assertGreater(rect.right - rect.left, 100)

    def test_minimize_remains_minimized_until_manual_relaunch(self):
        self.entry.insert(0, "preserve current job state")
        self.root.iconify()
        self.pump()
        self.assertTrue(self.windows.api.IsIconic(self.hwnd))
        self.relaunch()
        self.assert_on_screen(self.hwnd)
        self.assertEqual(self.entry.get(), "preserve current job state")

    def test_relaunch_recovers_disconnected_monitor_position(self):
        self.root.geometry("500x300+30000+30000")
        self.pump()
        self.relaunch()
        self.assert_on_screen(self.hwnd)

    def test_relaunch_preserves_maximized_state(self):
        self.root.state("zoomed")
        self.pump()
        self.relaunch()
        self.assertTrue(self.windows.api.IsZoomed(self.hwnd))

    def test_minimized_maximized_window_restores_maximized(self):
        self.root.state("zoomed")
        self.pump()
        self.root.iconify()
        self.pump()
        self.relaunch()
        self.assertTrue(self.windows.api.IsZoomed(self.hwnd))

    def test_modal_grab_and_entry_focus_survive_recovery(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("TranscriptForge v0.0.0 - Review")
        dialog.transient(self.root)
        entry = tk.Entry(dialog)
        entry.pack()
        self.pump()
        dialog.grab_set()
        entry.focus_force()
        self.pump()
        self.root.iconify()
        self.pump()
        self.relaunch()
        self.assert_on_screen(self.hwnd)
        self.assert_on_screen(self.windows.api.GetAncestor(dialog.winfo_id(), 2))
        self.assertEqual(self.root.grab_current(), dialog)
        self.assertEqual(self.root.focus_get(), entry)
        foreground = self.windows.api.GetForegroundWindow
        foreground.argtypes, foreground.restype = [], wintypes.HWND
        self.assertEqual(foreground(), self.windows.api.GetAncestor(dialog.winfo_id(), 2))

    def test_map_recovers_offscreen_window_without_relaunch(self):
        self.root.withdraw()
        self.root.geometry("500x300+30000+30000")
        self.root.deiconify()
        self.pump()
        self.assert_on_screen(self.hwnd)

    def test_taskbar_restore_repairs_offscreen_window(self):
        self.root.geometry("500x300+30000+30000")
        self.pump()
        self.root.iconify()
        self.pump()
        self.assertTrue(self.windows.api.IsIconic(self.hwnd))
        post = self.windows.api.PostMessageW
        post.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        post.restype = wintypes.BOOL
        self.assertTrue(post(self.hwnd, 0x0112, 0xF120, 0))  # WM_SYSCOMMAND, SC_RESTORE
        self.pump()
        self.assert_on_screen(self.hwnd)


if __name__ == "__main__":
    unittest.main()
