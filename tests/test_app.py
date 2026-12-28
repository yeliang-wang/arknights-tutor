from threading import Event

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from battle_coach.desktop import main_window as app


@pytest.fixture
def ui(qtbot, tmp_path):
    w = app.MainWindow(tmp_path)
    qtbot.addWidget(w)
    w.show()
    yield w
    w.close()


def click(w, text):
    next(x for x in w.findChildren(QPushButton) if x.text() == text).click()


def answered(qtbot, w):
    qtbot.waitUntil(lambda: bool(w.result), timeout=6000)
    return w.output.toPlainText()


@pytest.mark.parametrize(
    "stage,row,col,facing,other", [("1-7", 3, 2, "右", "左"), ("1-4", 2, 4, "下", "上")]
)
def test_change_heading(ui, qtbot, stage, row, col, facing, other):
    ui.stage.setCurrentIndex(1 if stage == "1-4" else 2)
    board = ui.board
    point = board.grid.cell_rect(row, col).center()
    qtbot.mouseClick(board.grid, Qt.LeftButton, pos=point.toPoint())
    replies = []
    for d in [facing, other]:
        board.directions[d].click()
        qtbot.waitUntil(lambda: board.grid.ranges is not None)
        board.confirm_button.click()
        click(ui, "为什么没打到？")
        reply = answered(qtbot, ui)
        assert "朝" + d in reply and "覆盖" in reply and ui.s.mark["direction"] == d
        replies.append(reply)
    assert replies[0] != replies[1]
    ui.enter("战斗")
    assert not ui.s.mark and not ui.result


def test_clarify(ui, qtbot):
    ui.line.setText("克洛丝的二技能怎么开？")
    ui.line.returnPressed.emit()
    assert "没有二技能" in answered(qtbot, ui)
    click(ui, "带哪个技能？")
    assert "二连射" in answered(qtbot, ui)
    click(ui, "展开讲讲")
    assert "未专精" in answered(qtbot, ui)
    ui.op.setCurrentText("能天使")
    click(ui, "模组怎么选？")
    assert "MAR-X" in answered(qtbot, ui)
    ui.budget.setText("龙门币 3000")
    ui.ask("芬精英化材料")
    assert "龙门币" in answered(qtbot, ui)


def test_stale(ui, qtbot, monkeypatch):
    release = Event()

    def delayed(*a):
        release.wait(1)
        return {"status": "ok", "facts": [], "text": "old", "sources": []}

    monkeypatch.setattr(app.sandbox, "transact", delayed)
    ui.ask("带哪个技能？")
    ui.interrupt()
    release.set()
    qtbot.wait(120)
    assert not ui.result and "old" not in ui.output.toPlainText()


def test_replay_and_stop(ui, qtbot, monkeypatch):
    from battle_coach.desktop import player_library as library

    monkeypatch.setattr(library, "_confirm", lambda *a: True)
    ui.lib.offer(["芬"], {"elite": "0", "level": "40"})
    ui.lib._save_profile()
    assert len(ui.roster()) == 1
    ui.source_changed("回放")
    assert ui.roster() == [] and not ui.code
    ui.observe(
        {
            "scene": "战前",
            "stage": "1-7",
            "names": [],
            "fields": {},
            "board": {},
            "evidence": [],
        }
    )
    assert not ui.code and "1-7" in ui.notice.text()
    ui.stage.setCurrentIndex(2)
    ui.enter("暂停")
    click(ui, "带哪个技能？")
    answered(qtbot, ui)
    assert not ui.cloud.isEnabled()
    ui.enter("结算")
    click(ui, "复盘这一局")
    assert "暂停" in answered(qtbot, ui)
    ui.source.stop()
    assert not ui.s.history and not ui.result and len(ui.roster()) == 1


def test_cloud_only_after_preview(ui, qtbot, monkeypatch):
    calls = []

    def send(body, key):
        calls.append(body)
        return "补充答案"

    monkeypatch.setattr(app.gateway, "request", send)
    ui.settings.online = True
    ui.settings.key = "fake"
    ui.ask("带哪个技能？")
    answered(qtbot, ui)
    monkeypatch.setattr(ui, "dialog_text", lambda *a: False)
    ui.cloud_preview()
    assert not calls
    monkeypatch.setattr(ui, "dialog_text", lambda *a: True)
    ui.cloud_preview()
    qtbot.waitUntil(lambda: "补充答案" in ui.output.toPlainText())
    assert "二连射" in ui.output.toPlainText()
    ui.cloud_preview()
    assert len(calls) == 1


@pytest.mark.parametrize("mode", ["单图", "回放"])
def test_stage_confirmation_retains_matching_frame_only(ui, mode):
    ui.source_changed(mode)
    frame = {
        "scene": "战前",
        "stage": "1-7",
        "names": [],
        "fields": {},
        "board": {},
        "evidence": ["1-7"],
    }
    ui.observe(frame)
    ui.stage.setCurrentIndex(1)
    assert not ui.code and not ui.s.history and not ui.s.mark
    ui.stage.setCurrentIndex(2)
    assert ui.code == "1-7" and ui.s.mode == mode
    assert ui.s.scene == "战前" and ui.s.history == ["战前"]
    assert ui.preview_data["evidence"] == ["1-7"]
    ui.withdraw()
    ui.stage.setCurrentIndex(1)
    assert ui.code == "1-4" and not ui.preview_data and not ui.s.history
