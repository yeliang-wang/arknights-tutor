import os
from threading import Event

import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QMessageBox

from battle_coach.desktop import observation_panel as obs


def _result(n):
    return {
        "scene": ("暂停", "战斗", "未知")[n],
        "stage": "1-7",
        "names": [],
        "fields": {},
        "board": {},
        "evidence": [f"识别依据 {n}"],
    }


@pytest.fixture()
def panel(qtbot, monkeypatch):
    monkeypatch.setattr(
        obs.vision, "recognize_frame", lambda frame, **_: _result(int(frame[0, 0, 0]))
    )
    widget = obs.ObservationPanel()
    qtbot.addWidget(widget)
    widget.resize(480, 350)
    widget.show()
    return widget


@pytest.fixture()
def paths(tmp_path):
    files = []
    for i in range(3):
        path = tmp_path / f"样例{i}.png"
        Image.new("RGB", (640, 360), (i, i, i)).save(path)
        os.utime(path, (100000 + i * 4, 100000 + i * 4))
        files.append(str(path))
    return files


def test_loading_and_seeking(panel, paths, qtbot):
    modes, rows, changes = [], [], []
    panel.sourceChanged.connect(modes.append)
    panel.observed.connect(rows.append)
    panel.invalidated.connect(lambda: changes.append(True))
    panel.load_paths(paths)
    qtbot.waitUntil(lambda: len(rows) == 1)
    assert panel.active_mode == "回放" and panel.position_ms == 0
    assert not panel._preview.pixmap().isNull()
    assert "识别依据 0" in panel._text.toPlainText()
    panel._play.click()
    assert panel._next.isActive()
    panel._play.click()
    assert not panel._next.isActive()
    panel._forward.click()
    qtbot.waitUntil(lambda: len(rows) == 2)
    assert panel.position_ms == 4000 and rows[-1]["scene"] == "战斗"
    panel._jump(0)
    qtbot.waitUntil(lambda: len(rows) == 3)
    assert panel.position_ms == 0 and len(changes) == 3
    panel._play.click()
    panel._advance()
    qtbot.waitUntil(lambda: len(rows) == 4)
    assert rows[-1]["scene"] == "战斗"
    panel.load_paths(paths[:1])
    qtbot.waitUntil(lambda: len(rows) == 5)
    assert not panel._controls.isVisible()
    panel.stop()
    assert modes == ["回放", "单图", "无"] and not panel._text.toPlainText()


def test_user_supplied_order_and_failed_input(panel, paths, qtbot):
    rows = []
    panel.observed.connect(rows.append)
    panel.load_paths([paths[1], paths[0], paths[2] + ".missing"])
    qtbot.waitUntil(lambda: len(rows) == 1)
    assert rows[0]["scene"] == "战斗"
    panel._seek.setValue(1)
    qtbot.waitUntil(lambda: len(rows) == 2)
    assert panel.position_ms == 3000
    panel._seek.setValue(2)
    qtbot.waitUntil(lambda: not panel._busy)
    assert len(rows) == 2 and not panel._details.isEnabled()


@pytest.mark.parametrize("stop", [True, False])
def test_old_result_dropped_and_pending_replaced(
    panel, paths, monkeypatch, qtbot, stop
):
    started = Event()
    release = Event()
    rows, calls = [], []

    def read(frame, **kwargs):
        n = int(frame[0, 0, 0])
        calls.append(n)
        started.set()
        release.wait(3)
        return _result(n)

    monkeypatch.setattr(obs.vision, "recognize_frame", read)
    panel.observed.connect(rows.append)
    panel.load_paths(paths)
    qtbot.waitUntil(started.is_set)
    panel._jump(1)
    panel._jump(2)
    if stop:
        panel.stop()
    release.set()
    qtbot.waitUntil(lambda: not panel._busy)
    assert calls == ([0] if stop else [0, 2])
    assert rows == ([] if stop else [_result(2)])


class _Window:
    title = "测试窗口"
    value = 0
    closed = False

    def read(self):
        if self.closed:
            raise RuntimeError()
        return np.full((360, 640, 3), self.value, np.uint8)

    def stop(self):
        self.closed = True


def test_consent_stability_immediate_invalidation_and_timeout(
    panel, monkeypatch, qtbot
):
    rows, revoked = [], []
    target = _Window()
    consent = QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *_: consent)
    monkeypatch.setattr(obs.capture, "pick_window", lambda _: target)
    panel._pick()
    assert panel.active_mode == "无"
    consent = QMessageBox.StandardButton.Yes
    panel._pick()
    panel._poll.stop()
    panel._watch.stop()
    assert panel.active_mode == "实时"
    panel.observed.connect(rows.append)
    panel.invalidated.connect(lambda: revoked.append(True))

    def sample(n):
        target.value = n
        panel._sample()
        qtbot.waitUntil(lambda: not panel._busy)

    sample(0)
    assert not rows
    sample(0)
    sample(0)
    assert rows == [_result(0)] and not revoked
    sample(1)
    assert len(revoked) == 1 and len(rows) == 1
    sample(1)
    assert rows[-1]["scene"] == "战斗"
    sample(2)
    sample(2)
    assert len(revoked) == 2 and len(rows) == 2
    panel._last_frame -= 2
    panel._check_timeout()
    assert panel.active_mode == "无" and target.closed


def test_window_error_suppresses_observations(panel, monkeypatch):
    target = _Window()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes
    )
    monkeypatch.setattr(obs.capture, "pick_window", lambda _: target)
    panel._pick()
    target.closed = True
    panel._sample()
    assert panel.active_mode == "无" and not panel._poll.isActive()


def test_import_confirmation_shows_thumbnails_and_preserves_drag_order(panel, paths):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    timer = QTimer(panel)
    timer.setInterval(20)
    ticks = []

    def reorder():
        dialog = QApplication.activeModalWidget()
        if not dialog:
            return
        listing = dialog.findChild(obs._FileList)
        ticks.append(True)
        if len(ticks) > 100:
            timer.stop()
            dialog.reject()
        elif not listing.item(1).icon().isNull():
            timer.stop()
            listing.insertItem(0, listing.takeItem(1))
            listing.takeItem(2)
            dialog.accept()

    timer.timeout.connect(reorder)
    timer.start()
    assert obs._ordered(panel, paths) == [paths[1], paths[0]]
