"""Window-only input. No monitor, desktop, matching by title or file fallback."""

from __future__ import annotations

import ctypes as ct
import os
import sys
from ctypes import wintypes as wt
from dataclasses import dataclass
from threading import Lock
from time import monotonic

import numpy as np


@dataclass(frozen=True)
class _Target:
    hwnd: int
    pid: int
    title: str
    kind: str


class _Windows:
    def __init__(self):
        self.api = api = ct.WinDLL("user32", use_last_error=True)
        self.callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        for key, args, result in (
            ("EnumWindows", (self.callback, wt.LPARAM), wt.BOOL),
            ("IsWindowVisible", (wt.HWND,), wt.BOOL),
            ("IsIconic", (wt.HWND,), wt.BOOL),
            ("GetWindowThreadProcessId", (wt.HWND, ct.POINTER(wt.DWORD)), wt.DWORD),
            ("GetWindowTextW", (wt.HWND, wt.LPWSTR, ct.c_int), ct.c_int),
            ("GetClassNameW", (wt.HWND, wt.LPWSTR, ct.c_int), ct.c_int),
            ("GetShellWindow", (), wt.HWND),
            ("GetDesktopWindow", (), wt.HWND),
            ("GetForegroundWindow", (), wt.HWND),
        ):
            func = getattr(api, key)
            func.argtypes, func.restype = args, result

    def pid(self, hwnd):
        pid = wt.DWORD()
        self.api.GetWindowThreadProcessId(hwnd, ct.byref(pid))
        return pid.value

    def target(self, hwnd) -> _Target | None:
        api = self.api
        if (
            not hwnd
            or hwnd in (api.GetDesktopWindow(), api.GetShellWindow())
            or not api.IsWindowVisible(hwnd)
            or api.IsIconic(hwnd)
        ):
            return None
        pid = self.pid(hwnd)
        if not pid or pid == os.getpid():
            return None
        title, kind = ct.create_unicode_buffer(1024), ct.create_unicode_buffer(256)
        if (
            not api.GetWindowTextW(hwnd, title, len(title))
            or not api.GetClassNameW(hwnd, kind, len(kind))
            or kind.value
            in {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
        ):
            return None
        return _Target(hwnd, pid, title.value, kind.value)

    def choices(self):
        targets = {}

        @self.callback
        def collect(hwnd, _):
            if item := self.target(hwnd):
                targets[f"[{hwnd:X}] {item.title}"] = item
            return True

        if not self.api.EnumWindows(collect, 0):
            raise RuntimeError("无法列出可见窗口。")
        return targets

    def valid(self, target):
        current = self.api.GetForegroundWindow()
        return self.target(target.hwnd) == target and (
            current == target.hwnd or self.pid(current) == os.getpid()
        )


class WindowCapture:
    """Keep a single owned BGR frame, consumed at most once. Poll on a timer."""

    def __init__(self, windows, target, backend):
        self.title = target.title
        self._windows, self._target = windows, target
        self._lock = Lock()
        self._latest = self._control = None
        self._ended = False
        self._last = monotonic()
        if not target.hwnd or windows.target(target.hwnd) != target:
            raise RuntimeError("窗口已变化，请重新选择。")
        self._source = backend(
            window_hwnd=target.hwnd, cursor_capture=False, minimum_update_interval=500
        )

        @self._source.event
        def on_frame_arrived(frame, capture_control):
            if not self._windows.valid(target):
                on_closed()
            with self._lock:
                if self._ended:
                    capture_control.stop()
                    return
                self._latest = frame.frame_buffer[:, :, :3].copy()
                self._last = monotonic()

        @self._source.event
        def on_closed():
            with self._lock:
                self._ended = True
                self._latest = None

        self._control = self._source.start_free_threaded()

    def read(self) -> np.ndarray | None:
        valid = self._windows.valid(self._target)
        with self._lock:
            if valid and not self._ended and monotonic() - self._last < 1.5:
                image, self._latest = self._latest, None
                return image
        self.stop()
        raise RuntimeError("所选窗口已失效、切换或停止更新，请重新选择。")

    def stop(self):
        with self._lock:
            self._ended = True
            self._latest = None
            control, self._control = self._control, None
        # The capture thread may be returning from a callback.
        if control and not control.is_finished():
            control.stop()


def pick_window(parent=None) -> WindowCapture | None:
    """Show a window-only picker on Windows. Call after the application's consent gate."""
    if sys.platform != "win32":
        raise RuntimeError("选窗仅适用于 Windows。请导入本地截图。")
    from PySide6.QtWidgets import QInputDialog
    from windows_capture import WindowsCapture

    windows = _Windows()
    options = windows.choices()
    if not options:
        raise RuntimeError("没有可观察的窗口。")
    label, selected = QInputDialog.getItem(
        parent,
        "只读观察",
        "选择有权观察的窗口，切到其他应用后需重选。",
        ["请选择一个窗口", *options],
        0,
        False,
    )
    if not selected or label not in options:
        return None
    try:
        return WindowCapture(windows, options[label], WindowsCapture)
    except Exception as exc:
        raise RuntimeError("未能启动窗口采集，请检查窗口及系统支持。") from exc


def test_widget_frame(widget) -> np.ndarray:
    """Test harness for an application-owned Qt widget. Never used as desktop fallback."""
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QWidget

    if (
        not isinstance(widget, QWidget)
        or not widget.isVisible()
        or widget.isMinimized()
    ):
        raise RuntimeError("请先显示自有测试窗口。")
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_BGR888)
    pixels = np.frombuffer(image.constBits(), dtype=np.uint8)
    return (
        pixels.reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
        .reshape(image.height(), image.width(), 3)
        .copy()
    )
