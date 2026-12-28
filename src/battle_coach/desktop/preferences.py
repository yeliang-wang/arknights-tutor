"""Local teacher preferences, explicit session-only online access and signed packs."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from battle_coach.teaching import lessons
from battle_coach.teaching.packs import Packs

_TONES = ("温和", "直接", "提问式")
_DEPTHS = ("简明", "标准", "深入")
_DEFAULT = {
    "teacher": "副官",
    "custom": "老师",
    "tone": "温和",
    "depth": "标准",
    "volume": 70,
    "reminders": True,
}


def _valid(data):
    return (
        type(data) is dict
        and data.keys() == _DEFAULT.keys()
        and type(data["custom"]) is str
        and bool(re.fullmatch(r"[\w· .-]{1,16}", data["custom"]))
        and data["custom"].strip() == data["custom"]
        and data["custom"] != "副官"
        and data["teacher"] in ("副官", data["custom"])
        and data["tone"] in _TONES
        and data["depth"] in _DEPTHS
        and type(data["volume"]) is int
        and 0 <= data["volume"] <= 100
        and type(data["reminders"]) is bool
    )


def _note(text):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _button(text, slot):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.clicked.connect(slot)
    return button


def _changes(old, new):
    items = []
    for field, title in (
        ("operators", "干员"),
        ("promotion", "精英化"),
        ("modules", "模组"),
        ("stages", "关卡"),
    ):
        changed = [key for key, entry in new[field].items() if old[field][key] != entry]
        if changed:
            items.append(title + " · " + "、".join(changed))
    return "\n".join(items) or "教学条目未变，仅版本或说明不同。"


class Preferences(QDialog):
    def __init__(self, folder: Path, packs: Packs, parent=None):
        super().__init__(parent)
        self.setWindowTitle("教学与资料设置")
        self.resize(528, 408)
        self._path = Path(folder) / "preferences.json"
        self._packs = packs
        data = _DEFAULT.copy()
        self._notice = ""
        if self._path.exists():
            try:
                with self._path.open("rb") as stream:
                    saved = json.loads(stream.read(4097))
                if not _valid(saved):
                    raise ValueError
                data = saved
            except (OSError, ValueError, RecursionError):
                self._notice = "本地偏好无法读取，已使用默认设置。"
        self._set_values(data)
        self.online, self.key = False, ""
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        teacher = QWidget()
        self.tabs.addTab(teacher, "教学偏好")
        form = QFormLayout(teacher)
        form.setContentsMargins(16, 18, 16, 16)
        form.setVerticalSpacing(13)
        self.identity = QComboBox()
        self.identity.addItems(["副官", "自定义教师"])
        self.name_field = QLineEdit()
        self.name_field.setMaxLength(16)
        self.name_field.setPlaceholderText("教师称呼，最多 16 个字")
        self.identity.currentIndexChanged.connect(lambda i: self.name_field.setEnabled(i == 1))
        form.addRow("教师", self.identity)
        form.addRow("自定义称呼", self.name_field)
        self.tone_field = QComboBox()
        self.tone_field.addItems(_TONES)
        self.depth_field = QComboBox()
        self.depth_field.addItems(_DEPTHS)
        form.addRow("表达方式", self.tone_field)
        form.addRow("讲解深度", self.depth_field)
        row = QHBoxLayout()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.volume_label = QLabel()
        self.volume_label.setMinimumWidth(46)
        self.slider.valueChanged.connect(lambda n: self.volume_label.setText(f"{n}%"))
        row.addWidget(self.slider, 1)
        row.addWidget(self.volume_label)
        form.addRow("讲解音量", row)
        self.reminder_box = QCheckBox("在战前、暂停和结算时主动提醒")
        form.addRow("", self.reminder_box)

        network = QWidget()
        self.tabs.addTab(network, "云端讲解")
        online = QVBoxLayout(network)
        online.setContentsMargins(16, 18, 16, 16)
        online.setSpacing(13)
        self.network_box = QCheckBox("本次运行允许逐次预览 DeepSeek 请求")
        online.addWidget(self.network_box)
        online.addWidget(
            _note(
                "默认离线。每次发送前请核对公开教学句和目标地址。"
                "确认后可能发生费用，截图、原始问题和档案不会发送。"
            )
        )
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(512)
        self.password.setPlaceholderText("输入本次会话的 API 密钥")
        self.password.setAccessibleName("仅限本次运行使用的 API 密钥")
        self.password.setClearButtonEnabled(True)
        online.addWidget(self.password)
        self.env_button = _button("从 DEEPSEEK_API_KEY 读取", self._from_env)
        online.addWidget(self.env_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.network_note = _note("")
        online.addWidget(self.network_note)
        online.addStretch()
        online.addWidget(_note("密钥和联网开关均不写入偏好文件。取消勾选并保存即可清除本次会话密钥。"))
        self.network_box.toggled.connect(self._online_mode)

        knowledge = QWidget()
        self.tabs.addTab(knowledge, "资料版本")
        panel = QVBoxLayout(knowledge)
        panel.setContentsMargins(16, 18, 16, 16)
        panel.setSpacing(13)
        self.version_label = _note("")
        self.pack_note = _note("")
        panel.addWidget(self.version_label)
        panel.addWidget(
            _note(
                "仅安装通过本机发布公钥校验的 .aktpack 文件。"
                "安装和回退单独确认，从下一局起生效，取消偏好设置不会撤销已确认的资料操作。"
            )
        )
        actions = QHBoxLayout()
        self.install_button = _button("选择签名资料包", self._install)
        self.rollback_button = _button("回退上一版", self._rollback)
        actions.addWidget(self.install_button)
        actions.addWidget(self.rollback_button)
        actions.addStretch()
        panel.addLayout(actions)
        panel.addWidget(self.pack_note)
        panel.addStretch()
        self.notice = _note("")
        root.addWidget(self.notice)
        footer = QHBoxLayout()
        footer.addStretch()
        self.cancel_button = _button("取消", self.reject)
        self.save_button = _button("保存设置", self.accept)
        self.save_button.setObjectName("primary")
        self.save_button.setDefault(True)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.save_button)
        root.addLayout(footer)
        self._restore()

    def _set_values(self, data):
        self.teacher, self._custom = data["teacher"], data["custom"]
        self.tone, self.depth = data["tone"], data["depth"]
        self.volume, self.reminders = data["volume"], data["reminders"]

    def _restore(self):
        self.identity.setCurrentIndex(int(self.teacher != "副官"))
        self.name_field.setText(self._custom)
        self.name_field.setEnabled(self.identity.currentIndex() == 1)
        self.tone_field.setCurrentText(self.tone)
        self.depth_field.setCurrentText(self.depth)
        self.slider.setValue(self.volume)
        self.volume_label.setText(f"{self.volume}%")
        self.reminder_box.setChecked(self.reminders)
        self.network_box.setChecked(self.online)
        self._online_mode(self.online)
        self.password.setText(self.key)
        self.notice.setText(self._notice)
        self.notice.setVisible(bool(self._notice))
        self._refresh_packs()

    def showEvent(self, event):
        self._restore()
        super().showEvent(event)

    def _online_mode(self, enabled):
        self.password.setEnabled(enabled)
        self.env_button.setEnabled(enabled)
        if not enabled:
            self.password.clear()
        self.network_note.setText("仅用于 api.deepseek.com" if enabled else "离线 · 仅使用本地讲解")

    def _from_env(self):
        if not self.network_box.isChecked():
            return
        key = os.environ.get("DEEPSEEK_API_KEY", "")
        if not re.fullmatch(r"[!-~]{1,512}", key):
            self.network_note.setText("未找到可用的环境变量，请手动输入密钥。")
            return
        self.password.setText(key)
        self.network_note.setText("已读取环境变量，保存后仅供本次运行使用。")

    def _current_pack(self):
        raw = self._packs.verified_bytes()
        return json.loads(raw) if raw else lessons._BUILTIN

    def _refresh_packs(self, message=""):
        current = self._current_pack()
        self.version_label.setText(f"下一局资料　{current['version']}　·　国服普通主线")
        self.pack_note.setText(message or self._packs.notice)
        self.rollback_button.setEnabled(
            bool(self._packs.notice or current["version"] != lessons._BUILTIN["version"])
        )

    def _confirm(self, title, text):
        return (
            QMessageBox.question(
                self,
                title,
                text,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            == QMessageBox.StandardButton.Yes
        )

    def _install(self):
        name, _ = QFileDialog.getOpenFileName(self, "选择签名资料包", "", "副官资料包 (*.aktpack)")
        if not name:
            return
        try:
            # Verify in isolation and install exactly the staged bytes reviewed here.
            with TemporaryDirectory(prefix="tutor-review-") as temp:
                staged = Packs(Path(temp))
                version = staged.install(Path(name))
                path = staged.active()
                if path is None:
                    raise ValueError("无法复核所选资料。")
                old = self._current_pack()
                changes = _changes(old, json.loads(path.read_bytes()))
                if not self._confirm(
                    "安装已验签的资料包",
                    f"{old['version']} → {version}\n\n{changes}\n\n确认安装并从下一局使用？",
                ):
                    return
                installed = self._packs.install(path.with_suffix(".aktpack"))
            self._refresh_packs(f"已安装 {installed}，下一局生效。")
        except ValueError as exc:
            self.pack_note.setText(str(exc))
        except OSError:
            self.pack_note.setText("无法读取或写入资料，请检查文件和目录权限。")

    def _rollback(self):
        if not self._confirm(
            "回退资料版本", "回到上一份可用资料，可能是内置版。当前对局保持不变，确认从下一局使用？"
        ):
            return
        try:
            version = self._packs.rollback()
            self._refresh_packs(f"已回退到 {version}，下一局生效。")
        except ValueError as exc:
            self.pack_note.setText(str(exc))
        except OSError:
            self.pack_note.setText("回退失败，请检查资料目录权限。")

    def prefix(self, text: str) -> str:
        if not text:
            return text
        if self.tone == "提问式":
            return f"{self.teacher} · 你会先核对哪个条件？\n{text}"
        if self.tone == "温和":
            return f"{self.teacher} · {text}\n哪里还不清楚，可以接着问我。"
        return f"{self.teacher} · {text}"

    def accept(self):
        use_custom = self.identity.currentIndex() == 1
        name = self.name_field.text().strip() if use_custom else self._custom
        values = {
            "teacher": name if use_custom else "副官",
            "custom": name,
            "tone": self.tone_field.currentText(),
            "depth": self.depth_field.currentText(),
            "volume": self.slider.value(),
            "reminders": self.reminder_box.isChecked(),
        }
        if not _valid(values):
            self.tabs.setCurrentIndex(0)
            self.notice.setText("请为自定义教师填写不同于副官的称呼，使用汉字、字母或数字。")
            self.notice.show()
            self.name_field.setFocus()
            return
        enabled = self.network_box.isChecked()
        key = self.password.text() if enabled else ""
        if enabled and not re.fullmatch(r"[!-~]{1,512}", key):
            self.tabs.setCurrentIndex(1)
            self.network_note.setText("请先提供有效密钥，或取消勾选以保持离线。")
            self.password.setFocus()
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            out = QSaveFile(str(self._path))
            raw = json.dumps(values, ensure_ascii=False).encode()
            if (
                not out.open(QIODevice.OpenModeFlag.WriteOnly)
                or out.write(raw) != len(raw)
                or not out.commit()
            ):
                raise OSError
        except OSError:
            self.notice.setText("偏好未保存，请检查本地目录权限。")
            self.notice.show()
            return
        self._set_values(values)
        self.online, self.key = enabled, key
        self._notice = ""
        self.password.clear()
        super().accept()

    def reject(self):
        self.password.clear()
        super().reject()
