import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QFileDialog, QLineEdit

from battle_coach.desktop.preferences import Preferences
from battle_coach.teaching import lessons, packs
from tools.pack_sign import sign


@pytest.fixture
def prefs(qtbot, tmp_path):
    dialog = Preferences(tmp_path, packs.Packs(tmp_path / "packs"))
    qtbot.addWidget(dialog)
    return dialog


def test_defaults_and_reject(prefs, tmp_path):
    assert prefs.teacher == "副官" and prefs.tone == "温和" and prefs.depth == "标准"
    assert prefs.reminders and prefs.volume == 70 and not prefs.key and not prefs.online
    assert prefs.password.echoMode() == QLineEdit.EchoMode.Password
    assert not prefs.password.isEnabled() and not prefs.env_button.isEnabled()
    assert not prefs.rollback_button.isEnabled()
    prefs.show()
    prefs.identity.setCurrentIndex(1)
    prefs.name_field.setText("学姐")
    prefs.tone_field.setCurrentText("提问式")
    prefs.network_box.setChecked(True)
    prefs.password.setText("private-test-string")
    prefs.reject()
    assert prefs.password.text() == "" and not prefs.key and not prefs.online
    assert not (tmp_path / "preferences.json").exists()
    prefs.show()
    assert prefs.identity.currentIndex() == 0 and prefs.tone_field.currentText() == "温和"
    assert prefs.name_field.text() != "学姐"


def test_local_persistence_and_session_only_key(prefs, tmp_path, qtbot, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "only-a-fake-key")
    prefs.show()
    prefs.identity.setCurrentIndex(1)
    prefs.name_field.setText("晚星")
    prefs.depth_field.setCurrentText("深入")
    prefs.tone_field.setCurrentText("直接")
    prefs.slider.setValue(0)
    prefs.reminder_box.setChecked(False)
    prefs.network_box.setChecked(True)
    assert not prefs.password.text() and not prefs.key
    prefs.env_button.click()
    assert not prefs.key
    prefs.save_button.click()
    assert prefs.result() == QDialog.DialogCode.Accepted
    assert prefs.key == "only-a-fake-key" and prefs.online
    raw = (tmp_path / "preferences.json").read_text(encoding="utf-8")
    assert all(word not in raw for word in ("only-a-fake-key", "online", "key", "DEEPSEEK"))
    fresh = Preferences(tmp_path, prefs._packs)
    qtbot.addWidget(fresh)
    assert fresh.teacher == "晚星" and fresh.depth == "深入" and fresh.tone == "直接"
    assert fresh.volume == 0 and not fresh.reminders and fresh.volume_label.text() == "0%"
    assert not fresh.online and not fresh.key
    prefs.show()
    assert prefs.network_box.isChecked()
    prefs.network_box.setChecked(False)
    prefs.accept()
    assert not prefs.online and not prefs.key


def test_env_absent_invalid_and_invalid_name(prefs, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    prefs.show()
    prefs.network_box.setChecked(True)
    prefs.env_button.click()
    assert "未找到" in prefs.network_note.text()
    prefs.accept()
    assert prefs.isVisible() and not prefs.online
    prefs.network_box.setChecked(False)
    prefs.identity.setCurrentIndex(1)
    prefs.name_field.setText(" ")
    prefs.accept()
    assert prefs.isVisible() and prefs.teacher == "副官"


@pytest.mark.parametrize("tone", ["温和", "提问式", "直接"])
def test_tone_preserves_original_facts(prefs, tone):
    text = "普通克洛丝只有一个技能。\n没有站位就不能判断这一击。"
    prefs.tone_field.setCurrentText(tone)
    prefs.accept()
    rendered = prefs.prefix(text)
    assert rendered.count(text) == 1 and rendered.startswith("副官")
    assert ("？" in rendered) == (tone == "提问式")
    assert prefs.prefix("") == ""


def test_modal_dialog(prefs):
    QTimer.singleShot(0, prefs.save_button.click)
    assert prefs.exec() == QDialog.DialogCode.Accepted


def test_malformed_settings_dont_enable_network(tmp_path, qtbot):
    (tmp_path / "preferences.json").write_text('{"online":true,"key":"bad"}', encoding="utf-8")
    dialog = Preferences(tmp_path, packs.Packs(tmp_path / "packs"))
    qtbot.addWidget(dialog)
    assert "无法读取" in dialog.notice.text()
    assert not dialog.online and not dialog.key and dialog.teacher == "副官"


def test_signed_preview_install_cancel_and_rollback(prefs, tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    public = tmp_path / "publisher.pem"
    public.write_bytes(key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setattr(packs, "PUBLISHER", public)
    data = json.loads(Path(lessons.__file__).with_name("knowledge.json").read_bytes())
    data["version"] = "cn-0.1.1"
    data["operators"]["芬"]["tip"] = "示例更新。"
    raw = tmp_path / "sample.json"
    raw.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    package = tmp_path / "sample.aktpack"
    sign(raw, package, key)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(package), ""))
    reviews = []

    def decline(title, message):
        reviews.append(message)
        return False

    prefs.show()
    monkeypatch.setattr(prefs, "_confirm", decline)
    prefs.install_button.click()
    assert "芬" in reviews[0] and "cn-0.1.1" in reviews[0] and "下一局" in reviews[0]
    assert prefs._packs.active() is None

    def approve(title, message):
        package.write_bytes(b"changed after preview")
        return True

    monkeypatch.setattr(prefs, "_confirm", approve)
    prefs.install_button.click()
    assert prefs._packs.active() and prefs.rollback_button.isEnabled()
    assert "cn-0.1.1" in prefs.version_label.text()
    assert lessons.VERSION != "cn-0.1.1"
    prefs.reject()
    prefs.show()
    assert "cn-0.1.1" in prefs.version_label.text()
    monkeypatch.setattr(prefs, "_confirm", decline)
    prefs.rollback_button.click()
    assert prefs._packs.active()
    monkeypatch.setattr(prefs, "_confirm", approve)
    prefs.rollback_button.click()
    assert prefs._packs.active() is None
    assert "下一局" in prefs.pack_note.text()


def test_reject_unsigned_before_prompt(prefs, tmp_path, monkeypatch):
    package = tmp_path / "bad.aktpack"
    package.write_bytes(b"unsigned")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(package), ""))
    monkeypatch.setattr(prefs, "_confirm", lambda *_: pytest.fail("invalid package"))
    prefs.install_button.click()
    assert prefs._packs.active() is None and prefs.pack_note.text()
