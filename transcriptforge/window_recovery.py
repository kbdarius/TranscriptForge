"""Recover Windows desktop windows without restarting a job or changing Tk grabs."""

from __future__ import annotations

import ctypes
import os
import re
import time
import tkinter as tk
from ctypes import wintypes


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _recovered_bounds(rect, work):
    """Fit a misplaced window to its nearest monitor, including negative origins."""
    left, top, right, bottom = rect
    wl, wt, wr, wb = work
    width, height = min(right - left, wr - wl), min(bottom - top, wb - wt)
    x, y = max(wl, min(left, wr - width)), max(wt, min(top, wb - height))
    return x, y, width, height


def _title_reachable(rect, work_areas):
    left, top, right, bottom = rect
    return any(top >= wt and top + min(32, bottom - top) <= wb
               and min(right, wr) - max(left, wl) >= min(120, right - left)
               for wl, wt, wr, wb in work_areas)


class _Windows:
    def __init__(self):
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        self.callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.monitor_callback_type = ctypes.WINFUNCTYPE(
            wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
        signatures = {
            "EnumWindows": ([self.callback_type, wintypes.LPARAM], wintypes.BOOL),
            "EnumDisplayMonitors": ([wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                     self.monitor_callback_type, wintypes.LPARAM], wintypes.BOOL),
            "GetWindowTextW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            "GetClassNameW": ([wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            "GetAncestor": ([wintypes.HWND, wintypes.UINT], wintypes.HWND),
            "GetWindow": ([wintypes.HWND, wintypes.UINT], wintypes.HWND),
            "GetLastActivePopup": ([wintypes.HWND], wintypes.HWND),
            "IsWindowVisible": ([wintypes.HWND], wintypes.BOOL),
            "IsIconic": ([wintypes.HWND], wintypes.BOOL),
            "IsZoomed": ([wintypes.HWND], wintypes.BOOL),
            "GetWindowRect": ([wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL),
            "MonitorFromWindow": ([wintypes.HWND, wintypes.DWORD], wintypes.HANDLE),
            "GetMonitorInfoW": ([wintypes.HANDLE, ctypes.POINTER(_MonitorInfo)], wintypes.BOOL),
            "ShowWindowAsync": ([wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            "SetWindowPos": ([wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT], wintypes.BOOL),
            "SetForegroundWindow": ([wintypes.HWND], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = args, result

    def find_main_window(self):
        matches = []

        @self.callback_type
        def visit(hwnd, _):
            title, class_name = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(64)
            self.api.GetWindowTextW(hwnd, title, len(title))
            self.api.GetClassNameW(hwnd, class_name, len(class_name))
            if (class_name.value == "TkTopLevel"
                    and re.fullmatch(r"TranscriptForge v\d+\.\d+\.\d+", title.value)
                    and not self.api.GetWindow(hwnd, 4)):  # GW_OWNER
                matches.append(hwnd)
                return False
            return True

        self.api.EnumWindows(visit, 0)
        return matches[0] if matches else None

    def work_areas(self):
        areas = []

        @self.monitor_callback_type
        def visit(monitor, _dc, _rect, _data):
            info = _MonitorInfo()
            info.cbSize = ctypes.sizeof(info)
            if self.api.GetMonitorInfoW(monitor, ctypes.byref(info)):
                work = info.rcWork
                areas.append((work.left, work.top, work.right, work.bottom))
            return True

        self.api.EnumDisplayMonitors(None, None, visit, 0)
        return areas

    def usable(self, hwnd):
        if self.api.IsIconic(hwnd) or not self.api.IsWindowVisible(hwnd):
            return False
        rect = wintypes.RECT()
        if not self.api.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False
        if self.api.IsZoomed(hwnd):
            return bool(self.api.MonitorFromWindow(hwnd, 0))
        return _title_reachable((rect.left, rect.top, rect.right, rect.bottom), self.work_areas())

    def fit(self, hwnd):
        # Never interpret Windows' minimized sentinel coordinates as saved geometry.
        if self.api.IsIconic(hwnd) or not self.api.IsWindowVisible(hwnd):
            return False
        if self.api.IsZoomed(hwnd):
            return True
        rect, info = wintypes.RECT(), _MonitorInfo()
        info.cbSize = ctypes.sizeof(info)
        monitor = self.api.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not (self.api.GetWindowRect(hwnd, ctypes.byref(rect))
                and self.api.GetMonitorInfoW(monitor, ctypes.byref(info))):
            return False
        if _title_reachable((rect.left, rect.top, rect.right, rect.bottom), self.work_areas()):
            return True  # Keep intentional placement across connected monitors.
        work = info.rcWork
        bounds = _recovered_bounds((rect.left, rect.top, rect.right, rect.bottom),
                                   (work.left, work.top, work.right, work.bottom))
        if bounds != (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top):
            # NOZORDER | NOACTIVATE | ASYNCWINDOWPOS; do not steal focus during map/focus checks.
            return bool(self.api.SetWindowPos(hwnd, None, *bounds, 0x0004 | 0x0010 | 0x4000))
        return True

    def restore(self, hwnd):
        if self.api.IsIconic(hwnd) or not self.api.IsWindowVisible(hwnd):
            if not self.api.ShowWindowAsync(hwnd, 9):  # SW_RESTORE
                return False
            # This runs only in the short-lived second launcher, never on the app UI thread.
            for _ in range(25):
                if not self.api.IsIconic(hwnd) and self.api.IsWindowVisible(hwnd):
                    break
                time.sleep(0.02)
        if not self.fit(hwnd):
            return False
        # Position changes in the other process are asynchronous too.
        for _ in range(25):
            if self.usable(hwnd):
                return True
            time.sleep(0.02)
        return False

    def activate(self, hwnd):
        # Capture the active dialog chain before restoring the owner changes activation.
        # Owned dialogs may be temporarily hidden while their owner is minimized.
        chain, seen = [hwnd], {hwnd}
        while True:
            popup = self.api.GetLastActivePopup(chain[-1])
            if not popup or popup in seen:
                break
            seen.add(popup)
            chain.append(popup)
        if not self.restore(hwnd):
            return False
        target = hwnd
        for popup in chain[1:]:
            # Do not resurrect a dialog deliberately withdrawn by the application.
            if not self.api.IsWindowVisible(popup) and not self.api.IsIconic(popup):
                break
            if not self.restore(popup):
                return False
            target = popup
        # Windows may decline foreground focus; never bypass its focus lock or leave topmost set.
        self.api.SetForegroundWindow(target)
        return True


def restore_existing_window():
    """Explicit manual relaunch restores the existing instance, including older versions."""
    if os.name != "nt":
        return False
    windows = _Windows()
    # The instance marker can exist briefly before Tk creates its top-level window.
    for attempt in range(20):
        hwnd = windows.find_main_window()
        if hwnd:
            return bool(windows.activate(hwnd))
        if attempt < 19:
            time.sleep(0.1)
    return False


def install_window_recovery(root):
    """Check startup and newly mapped/activated Tk windows without undoing user minimization."""
    if os.name != "nt":
        return
    windows = _Windows()
    pending = set()

    def check(window):
        pending.discard(window)
        try:
            if window.winfo_exists() and not window.overrideredirect():
                windows.fit(windows.api.GetAncestor(window.winfo_id(), 2))  # GA_ROOT, Tk wrapper
        except tk.TclError:
            pass  # A dialog can close before its idle callback runs.

    def on_window_event(event):
        window = event.widget
        if isinstance(window, (tk.Tk, tk.Toplevel)) and window not in pending:
            pending.add(window)
            root.after_idle(lambda: check(window))

    def startup():
        if str(root.state()) in {"iconic", "withdrawn"}:
            root.deiconify()
        check(root)

    root.bind_all("<Map>", on_window_event, add="+")
    root.bind_all("<FocusIn>", on_window_event, add="+")
    root.after_idle(startup)
