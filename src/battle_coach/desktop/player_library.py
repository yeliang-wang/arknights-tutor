"""Private, user-confirmed operator profiles and study notes."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from battle_coach.teaching.lessons import _OPS, OPERATORS

# https://prts.wiki/w/干员等级
_LEVELS = {3: (40, 55), 4: (45, 60, 70), 5: (50, 70, 80), 6: (50, 80, 90)}
_LABELS = {
    "elite": "精英阶段",
    "level": "干员等级",
    "skill": "携带技能",
    "rank": "技能等级",
    "mastery": "当前技能专精",
    "module": "模组分支",
    "module_level": "模组等级",
}
_LINKS = {"skill": "mastery", "module": "module_level", "elite": "level"}
_LOCKED = "未解锁"
_NONE = "未装备"
_VALUES = {
    "elite": list("012"),
    "level": [str(i) for i in range(1, 91)],
    "skill": [*list("123"), _LOCKED, _NONE],
    "rank": list("1234567"),
    "mastery": [*list("0123"), _LOCKED],
    "module": ["MAR-X", "MAR-Y", _LOCKED, _NONE],
    "module_level": [*list("123"), _LOCKED],
}


def _validate(record):
    op = _OPS.get(record["name"])
    if not op:
        raise ValueError("请从首版支持的干员中选择姓名。")
    for key, choices in _VALUES.items():
        if record[key] not in ["", *choices]:
            raise ValueError(f"请核对{_LABELS[key]}。")
    elite, level, skill, rank, mastery, module, tier = (record[k] for k in _LABELS)
    caps = _LEVELS[op["stars"]]
    if elite and int(elite) >= len(caps):
        raise ValueError("这名干员最多可晋升到精英一。")
    cap = caps[int(elite)] if elite else max(caps)
    if level and int(level) > cap:
        raise ValueError(f"当前阶段等级上限为 {cap} 级。")
    if skill.isdigit() and (
        int(skill) > len(op["skills"]) or (elite and int(skill) > int(elite) + 1)
    ):
        raise ValueError("该技能不存在或当前阶段尚未解锁。")
    if rank and elite == "0" and int(rank) > 4:
        raise ValueError("精英零的技能等级不能超过 4。")
    if mastery in ("1", "2", "3") and (
        op["stars"] == 3
        or elite in ("0", "1")
        or (rank and rank != "7")
        or not skill.isdigit()
    ):
        raise ValueError("专精需要四星及以上、精英二、技能 7 级，并指定携带技能。")
    if module in ("MAR-X", "MAR-Y") and (
        record["name"] != "能天使" or elite in ("0", "1") or (level and int(level) < 60)
    ):
        raise ValueError("首版仅收录能天使的两条模组路线，需精英二 60 级。")
    if (tier.isdigit() and module not in ("MAR-X", "MAR-Y")) or (
        tier == _LOCKED and module in ("MAR-X", "MAR-Y")
    ):
        raise ValueError("模组分支与等级不匹配，请核对。")


def _button(text, slot, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    if primary:
        button.setObjectName("primary")
    button.clicked.connect(slot)
    return button


def _confirm(parent, title, message):
    return (
        QMessageBox.question(
            parent, title, message, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        == QMessageBox.Yes
    )


def _stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


class Library(QDialog):
    changed = Signal()

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("我的干员与学习记录")
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.resize(865, 570)
        self._closed = False
        self._offers = {}
        self._pending = ""
        folder.mkdir(parents=True, exist_ok=True)
        self._file = folder / "library.sqlite3"
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS profiles(
                name TEXT PRIMARY KEY, body TEXT NOT NULL, sources TEXT NOT NULL,
                rev TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, operator TEXT NOT NULL,
                body TEXT NOT NULL, hint INTEGER NOT NULL, stamp TEXT NOT NULL, rev TEXT NOT NULL);
            """)
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self._profiles_ui()
        self._notes_ui()
        bottom = QHBoxLayout()
        bottom.addWidget(_button("清空全部资料", self._wipe))
        self.status = QLabel("仅保存在本机，关闭窗口会丢弃未保存的内容。")
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(_button("关闭", self.reject))
        outer.addLayout(bottom)
        self._refresh()

    @contextmanager
    def _db(self):
        if self._closed:
            raise RuntimeError("资料库已关闭")
        db = sqlite3.connect(self._file, timeout=1)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            with db:
                yield db
        finally:
            db.close()

    def roster(self) -> list[dict]:
        with self._db() as db:
            return [
                json.loads(row[0])
                for row in db.execute("SELECT body FROM profiles ORDER BY rowid")
            ]

    def note_hint(self, operator: str) -> str:
        if operator not in OPERATORS:
            return ""
        with self._db() as db:
            row = db.execute(
                """SELECT body FROM notes WHERE operator=? AND hint=1 AND kind='笔记'
                              ORDER BY stamp DESC,id DESC LIMIT 1""",
                (operator,),
            ).fetchone()
            return row[0] if row else ""

    def _page(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        row = QHBoxLayout(page)
        side = QVBoxLayout()
        row.addLayout(side)
        card = QFrame()
        card.setObjectName("card")
        row.addWidget(card, 1)
        form = QVBoxLayout(card)
        form.setContentsMargins(18, 16, 18, 16)
        return side, form

    def _profiles_ui(self):
        side, form = self._page("我的干员")
        self.count = QLabel()
        side.addWidget(self.count)
        self.profiles = QListWidget()
        self.profiles.setFixedWidth(194)
        side.addWidget(self.profiles)
        self.profiles.itemClicked.connect(lambda item: self._pick(item.text(), False))
        side.addWidget(_button("手动建档", self._new_profile))
        self.candidates = QComboBox()
        self.candidates.activated.connect(self._candidate)
        form.addWidget(self.candidates)
        self.name = QComboBox()
        self.name.addItem("选择干员", "")
        for name in OPERATORS:
            self.name.addItem(name, name)
        self.name.currentIndexChanged.connect(lambda _: self._load(False))
        identity = QHBoxLayout()
        identity.addWidget(QLabel("干员姓名"))
        identity.addWidget(self.name, 1)
        form.addLayout(identity)
        grid = QGridLayout()
        form.addLayout(grid, 1)
        for col, title in enumerate(("项目", "已确认", "待保存", "来源与时间")):
            grid.addWidget(QLabel(title), 0, col)
        self.fields, self.before, self.origin = {}, {}, {}
        for i, (key, title) in enumerate(_LABELS.items(), 1):
            box = QComboBox()
            box.addItem("未看到", "")
            for value in _VALUES[key]:
                box.addItem(value, value)
            self.fields[key] = box
            self.before[key] = QLabel()
            self.origin[key] = QLabel()
            for col, w in enumerate(
                (QLabel(title), self.before[key], box, self.origin[key])
            ):
                grid.addWidget(w, i, col)
            box.currentIndexChanged.connect(self._compare)
        for key, dependent in _LINKS.items():
            self.fields[key].currentIndexChanged.connect(
                lambda _, field=dependent: self._reset_link(field)
            )
        grid.setHorizontalSpacing(16)
        grid.setColumnMinimumWidth(0, 96)
        grid.setColumnMinimumWidth(1, 74)
        grid.setColumnStretch(2, 1)
        buttons = QHBoxLayout()
        self.delete_profile = _button("删除档案", self._remove_profile)
        buttons.addWidget(self.delete_profile)
        buttons.addStretch()
        buttons.addWidget(_button("还原原值", lambda: self._load(False)))
        buttons.addWidget(_button("确认保存档案", self._save_profile, True))
        form.addLayout(buttons)

    def _notes_ui(self):
        side, form = self._page("学习记录")
        side.addWidget(QLabel("私人记录"))
        self.notes = QListWidget()
        self.notes.setFixedWidth(240)
        self.notes.itemClicked.connect(
            lambda item: self._edit_note(item.data(Qt.UserRole))
        )
        side.addWidget(self.notes)
        side.addWidget(_button("新增记录", lambda: self.draft("笔记", "")))
        self.kind, self.related = QComboBox(), QComboBox()
        self.kind.addItems(["笔记", "复盘", "习惯", "纠错", "反馈"])
        self.related.addItem("不关联干员", "")
        for name in OPERATORS:
            self.related.addItem(name, name)
        for title, selector in (("记录类别", self.kind), ("关联干员", self.related)):
            row = QHBoxLayout()
            row.addWidget(QLabel(title))
            row.addWidget(selector, 1)
            form.addLayout(row)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText(
            "写下学习要点、复盘摘要、操作习惯或反馈。仅在本机保存。"
        )
        form.addWidget(self.editor)
        self.hint = QCheckBox("在该干员的本机教学中提示这条笔记")
        form.addWidget(self.hint)
        self.kind.currentIndexChanged.connect(self._hint_state)
        self.related.currentIndexChanged.connect(self._hint_state)
        row = QHBoxLayout()
        self.delete_note = _button("删除记录", self._remove_note)
        row.addWidget(self.delete_note)
        row.addStretch()
        row.addWidget(_button("确认保存记录", self._save_note, True))
        form.addLayout(row)

    def _hint_state(self):
        self.hint.setEnabled(
            self.kind.currentText() == "笔记" and bool(self.related.currentData())
        )
        self.hint.setChecked(False)

    def _refresh(self, *, profiles=True, notes=True):
        with self._db() as db:
            if profiles:
                self.profiles.clear()
                self.profiles.addItems(
                    [
                        r[0]
                        for r in db.execute("SELECT name FROM profiles ORDER BY rowid")
                    ]
                )
                self.count.setText(
                    f"已确认  {self.profiles.count()} / {len(OPERATORS)}"
                )
            if notes:
                self.notes.clear()
                for row in db.execute(
                    "SELECT * FROM notes ORDER BY stamp DESC,id DESC"
                ):
                    self.notes.addItem(
                        f"{row['kind']}  {row['operator']}  {row['stamp'][:10]}\n{row['body'].splitlines()[0][:18]}"
                    )
                    self.notes.item(self.notes.count() - 1).setData(
                        Qt.UserRole, row["id"]
                    )
        if profiles:
            self._candidates()
            self._new_profile()
        if notes:
            self._edit_note(None)

    def _candidates(self):
        self.candidates.clear()
        self.candidates.addItem(f"识别候选 · {len(self._offers)} 人，请逐一确认", "")
        for name in self._offers:
            self.candidates.addItem(
                f"识别候选  ·  {name}  （待确认 {len(self._offers)} 人）", name
            )
        self.candidates.setVisible(bool(self._offers))

    def offer(self, names: list[str], fields: dict):
        self.tabs.setCurrentIndex(0)
        self._offers = {}
        owner = fields.get("name", names[0] if len(names) == 1 else "")
        for name in [owner, *names]:
            if name in OPERATORS or name == "阿米娅":
                self._offers[name] = dict(fields) if name == owner else {}
        self._candidates()
        self._candidate(1 if self._offers else 0)

    def _candidate(self, index):
        self.candidates.setCurrentIndex(index)
        raw = self.candidates.currentData()
        if not raw:
            self._new_profile()
            self.status.setText("未找到可建档的候选，请手动选择。")
            return
        self._pick("阿米娅（术师）" if raw == "阿米娅" else raw, True)
        self.status.setText(
            "职业未识别。仅在确认是术师阿米娅时保存。"
            if raw == "阿米娅"
            else "请核对待保存列。阶段、技能或分支改变后，相关数值需要重新确认。"
        )

    def _new_profile(self):
        self._pick("", False)

    def _pick(self, name, offered):
        self.name.blockSignals(True)
        self.name.setCurrentIndex(self.name.findData(name))
        self.name.blockSignals(False)
        self._load(offered)

    def _load(self, offered):
        name = self.name.currentData()
        if not offered:
            self.candidates.setCurrentIndex(0)
        self._pending = self.candidates.currentData() or ""
        candidate = self._offers.get(self._pending, {})
        with self._db() as db:
            row = db.execute("SELECT * FROM profiles WHERE name=?", (name,)).fetchone()
        self._base = json.loads(row["body"]) if row else {}
        self._sources = json.loads(row["sources"]) if row else {}
        self._rev = row["rev"] if row else None
        self.name.setToolTip(self._sources.get("name", "新档案"))
        self.delete_profile.setEnabled(bool(row))
        self._recognized = {}
        for key, box in self.fields.items():
            old = self._base.get(key, "")
            value = str(candidate.get(key, ""))
            if value in _VALUES[key]:
                self._recognized[key] = value
            self.before[key].setText(old or "未看到")
            box.blockSignals(True)
            box.setCurrentIndex(box.findData(self._recognized.get(key, old)))
            box.blockSignals(False)
        for key, dependent in _LINKS.items():
            if (
                key in self._recognized
                and self._base.get(key)
                and self._recognized[key] != self._base[key]
                and dependent not in self._recognized
            ):
                self.fields[dependent].setCurrentIndex(0)
        self._compare()

    def _reset_link(self, field):
        self._recognized.pop(field, None)
        if self.fields[field].currentData():
            self.fields[field].setCurrentIndex(0)
            self.status.setText(
                f"请重新核对{_LABELS[field]}，无法确定时可保留「未看到」。"
            )

    def _compare(self):
        for key, box in self.fields.items():
            value = box.currentData()
            old = self._base.get(key, "")
            changed = value != old
            self.before[key].setStyleSheet(
                "color:#9B4B18;font-weight:600;" if changed and self._rev else ""
            )
            source = self._sources.get(key, "—")
            if changed:
                source = (
                    "识别候选" if self._recognized.get(key) == value else "手动编辑"
                )
            if changed and not value:
                source = "待清除"
            self.origin[key].setText(source)
            self.before[key].setToolTip(self._sources.get(key, ""))

    def _save_profile(self):
        name = self.name.currentData()
        record = {"name": name, **{k: b.currentData() for k, b in self.fields.items()}}
        try:
            _validate(record)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        if self._pending == "阿米娅" and not _confirm(
            self, "核对职业", "确认画面中的阿米娅是术师形态？"
        ):
            return
        changes = [key for key in _LABELS if self._base.get(key, "") != record[key]]
        if self._rev and changes:
            rows = "\n".join(
                f"{_LABELS[k]}　{self._base[k] or '未看到'}　→　{record[k] or '未看到'}"
                for k in changes
            )
            if not _confirm(self, "确认档案变更", f"更新{name}的以下项目？\n\n{rows}"):
                return
        sources = dict(self._sources)
        if not self._rev:
            sources["name"] = ("识别 " if self._pending else "手动 ") + _stamp()
        for key in changes:
            sources[key] = (
                "识别 " if self._recognized.get(key) == record[key] else "手动 "
            ) + _stamp()
        values = (
            json.dumps(record, ensure_ascii=False),
            json.dumps(sources, ensure_ascii=False),
            uuid4().hex,
            name,
        )
        pending = self._pending
        if self._rev:
            ok = self._write(
                "UPDATE profiles SET body=?,sources=?,rev=? WHERE name=? AND rev=?",
                (*values, self._rev),
            )
        else:
            ok = self._write(
                "INSERT INTO profiles(body,sources,rev,name) VALUES(?,?,?,?)", values
            )
        if ok:
            self._offers.pop(pending, None)
            self._candidates()
            self._pick(name, False)
            if self._offers:
                self._candidate(1)

    def _remove_profile(self):
        name = self.name.currentData()
        if self._rev and _confirm(
            self, "删除档案", f"删除{name}的干员档案？单独保存的学习记录会保留。"
        ):
            self._write(
                "DELETE FROM profiles WHERE name=? AND rev=?", (name, self._rev)
            )

    def draft(self, kind: str, text: str):
        self.tabs.setCurrentIndex(1)
        self._edit_note(None)
        self.kind.setCurrentText(kind)
        self.editor.setPlainText(text)
        self.status.setText("草稿尚未保存，请核对后确认。")

    def _edit_note(self, note_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM notes WHERE id=?", (note_id,)).fetchone()
        self._note_rev = row["rev"] if row else None
        self._note_id = row["id"] if row else None
        self.kind.setCurrentText(row["kind"] if row else "笔记")
        self.related.setCurrentIndex(
            self.related.findData(row["operator"] if row else "")
        )
        self.editor.setPlainText(row["body"] if row else "")
        self.delete_note.setEnabled(bool(row))
        self._hint_state()
        self.hint.setChecked(bool(row and row["hint"]))

    def _save_note(self):
        text = self.editor.toPlainText().strip()
        if not text or len(text) > 2000 or "\0" in text:
            self.status.setText("请填写 1 至 2000 字的记录。")
            return
        data = (
            self.kind.currentText(),
            self.related.currentData(),
            text,
            int(self.hint.isEnabled() and self.hint.isChecked()),
            _stamp(),
            uuid4().hex,
        )
        if self._note_rev:
            self._write(
                "UPDATE notes SET kind=?,operator=?,body=?,hint=?,stamp=?,rev=? WHERE id=? AND rev=?",
                (*data, self._note_id, self._note_rev),
            )
        else:
            self._write(
                "INSERT INTO notes(kind,operator,body,hint,stamp,rev) VALUES(?,?,?,?,?,?)",
                data,
            )

    def _remove_note(self):
        if self._note_rev and _confirm(self, "删除记录", "删除当前这条私人记录？"):
            self._write(
                "DELETE FROM notes WHERE id=? AND rev=?",
                (self._note_id, self._note_rev),
            )

    def _wipe(self):
        if _confirm(
            self, "清空全部资料", "永久删除本机全部干员档案与学习记录？此操作不能撤销。"
        ) and self._write("", ()):
            self._offers.clear()
            self._candidates()

    def _write(self, sql, args):
        try:
            with self._db() as db:
                if not sql:
                    db.execute("DELETE FROM profiles")
                    db.execute("DELETE FROM notes")
                elif db.execute(sql, args).rowcount != 1:
                    raise sqlite3.IntegrityError
        except sqlite3.IntegrityError:
            self.status.setText("记录已在其他窗口变更，请重新选择并核对后保存。")
            return False
        except sqlite3.Error:
            self.status.setText("资料库忙或无法写入，本次未保存。请稍后重试。")
            return False
        self._refresh(
            profiles="profiles" in sql or not sql, notes="notes" in sql or not sql
        )
        self.status.setText("本机资料已更新。")
        self.changed.emit()
        return True

    def done(self, result):
        self._offers.clear()
        if not self._closed:
            self._refresh()
            self.status.setText("仅保存在本机，关闭窗口会丢弃未保存的内容。")
        super().done(result)

    def shutdown(self):
        if not self._closed:
            self.reject()
            self._closed = True
