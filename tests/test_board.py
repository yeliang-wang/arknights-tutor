import threading

import pytest
from PySide6.QtCore import Qt

from battle_coach.desktop.tactical_map import BoardPanel
from battle_coach.sandbox import client as sandbox

MARK = {"operator": "克洛丝", "row": 3, "col": 2, "direction": "右"}
RANGES = {
    "上": [[3, 3]],
    "下": [[3, 3], [4, 2], [4, 3], [5, 3]],
    "左": [[4, 2]],
    "右": [[3, 3], [3, 4], [3, 5], [4, 2], [4, 3]],
}


@pytest.fixture
def panel(qtbot, monkeypatch):
    monkeypatch.setattr(sandbox, "compare", lambda *_: RANGES)
    widget = BoardPanel()
    qtbot.addWidget(widget)
    widget.configure("1-7", "克洛丝", "0")
    widget.resize(480, 360)
    widget.show()
    return widget


def select(qtbot, board, row, col):
    pos = board.grid.cell_rect(row, col).center().toPoint()
    qtbot.mouseClick(board.grid, Qt.MouseButton.LeftButton, pos=pos)


def test_manual_confirmation_and_plan_toggle(qtbot, panel):
    records = []
    panel.confirmed.connect(records.append)
    assert panel.width() <= 480 and panel.height() <= 360
    assert not panel.confirm_button.isEnabled()
    panel.plan.click()
    assert not panel.grid.show_plan
    select(qtbot, panel, 3, 2)
    assert not records and not panel.confirm_button.isEnabled()
    panel.directions["右"].click()
    assert not records and panel.confirm_button.isEnabled()
    panel.confirm_button.click()
    assert records == [MARK]
    panel.configure("1-7", "克洛丝", "0")
    panel.plan.click()
    panel.other.setCurrentIndex(panel.other.findData("上"))
    assert panel.grid.locked and panel.grid.facing == "右" and records == [MARK]
    panel.directions["上"].click()
    assert records == [MARK, {}]
    panel.confirm_button.click()
    assert records[-1] == {**MARK, "direction": "上"}
    select(qtbot, panel, 5, 2)
    assert records[-1] == {} and not panel.confirm_button.isEnabled()


@pytest.mark.parametrize("new", [("1-4", "克洛丝", "0"), ("1-7", "能天使", "0"), ("1-7", "克洛丝", "1")])
def test_reconfiguration_clears_confirmed_only(panel, new):
    records = []
    panel.confirmed.connect(records.append)
    panel.candidate(MARK)
    assert not records and "待确认" in panel.status.text()
    panel.confirm_button.click()
    panel.configure(*new)
    panel.clear_mark()
    assert records == [MARK, {}]
    assert not panel.grid.selected and not panel.grid.facing and not panel.grid.ranges
    assert not panel.other.currentData()


@pytest.mark.parametrize(
    "update",
    [
        {"operator": "能天使"},
        {"stage": "1-4"},
        {"row": -1},
        {"col": 12},
        {"row": True},
        {"row": 4, "col": 4},
        {"row": 4, "col": 3},
    ],
)
def test_ineligible_or_mismatched_candidate(panel, update):
    panel.candidate({**MARK, **update})
    assert not panel.grid.selected
    assert not panel.confirm_button.isEnabled()


def test_partial_candidate_never_inherits_direction(panel):
    seen = []
    panel.confirmed.connect(seen.append)
    panel.candidate(MARK)
    panel.confirm_button.click()
    panel.candidate({**MARK, "direction": ""})
    assert seen == [MARK, {}]
    assert not panel.confirm_button.isEnabled()
    panel.directions["左"].click()
    panel.confirm_button.click()
    assert seen[-1] == {**MARK, "direction": "左"}
    panel.clear_button.click()
    assert seen[-1] == {}


def test_both_stages_and_invalid_tile(qtbot, panel):
    panel.configure("1-4", "芬", "1")
    select(qtbot, panel, 2, 4)
    assert not panel.grid.selected
    select(qtbot, panel, 4, 4)
    assert panel.grid.selected == (4, 4)
    panel.configure("", "芬", "")
    select(qtbot, panel, 4, 4)
    assert not panel.grid.selected
    assert not panel.grid.data["steps"]


def test_keyboard_marking(qtbot, panel):
    panel.configure("1-4", "芬", "0")
    panel.grid.hover = None
    qtbot.keyClick(panel.grid, Qt.Key.Key_Left)
    qtbot.keyClick(panel.grid, Qt.Key.Key_Return)
    assert panel.grid.selected == (4, 5)


def test_ranges_and_direction_contrast_render(qtbot, panel, monkeypatch):
    calls = []
    main = threading.current_thread()

    def lookup(*args):
        calls.append((args, threading.current_thread()))
        return RANGES

    monkeypatch.setattr(sandbox, "compare", lookup)
    panel.candidate(MARK)
    panel.plan.setChecked(False)
    qtbot.waitUntil(lambda: panel.grid.ranges is not None)
    assert calls[0][0] == ("1-7", 3, 2, "右", "克洛丝", "0")
    assert calls[0][1] != main
    assert panel.grid.comparison == "左"

    def color(row, col):
        pix = panel.grid.grab()
        point = panel.grid.cell_rect(row, col).center() * pix.devicePixelRatio()
        return pix.toImage().pixelColor(point.toPoint()).name()

    assert color(4, 3) == "#2a856e"
    panel.directions["左"].click()
    assert color(4, 3) == "#345d66"
    assert len(calls) == 1


def test_discard_late_range(qtbot, panel, monkeypatch):
    started, release, done = threading.Event(), threading.Event(), threading.Event()

    def delayed(*args):
        started.set()
        release.wait(1)
        done.set()
        return RANGES

    monkeypatch.setattr(sandbox, "compare", delayed)
    panel.candidate(MARK)
    try:
        qtbot.waitUntil(started.is_set)
        panel.configure("1-4", "克洛丝", "0")
        select(qtbot, panel, 2, 4)
    finally:
        release.set()
    qtbot.waitUntil(done.is_set)
    qtbot.wait(25)
    assert panel.grid.ranges is None and panel.grid.selected == (2, 4)


def test_failed_sandbox_shows_no_guess(qtbot, panel, monkeypatch):
    def unavailable(*_):
        raise RuntimeError

    monkeypatch.setattr(sandbox, "compare", unavailable)
    panel.candidate(MARK)
    qtbot.waitUntil(lambda: panel.grid.unavailable)
    assert panel.grid.ranges is None
    assert panel.confirm_button.isEnabled()
