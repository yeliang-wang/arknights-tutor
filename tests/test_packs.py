import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from battle_coach.teaching import lessons, packs
from tools.pack_sign import sign


def _raw(version="cn-0.1.1"):
    data = json.loads(Path(lessons.__file__).with_name("knowledge.json").read_bytes())
    data["version"] = version
    return json.dumps(data, ensure_ascii=False).encode()


def _signed(raw, key, digest=None):
    message = packs.HEADER + (digest or hashlib.sha256(raw).digest()) + raw
    return message + key.sign(message)


@pytest.fixture()
def publisher(tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    public = tmp_path / "installation" / "publisher.pem"
    public.parent.mkdir()
    public.write_bytes(
        key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    )
    monkeypatch.setattr(packs, "PUBLISHER", public)
    return key


@pytest.fixture()
def local(tmp_path):
    return packs.Packs(tmp_path / "profile" / "packs")


def _package(folder, key, version="cn-0.1.1"):
    raw = folder / (version + ".json")
    pkg = folder / (version + ".aktpack")
    raw.write_bytes(_raw(version))
    assert sign(raw, pkg, key) == version
    return pkg


def test_installed_anchor_required_even_after_valid_install(tmp_path, publisher, local):
    assert local.active() is None
    pkg = _package(tmp_path, publisher)
    assert local.install(pkg) == "cn-0.1.1"
    # A public key in the writable directory must never authorize a package.
    (local.folder / "publisher.pem").write_bytes(packs.PUBLISHER.read_bytes())
    packs.PUBLISHER.unlink()
    assert local.active() is None and "公钥" in local.notice
    with pytest.raises(ValueError, match="公钥"):
        local.install(pkg)


def test_install_numeric_order_restart_and_rollback(tmp_path, publisher, local):
    first = _package(tmp_path, publisher, "cn-0.1.9")
    second = _package(tmp_path, publisher, "cn-0.1.10")
    assert local.install(first) == "cn-0.1.9"
    original = local.active()
    snapshot = local.verified_bytes()
    assert snapshot == original.read_bytes()
    assert local.install(second) == "cn-0.1.10"
    reopened = packs.Packs(local.folder)
    assert lessons.validate_knowledge(reopened.active()) == "cn-0.1.10"
    assert original.read_bytes() == snapshot
    for pkg in (first, second):
        with pytest.raises(ValueError, match="更新"):
            reopened.install(pkg)
    assert reopened.rollback() == "cn-0.1.9"
    assert reopened.active() == original
    assert reopened.rollback() == lessons._BUILTIN["version"]
    assert reopened.active() is reopened.verified_bytes() is None
    with pytest.raises(ValueError):
        reopened.rollback()


@pytest.mark.parametrize(
    "reason",
    [
        "wrong_key",
        "digest",
        "tampered",
        "signature",
        "unknown_field",
        "version",
        "duplicate",
        "too_big",
        "trailing",
        "unsigned",
        "layout",
        "lower",
    ],
)
def test_reject_ineligible_package_preserving_active(
    tmp_path, publisher, local, reason
):
    local.install(_package(tmp_path, publisher))
    good = local.active()
    raw = _raw("cn-0.1.2")
    package = _signed(raw, publisher)
    if reason == "wrong_key":
        package = _signed(raw, Ed25519PrivateKey.generate())
    if reason == "digest":
        package = _signed(raw, publisher, bytes(32))
    if reason == "tampered":
        package = package.replace(b"cn-0.1.2", b"cn-0.1.3")
    if reason == "signature":
        package = package[:-1] + bytes([package[-1] ^ 1])
    if reason == "unknown_field":
        package = _signed(b'{"code":"trap",' + raw[1:], publisher)
    if reason == "version":
        package = _signed(_raw("cn-0.1.020"), publisher)
    if reason == "duplicate":
        package = _signed(b'{"version":"cn-0.1.3",' + raw[1:], publisher)
    if reason == "too_big":
        package = _signed(raw.ljust(packs.LIMIT + 1), publisher)
    if reason == "trailing":
        package += b"trailing"
    if reason == "unsigned":
        package = raw
    if reason == "layout":
        data = json.loads(raw)
        data["stages"]["1-7"]["steps"][0]["row"] = 2
        package = _signed(json.dumps(data, ensure_ascii=False).encode(), publisher)
    if reason == "lower":
        package = _signed(_raw("cn-0.0.1"), publisher)
    bad = tmp_path / "bad.aktpack"
    bad.write_bytes(package)
    with pytest.raises(ValueError):
        local.install(bad)
    assert local.active() == good and not list(local.folder.glob(".pending-*"))


def test_corrupt_slots_and_bad_pointer(tmp_path, publisher, local):
    local.install(_package(tmp_path, publisher))
    older = local.active()
    local.install(_package(tmp_path, publisher, "cn-0.1.2"))
    local.active().write_text("{}", encoding="utf8")
    new = packs.Packs(local.folder)
    assert new.active() == older and "回退" in new.notice
    older.with_suffix(".aktpack").unlink()
    assert new.active() is None and "内置" in new.notice
    (local.folder / "active").write_text("../escape\n-\n")
    assert new.active() is None and "内置" in new.notice


def test_refuse_rollback_if_previous_damaged(tmp_path, publisher, local):
    local.install(_package(tmp_path, publisher))
    old = local.active()
    local.install(_package(tmp_path, publisher, "cn-0.1.2"))
    old.unlink()
    with pytest.raises(ValueError):
        local.rollback()
    assert lessons.validate_knowledge(local.active()) == "cn-0.1.2"


def test_failed_atomic_switch_retains_previous_version(
    tmp_path, publisher, local, monkeypatch
):
    local.install(_package(tmp_path, publisher))
    old = local.active()
    replace = packs.os.replace

    def interrupted(src, dst):
        if dst == local.folder / "active":
            raise OSError("simulated interruption")
        replace(src, dst)

    monkeypatch.setattr(packs.os, "replace", interrupted)
    with pytest.raises(OSError, match="interruption"):
        local.install(_package(tmp_path, publisher, "cn-0.1.2"))
    assert packs.Packs(local.folder).active() == old
    assert not list(local.folder.glob(".pending-*"))


def test_concurrent_updates_never_lower_active(tmp_path, publisher, local):
    packages = [_package(tmp_path, publisher, f"cn-0.1.{n}") for n in (10, 3, 12, 5)]

    def update(source):
        try:
            packs.Packs(local.folder).install(source)
        except ValueError as exc:
            assert "更新" in str(exc)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(update, packages))
    assert lessons.validate_knowledge(local.active()) == "cn-0.1.12"


def test_exact_size_limit_and_no_overwrite(tmp_path, publisher, local):
    source = tmp_path / "资料.json"
    source.write_bytes(_raw().ljust(packs.LIMIT))
    destination = tmp_path / "已签名.aktpack"
    assert sign(source, destination, publisher) == "cn-0.1.1"
    with pytest.raises(FileExistsError):
        sign(source, destination, publisher)
    assert local.install(destination) == "cn-0.1.1"
    assert local.verified_bytes() == source.read_bytes()


def test_signing_tool_encrypted_key(tmp_path, publisher, local, monkeypatch):
    import secrets
    import sys

    from cryptography.hazmat.primitives.serialization import (
        BestAvailableEncryption,
        PrivateFormat,
    )

    from tools import pack_sign

    source = tmp_path / "reviewed.json"
    source.write_bytes(_raw())
    password = secrets.token_urlsafe()
    private = tmp_path / "publisher-key.pem"
    private.write_bytes(
        publisher.private_bytes(
            Encoding.PEM,
            PrivateFormat.PKCS8,
            BestAvailableEncryption(password.encode()),
        )
    )
    package = tmp_path / "signed.aktpack"
    monkeypatch.setattr(
        sys, "argv", ["pack_sign", str(source), str(package), "--key", str(private)]
    )
    monkeypatch.setattr(pack_sign.getpass, "getpass", lambda _: password)
    pack_sign.main()
    assert local.install(package) == "cn-0.1.1"
    assert local.verified_bytes() == source.read_bytes()


def test_installed_knowledge_changes_rule_output_only_after_reload(
    tmp_path, publisher, local
):
    data = json.loads(_raw())
    marker = "仅在外部测试资料中出现的提示"
    data["operators"]["能天使"]["tip"] = marker
    archive = tmp_path / "test.aktpack"
    archive.write_bytes(
        _signed(json.dumps(data, ensure_ascii=False).encode(), publisher)
    )
    local.install(archive)

    def text():
        return lessons.answer("能天使技能", {"operator": "能天使"})["text"]

    try:
        lessons.load_knowledge(local.active())
        assert marker in text()
        local.rollback()
        assert marker in text()
        lessons.load_knowledge(local.active())
        assert marker not in text()
    finally:
        lessons.load_knowledge()
