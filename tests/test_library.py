"""Local, disposable SQLite data. No game, capture or cloud service."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from PySide6.QtCore import Qt, QTimer

from battle_coach.desktop import player_library as library


@pytest.fixture
def book(qtbot, tmp_path, monkeypatch):
    db = library.Library(tmp_path / "私人 资料")
    qtbot.addWidget(db)
    monkeypatch.setattr(library, "_confirm", lambda *args: True)
    yield db
    db.shutdown()


def test_review_candidates_and_reopen(book, qtbot):
    changes = []
    book.changed.connect(lambda: changes.append(True))
    book.offer(
        ["能天使", "芬", "未知干员"],
        {
            "name": "能天使",
            "elite": "2",
            "level": "69",
            "skill": "3",
            "rank": "7",
            "mastery": "2",
            "module": "MAR-X",
            "module_level": "3",
        },
    )
    assert not book.roster() and not changes
    book._save_profile()
    assert book._pending == "芬"
    assert book.fields["level"].currentData() == ""
    book._save_profile()
    assert not book._offers and len(changes) == 2
    assert book.roster()[0]["module"] == "MAR-X"
    assert all(isinstance(v, str) for r in book.roster() for v in r.values())
    expected = book.roster()
    book.shutdown()
    fresh = library.Library(book._file.parent)
    qtbot.addWidget(fresh)
    assert fresh.roster() == expected
    fresh.name.setCurrentText("芬")
    fresh._remove_profile()
    assert fresh.roster() == expected[:1]


def test_existing_profile_conflict_and_missing_values(book, monkeypatch):
    book.offer(["克洛丝"], {"elite": "1", "level": "30"})
    book._save_profile()
    book.offer(["克洛丝"], {"name": "克洛丝", "level": "40"})
    assert book.before["level"].text() == "30"
    assert book.fields["level"].currentData() == "40"
    assert book.fields["elite"].currentData() == "1"
    monkeypatch.setattr(library, "_confirm", lambda *args: False)
    book._save_profile()
    assert book.roster()[0]["level"] == "30"
    monkeypatch.setattr(library, "_confirm", lambda *args: True)
    book._save_profile()
    assert book.roster()[0]["level"] == "40"
    assert book.origin["level"].text().startswith("识别 ")


def test_ambiguous_identity_and_fields(book, monkeypatch):
    book.offer(["芬", "安赛尔"], {"elite": "1"})
    assert book.fields["elite"].currentData() == ""
    book.offer(["阿米娅"], {"name": "阿米娅", "level": "20"})
    monkeypatch.setattr(library, "_confirm", lambda *args: False)
    book._save_profile()
    assert book.roster() == []
    monkeypatch.setattr(library, "_confirm", lambda *args: True)
    book._save_profile()
    assert book.roster()[0]["name"] == "阿米娅（术师）"


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "芬", "elite": "2"},
        {"name": "克洛丝", "elite": "1", "skill": "2"},
        {"name": "讯使", "elite": "0", "rank": "5"},
        {"name": "讯使", "elite": "0", "level": "46"},
        {"name": "阿米娅（术师）", "elite": "1", "skill": "3"},
        {"name": "芬", "mastery": "2", "skill": "1"},
        {"name": "能天使", "mastery": "2", "rank": "5", "skill": "2"},
        {"name": "能天使", "module": "MAR-X", "elite": "2", "level": "59"},
        {"name": "芬", "module": "MAR-Y"},
        {"name": "能天使", "module": "未装备", "module_level": "1"},
        {"name": "未收录"},
    ],
)
def test_invalid_profiles(fields):
    with pytest.raises(ValueError):
        library._validate({**dict.fromkeys(library._LABELS, ""), **fields})


def test_all_operators_unknowns_and_explicit_states(book):
    book.offer(
        library.OPERATORS, {"name": "讯使", "module": "未装备", "mastery": "未解锁"}
    )
    for _ in library.OPERATORS:
        book._save_profile()
    assert len(book.roster()) == 12
    row = book.roster()[0]
    assert (row["module"], row["mastery"], row["level"]) == ("未装备", "未解锁", "")


def test_no_automatic_note_sharing_or_draft_persistence(book, qtbot):
    for kind in ("复盘", "习惯", "反馈", "纠错", "笔记"):
        book.draft(kind, "只保存在本机")
        book.related.setCurrentText("能天使")
        assert not book.hint.isChecked()
        assert book.hint.isEnabled() == (kind == "笔记")
        book._save_note()
    assert book.notes.count() == 5
    assert not book.note_hint("能天使")
    book.draft("笔记", "检查技能节奏")
    book.related.setCurrentText("能天使")
    book.hint.setChecked(True)
    assert not book.note_hint("能天使")
    book._save_note()
    assert book.note_hint("能天使") == "检查技能节奏"
    assert not book.note_hint("芬") and not book.note_hint("")
    item = book.notes.item(0)
    ident = item.data(Qt.UserRole)
    book._edit_note(ident)
    book.editor.setPlainText("修改后的提示")
    book._save_note()
    assert book.note_hint("能天使") == "修改后的提示"
    book._edit_note(ident)
    book._remove_note()
    assert not book.note_hint("能天使")
    assert book.notes.count() == 5
    fresh = library.Library(book._file.parent)
    qtbot.addWidget(fresh)
    assert fresh.notes.count() == 5
    assert fresh.note_hint("能天使") == ""


def test_cancel_then_reopen_same_dialog(book):
    book.offer(["芬"], {})
    book.draft("复盘", "临时复盘")
    QTimer.singleShot(0, book.reject)
    book.exec()
    assert not book._offers and not book.editor.toPlainText()
    assert book.notes.count() == 0 and not book.roster()
    book.draft("复盘", "第二次打开")
    QTimer.singleShot(0, book.reject)
    book.exec()
    assert not book.editor.toPlainText()


def test_clear_all_confirmed_and_persistent(book, qtbot, monkeypatch):
    book.offer(["芬"], {})
    book._save_profile()
    book.draft("复盘", "作战记录")
    book._save_note()
    monkeypatch.setattr(library, "_confirm", lambda *args: False)
    book._wipe()
    assert book.roster() and book.notes.count()
    monkeypatch.setattr(library, "_confirm", lambda *args: True)
    book._wipe()
    assert not book.roster() and not book.notes.count()
    book.shutdown()
    fresh = library.Library(book._file.parent)
    qtbot.addWidget(fresh)
    assert not fresh.roster() and not fresh.notes.count()


def test_conflicting_edits_cannot_overwrite_or_resurrect(book, qtbot):
    other = library.Library(book._file.parent)
    qtbot.addWidget(other)
    book.offer(["芬"], {"level": "3"})
    other.offer(["芬"], {"level": "4"})
    book._save_profile()
    other._save_profile()
    assert other.roster()[0]["level"] == "3"
    other.offer(["芬"], {"level": "5"})
    book.fields["level"].setCurrentText("10")
    book._save_profile()
    other._save_profile()
    assert book.roster()[0]["level"] == "10"
    other.offer(["芬"], {"level": "6"})
    book._remove_profile()
    other._save_profile()
    assert not book.roster() and "变更" in other.status.text()


def test_parallel_readers_and_locked_save(book):
    book.offer(["芬"], {})
    book._save_profile()
    with ThreadPoolExecutor(max_workers=4) as executor:
        assert all(
            f.result()[0]["name"] == "芬"
            for f in [executor.submit(book.roster) for _ in range(8)]
        )
    lock = sqlite3.connect(book._file)
    try:
        lock.execute("BEGIN IMMEDIATE")
        book.fields["level"].setCurrentText("30")
        book._save_profile()
        assert "未保存" in book.status.text()
        assert book.roster()[0]["level"] == ""
    finally:
        lock.close()
    book._save_profile()
    assert book.roster()[0]["level"] == "30"


def test_changing_skill_module_or_promotion_does_not_reuse_past_numbers(book):
    book.offer(
        ["能天使"],
        {
            "elite": "2",
            "level": "70",
            "skill": "3",
            "mastery": "2",
            "module": "MAR-X",
            "module_level": "3",
        },
    )
    book._save_profile()
    book.offer(["能天使"], {"skill": "1", "module": "MAR-Y"})
    assert not book.fields["mastery"].currentData()
    assert not book.fields["module_level"].currentData()
    assert book.fields["level"].currentData() == "70"
    assert book.roster()[0]["mastery"] == "2"
    book.fields["elite"].setCurrentText("1")
    assert not book.fields["level"].currentData()
    book.offer(
        ["能天使"],
        {"skill": "1", "mastery": "3", "module": "MAR-Y", "module_level": "1"},
    )
    assert book.fields["mastery"].currentData() == "3"
    assert book.fields["module_level"].currentData() == "1"


def test_saving_other_tab_preserves_pending_text_and_candidate(book):
    book.draft("笔记", "还没有确认的文字")
    book.offer(["芬", "克洛丝"], {})
    book._save_profile()
    assert book.editor.toPlainText() == "还没有确认的文字"
    assert not book.notes.count()
    book._save_note()
    assert book._pending == "克洛丝"
    assert len(book.roster()) == 1
