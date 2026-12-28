"""The desktop application. Qt owns all rendering and session mutations."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from subprocess import SubprocessError

from PySide6.QtCore import QEvent, QObject, QStandardPaths, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from battle_coach import model_gateway as gateway
from battle_coach.sandbox import client as sandbox
from battle_coach.speech import Speech
from battle_coach.teaching import lessons
from battle_coach.teaching.packs import Packs
from battle_coach.teaching.session import SCENES, Session

from .observation_panel import ObservationPanel
from .player_library import Library
from .preferences import Preferences
from .tactical_map import BoardPanel

THEME = """
QWidget {font-size:14px;color:#1d3542}
QMainWindow, QDialog, QWidget#root {background:#eff3f6;}
QLabel {background:transparent;}
QFrame#card,QTabWidget::pane {background:white;border:1px solid #d7e2e7;border-radius:12px}
QPushButton, QLineEdit, QComboBox, QSpinBox {background:white;border:1px solid #cbd9df;border-radius:7px;padding:6px 10px;min-height:19px}
QPushButton:hover {background:#e8f5f3;border-color:#629991}
QPushButton:pressed,QPushButton:checked {background:#d7efe8;color:#086d61}
QPushButton#primary {background:#08685e;color:white;border:1px solid #08685e;font-weight:600;}
QPushButton#primary:hover {background:#0e8071}
QPushButton:disabled,QPushButton#primary:disabled {background:#eef2f4;color:#738590;border-color:#e2e8eb}
QComboBox QAbstractItemView,QTableWidget,QListWidget,QPlainTextEdit,QTextEdit {background:white;color:#183344;selection-background-color:#d0eee9;selection-color:#143f40}
QTabBar::tab {background:transparent;padding:9px 14px;color:#536977;font-weight:600}
QTabBar::tab:selected {color:#05675c;border-bottom:3px solid #078274}
QLabel#headline {font-size:23px;font-weight:700;}
QLabel#caption {color:#506a78;font-size:13px;}
QLabel#notice {background:#dbefeb;color:#095e54;border-radius:8px;padding:9px;font-size:13px;}
QTextBrowser {font-size:16px;border:none;background:#fff;selection-background-color:#cfe9e9}
QLineEdit:focus {border:1px solid #078274;}
"""


def label(text, name=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(name)
    return w


def btn(text, func, main=False):
    b = QPushButton(text)
    if main:
        b.setObjectName("primary")
    b.clicked.connect(lambda checked=False: func())
    return b


def row(*things):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for item in things:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


class Bus(QObject):
    done = Signal(int, str, object)


class MainWindow(QMainWindow):
    def __init__(self, folder: Path | None = None):
        super().__init__()
        folder = folder or Path(
            QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
        )
        folder.mkdir(exist_ok=True, parents=True)
        self.setWindowTitle("副官   /   Arknights Tutor    0.1.0")
        self.resize(1190, 790)
        self.s = Session()
        self.voice = Speech()
        self.lib = Library(folder, self)
        self.packs = Packs(folder / "packs")
        self.settings = Preferences(folder, self.packs, self)
        self.bus = Bus()
        self.bus.done.connect(self.received)
        self.closed = False
        self.recording = False
        self.preview_data = {}
        self.last = ""
        self.result = {}
        self.layout_ui()
        self.load_pack()
        self.configure()
        self.welcome()
        self.source.sourceChanged.connect(self.source_changed)
        self.source.observed.connect(self.observe)
        self.source.invalidated.connect(self.withdraw)
        self.board.confirmed.connect(self.marked)
        self.lib.changed.connect(self.profile_changed)
        self.stage.currentIndexChanged.connect(self.stage_changed)
        self.op.currentTextChanged.connect(self.profile_changed)
        self.scene.activated.connect(lambda _: self.enter(self.scene.currentText()))
        self.budget.textChanged.connect(lambda _: self.cancel())
        self.mic.pressed.connect(self.record)
        self.mic.released.connect(self.transcribe)
        self.mute.toggled.connect(lambda on: self.voice.stop() if on else None)
        self.line.returnPressed.connect(self.ask)
        self.line.textEdited.connect(lambda _: self.cancel(False))
        self.budget.setMaxLength(500)
        self.line.setMaxLength(1000)

    def layout_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 16, 22, 14)
        outer.setSpacing(12)
        self.badge = label("", "caption")
        self.library_button = btn("我的干员", self.open_library)
        self.mute = QCheckBox("静音")
        self.mute.setChecked(True)
        outer.addLayout(
            row(
                label("副官", "headline"),
                label("  /  战术教室", "caption"),
                None,
                self.badge,
                self.mute,
                self.library_button,
                btn("偏好与资料", self.preferences),
                btn("结束本局", self.finish),
            )
        )
        self.stage = combo(["选择普通关卡", "1-4   先兆", "1-7   暴君"])
        self.stage.setCurrentIndex(2)
        self.op = combo(lessons.OPERATORS)
        self.op.setCurrentText("克洛丝")
        self.scene = combo(SCENES)
        self.budget = QLineEdit()
        self.budget.setPlaceholderText("可用材料，例如 龙门币 5000")
        outer.addLayout(
            row(
                label("普通主线"),
                self.stage,
                label("讲解对象"),
                self.op,
                label("当前阶段"),
                self.scene,
                None,
                self.budget,
            )
        )
        middle = QHBoxLayout()
        middle.setSpacing(16)
        outer.addLayout(middle, 1)
        left = QVBoxLayout()
        self.tabs = QTabWidget()
        self.board = BoardPanel()
        self.source = ObservationPanel()
        self.tabs.addTab(self.board, "战术地图")
        self.tabs.addTab(self.source, "截图与回放")
        left.addWidget(self.tabs, 1)
        self.info = label("", "caption")
        self.info.setWordWrap(False)
        self.offer = btn("核对识别结果", self.offer_fields)
        self.offer.setEnabled(False)
        left.addLayout(row(self.info, None, self.offer))
        self.timeline = label("", "caption")
        self.timeline.setWordWrap(True)
        left.addWidget(self.timeline)
        middle.addLayout(left, 11)
        card = QFrame()
        card.setObjectName("card")
        pane = QVBoxLayout(card)
        pane.setSpacing(10)
        pane.setContentsMargins(16, 14, 16, 16)
        middle.addWidget(card, 10)
        self.title = label("本局教学", "headline")
        self.cloud = btn("云端补充", self.cloud_preview)
        pane.addLayout(row(self.title, None, btn("出处", self.references), self.cloud))
        self.notice = label("", "notice")
        self.notice.setWordWrap(True)
        pane.addWidget(self.notice)
        self.output = QTextBrowser()
        self.output.setOpenLinks(False)
        self.output.setMinimumHeight(130)
        pane.addWidget(self.output, 1)
        self.listen = btn("朗读", self.read_aloud)
        pane.addLayout(
            row(
                self.listen,
                btn("打断", self.interrupt),
                None,
                btn("记下", lambda: self.draft("笔记")),
                btn("讲错了", lambda: self.draft("纠错")),
                btn("存复盘", lambda: self.draft("复盘")),
            )
        )
        for options in (
            ["带哪个技能？", "先培养谁？", "模组怎么选？"],
            ["怎么摆位？", "为什么没打到？", "复盘这一局"],
        ):
            pane.addLayout(row(*(btn(q, lambda q=q: self.ask(q)) for q in options)))
        self.line = QLineEdit()
        self.line.setPlaceholderText("问副官，或按住说话后修改文字")
        self.mic = QPushButton("按住说话")
        pane.addLayout(row(self.line, self.mic, btn("提问", self.ask, True)))
        pane.addLayout(
            row(
                btn("再简单点", lambda: self.repeat("简明")),
                btn("展开讲讲", lambda: self.repeat("深入")),
                None,
                btn("本局记录", self.review_log),
            )
        )
        self.foot = label("", "caption")
        outer.addWidget(self.foot)

    @property
    def code(self):
        return ["", "1-4", "1-7"][self.stage.currentIndex()]

    def load_pack(self):
        raw = self.packs.verified_bytes()
        self.pack = json.loads(raw) if raw else None
        self.version = self.pack["version"] if self.pack else lessons.VERSION
        self.foot.setText(
            f"只读教学    /    国服资料 {self.version}    /    未核实当前客户端版本    /    窗口观察仅限 Windows    "
            + self.packs.notice
        )

    def roster(self):
        return [] if self.s.mode == "回放" else self.lib.roster()

    def configure(self):
        group = self.roster()
        who = self.op.currentText()
        elite = next((p.get("elite", "") for p in group if p["name"] == who), "")
        self.board.configure(self.code, who, elite)
        self.source.set_stage(self.code)
        self.library_button.setEnabled(self.s.mode != "回放")
        self.library_button.setText(f"我的干员   {len(group)}")
        self.badge.setText(
            (
                "回放隔离"
                if self.s.mode == "回放"
                else "联网需预览"
                if self.settings.online
                else "本地模式"
            )
            + "   /   "
            + self.settings.teacher
        )
        self.info.setText(
            f"来源 · {self.s.mode}    {who}"
            + (f"  精英 {elite}" if elite else "  练度未知")
        )
        self.timeline.setText(
            "本局   " + "  →  ".join(self.s.history[-5:])
            if self.s.history
            else "本局尚无画面记录"
        )

    def welcome(self):
        self.cloud.setEnabled(False)
        self.notice.setText("练习预案，未读取游戏。可选择关卡，或导入截图。")
        self.output.setPlainText(
            "先试一次朝向对照\n\n选 1-7 和克洛丝。在地图上点第 3 行第 2 列的高台，选「右」，再对照「左」。\n\n留意第 4 行第 3 列的路口。换一个方向，还能打到那里吗？\n\n确认标记后问「为什么没打到？」。只有你确认过的站位才用于本局分析。"
        )

    def cancel(self, clear=True):
        token = self.s.invalidate()
        self.voice.stop()
        if self.recording:
            self.voice.cancel_recording()
            self.recording = False
            self.mic.setText("按住说话")
        self.cloud.setEnabled(False)
        if clear:
            self.result = {}
            self.output.clear()
        return token

    def withdraw(self):
        self.cancel()
        self.s.mark = {}
        self.s.scene = "未知"
        self.board.clear_mark()
        self.preview_data = {}
        self.offer.setEnabled(False)
        self.notice.setText("上一幅画面的建议已撤下。")
        self.scene.setCurrentIndex(0)

    def source_changed(self, mode):
        self.s.reset(mode)
        self.load_pack()
        self.last = ""
        self.budget.clear()
        self.line.clear()
        if mode != "无":
            self.stage.blockSignals(True)
            self.stage.setCurrentIndex(0)
            self.stage.blockSignals(False)
        self.configure()
        self.notice.setText(
            "回放使用临时上下文，禁止联网或修改个人记录。"
            if mode == "回放"
            else "本地识别，档案需确认后保存。"
        )
        if mode == "无":
            self.welcome()

    def stage_changed(self):
        # Preserve only the frame whose stage the player is confirming.
        frame = self.preview_data
        detected = frame.get("stage")
        if self.code and detected and detected != self.code:
            self.stage.blockSignals(True)
            self.stage.setCurrentIndex(0)
            self.stage.blockSignals(False)
        self.withdraw()
        self.s.reset(self.s.mode)
        self.load_pack()
        self.last = ""
        self.configure()
        if detected and self.code == detected:
            self.observe(frame)
        elif detected and not self.code:
            self.preview_data = frame
            self.notice.setText(f"画面疑似 {detected}，请核对后选择对应普通关卡。")
        else:
            self.notice.setText("已切换关卡，请核对普通难度和当前画面。")

    def profile_changed(self):
        self.cancel()
        self.last = ""
        self.board.clear_mark()
        self.configure()
        self.notice.setText("已更新讲解对象或档案。可以重新提问。")

    def marked(self, data):
        self.cancel()
        self.s.mark = data
        if data:
            mark = f"{data['operator']} · {data['row']} 行 {data['col']} 列朝{data['direction']}"
            self.s.note("手动确认 · " + mark)
            self.notice.setText("已确认 " + mark + "。可询问射程差异。")
        else:
            self.notice.setText("未确认实际朝向，请先核对地图标记。")

    def observe(self, data):
        if self.closed:
            return
        code = data["stage"]
        conflict = any("关卡冲突" in t or "当前难度" in t for t in data["evidence"])
        if (code and self.code and self.code != code) or conflict:
            self.stage.setCurrentIndex(0)
            self.withdraw()
            self.notice.setText(
                "画面疑似 " + code + "，请手动选择对应普通关卡。"
                if code
                else "关卡或难度不符，已隐藏地图。"
            )
            return
        self.preview_data = data
        self.offer.setEnabled(bool(data["names"]) and self.s.mode != "回放")
        self.enter(data["scene"])
        if code and not self.code:
            self.notice.setText(f"画面疑似 {code}。请从左上角确认普通关卡。")
        if data.get("board"):
            self.board.candidate(data["board"])
        if data["scene"] == "结算":
            tags = (
                "行动失败",
                "作战失败",
                "任务失败",
                "MISSIONFAILED",
                "作战胜利",
                "行动结束",
                "MISSIONACCOMPLISHED",
            )
            seen = next(
                (t for t in tags if any(t in line for line in data["evidence"])), ""
            )
            if seen:
                self.s.note("结算文字 · " + seen + "（仅作画面记录）")

    def enter(self, scene):
        self.scene.setCurrentText(scene)
        if scene == self.s.scene:
            return
        self.cancel()
        self.board.clear_mark()
        now = self.source.position_ms / 1000 if self.s.mode == "回放" else None
        hint = self.s.enter(scene, self.code, now)
        self.configure()
        if self.settings.reminders and hint:
            self.notice.setText(hint)
            self.say(hint, True)
        else:
            self.notice.setText("当前阶段 · " + scene + "　等待你的问题。")

    def say(self, text, reminder=False):
        if not self.mute.isChecked() and text and not self.recording:
            self.voice.speak(text, self.settings.volume, reminder=reminder)

    def read_aloud(self):
        if self.mute.isChecked():
            self.notice.setText("已静音。取消右上角的静音后可以朗读。")
        else:
            self.say(self.result.get("text", ""))

    def interrupt(self):
        self.cancel(False)
        self.notice.setText("已打断，旧的回答不会再播放。")

    def run(self, token, kind, fn):
        bus = self.bus

        def job():
            try:
                result = fn()
            except (
                RuntimeError,
                ValueError,
                OSError,
                TypeError,
                KeyError,
                ImportError,
                SubprocessError,
            ):
                result = None
            bus.done.emit(token, kind, result)

        QThreadPool.globalInstance().start(job)

    def repeat(self, depth):
        self.ask(self.last or "带哪个技能？", depth)

    def ask(self, q=None, depth=None):
        question = (q or self.line.text()).strip()
        if not question:
            return
        token = self.cancel()
        self.last = question
        if (
            question == "为什么没打到？"
            and self.s.mark
            and self.board.other.currentData()
        ):
            question += " 改朝" + self.board.other.currentData()
        self.line.clear()
        self.notice.setText("正在本机核对 · " + question[:40])
        ctx = {
            "stage": self.code,
            "operator": self.op.currentText(),
            "budget": self.budget.text(),
            "depth": depth or self.settings.depth,
            "roster": self.roster(),
            "event": self.s.scene,
            "board": self.s.mark.copy(),
            "history": list(self.s.history),
        }
        pack = self.pack
        self.run(token, "answer", lambda: sandbox.transact(question, ctx, pack))

    def received(self, token, kind, value):
        if self.closed or token != self.s.turn:
            return
        if kind == "voice":
            self.line.setText(value or "")
            self.notice.setText(
                "核对转写后点提问。"
                if value
                else "转写失败，请用文字提问或检查语音模型。"
            )
            return
        if kind == "cloud":
            if value:
                self.output.setPlainText(
                    self.output.toPlainText() + "\n\n补充讲解\n" + value
                )
            self.notice.setText(
                "已补充讲解，保留本地原答。"
                if value
                else "云端不可用或回复未通过检查，保留本地回答。"
            )
            return
        if not value:
            self.notice.setText("受限计算不可用，已停止个性化判断。")
            self.output.setPlainText(
                "可以查阅当前干员的静态资料。请检查沙箱与安装环境。"
            )
            self.result = {
                "sources": [
                    "https://prts.wiki/w/" + self.op.currentText().split("（")[0]
                ]
            }
            return
        self.result = value
        self.notice.setText(
            {
                "ok": "本地规则",
                "missing": "需要补充",
                "conflict": "前提冲突",
                "unsupported": "资料范围外",
            }[value["status"]]
            + "   /   "
            + self.last[:36]
        )
        text = self.settings.prefix(value["text"])
        if "复盘" in self.last and self.s.observations:
            text += "\n\n本局记录\n" + "\n".join(self.s.observations[-5:])
        hint = (
            "" if self.s.mode == "回放" else self.lib.note_hint(self.op.currentText())
        )
        self.output.setPlainText(
            text + ("\n\n私人学习提示（仅本机）\n" + hint if hint else "")
        )
        self.say(value["text"])
        self.cloud.setEnabled(
            bool(value["facts"]) and self.s.mode != "回放" and not self.pack
        )

    def record(self):
        self.cancel(False)
        issue = self.voice.input_issue()
        if issue:
            self.notice.setText(issue)
            return
        try:
            self.voice.start_recording()
        except (
            RuntimeError,
            ValueError,
            OSError,
            TypeError,
            KeyError,
            ImportError,
            SubprocessError,
        ):
            self.notice.setText("麦克风不可用。请检查录音权限，或使用文字输入。")
            return
        self.recording = True
        self.notice.setText("正在本机录音，松开后可以修改文字。")
        self.mic.setText("松开转写")

    def transcribe(self):
        if not self.recording:
            return
        self.recording = False
        self.mic.setText("按住说话")
        self.notice.setText("正在本机转写…")
        self.run(self.s.turn, "voice", self.voice.finish_recording)

    def changeEvent(self, event):
        if (
            event.type() == QEvent.ActivationChange
            and not self.isActiveWindow()
            and getattr(self, "recording", False)
        ):
            self.interrupt()
        super().changeEvent(event)

    def dialog_text(self, title, body, approve=False):
        d = QDialog(self)
        d.setWindowTitle(title)
        d.resize(610, 415)
        box = QVBoxLayout(d)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(body)
        box.addWidget(text)
        actions = QDialogButtonBox()
        if approve:
            actions.addButton("仅发送这一次", QDialogButtonBox.AcceptRole)
            actions.accepted.connect(d.accept)
        actions.addButton("取消" if approve else "关闭", QDialogButtonBox.RejectRole)
        actions.rejected.connect(d.reject)
        box.addWidget(actions)
        return d.exec() == QDialog.Accepted

    def cloud_preview(self):
        if not self.settings.online or not self.settings.key:
            self.notice.setText("请先在「偏好与资料」启用联网并提供本次会话密钥。")
            return
        if self.s.mode == "回放" or self.pack or not self.result:
            return
        token = self.s.turn
        try:
            preview = gateway.make_preview(self.result["facts"], self.settings.tone)
        except ValueError:
            self.notice.setText("本题不在云端公开句组中，继续使用本地答案。")
            return
        if not self.dialog_text(
            "DeepSeek · 发送前确认",
            "https://api.deepseek.com/chat/completions\n本次请求可能计费。发送以下正文和身份认证头，取消则不联网。\n\n"
            + preview,
            True,
        ):
            return
        if not self.s.allow_cloud(token):
            self.notice.setText("画面已变化或本轮、本局额度已用完。")
            return
        self.cloud.setEnabled(False)
        key = self.settings.key
        self.notice.setText("等待云端补充，原答案仍然可用。")
        self.run(token, "cloud", lambda: gateway.request(preview, key))

    def references(self):
        self.dialog_text(
            "核对依据",
            "资料版本  "
            + self.version
            + "\n仅适用已核对的国服普通难度样例。数值以当前游戏为准。\n\n"
            + "\n".join(self.result.get("sources", []))
            + "\n\n"
            + "\n".join(self.preview_data.get("evidence", [])),
        )

    def log_text(self):
        return "\n".join(
            [
                self.code + "  " + self.version,
                " → ".join(self.s.history),
                *self.s.observations,
            ]
        )

    def review_log(self):
        self.dialog_text(
            "本局临时记录",
            self.log_text()
            + "\n\n结束后自动清除。请在结束前选择「存复盘」并确认保存。",
        )

    def open_library(self):
        if self.s.mode == "回放":
            self.notice.setText("回放中不访问个人档案，请停止回放后再打开。")
            return
        self.lib.exec()

    def offer_fields(self):
        if self.s.mode != "回放":
            self.lib.offer(
                self.preview_data.get("names", []), self.preview_data.get("fields", {})
            )
            self.open_library()

    def draft(self, kind):
        if self.s.mode == "回放":
            self.notice.setText("回放期间不写正式档案。")
            return
        data = self.log_text() if kind == "复盘" else ""
        self.lib.draft(
            kind,
            (
                data
                + "\n"
                + self.version
                + "  "
                + self.last
                + "\n"
                + self.result.get("text", "")
            ).strip(),
        )
        self.open_library()

    def preferences(self):
        if self.settings.exec():
            self.cancel(False)
            self.configure()
            self.notice.setText("偏好已应用。若更新了资料包，将在下一局生效。")
            if self.last:
                self.repeat(self.settings.depth)

    def finish(self):
        if (self.s.history or self.last or self.s.observations) and (
            QMessageBox.question(
                self,
                "结束本局",
                "未保存的本局内容将清除。确定结束？",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        self.source.stop()

    def closeEvent(self, event):
        self.closed = True
        self.source.stop()
        self.voice.close()
        self.lib.shutdown()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Arknights Tutor")
    app.setStyle("Fusion")
    app.setStyleSheet(THEME)
    win = MainWindow()
    win.show()
    return app.exec()
