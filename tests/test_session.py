import json
import sys

import pytest

from battle_coach.sandbox import client as sandbox
from battle_coach.teaching import lessons
from battle_coach.teaching.session import Session


def test_cancel_and_cooldown():
    s = Session()
    assert s.enter("暂停", "1-7", 1)
    first = s.turn
    assert not s.enter("暂停", "1-7", 35)
    assert not s.enter("战斗", "1-7", 5)
    assert not s.allow_cloud(first)
    assert not s.enter("暂停", "1-7", 8)
    s.enter("战斗", "1-7", 40)
    assert s.enter("暂停", "1-7", 42)
    s.reset("回放")
    assert not s.allow_cloud(s.turn)
    assert not s.history and not s.mark
    assert not s.enter("战前", "", 43)


def test_limited_authorizations():
    s = Session()
    for _ in range(10):
        assert s.allow_cloud(s.invalidate())
        assert not s.allow_cloud(s.turn)
    assert not s.allow_cloud(s.invalidate())


@pytest.mark.skipif(
    sys.platform not in ("win32", "darwin"), reason="requires native sandbox"
)
def test_native_worker():
    for pack in (
        None,
        json.loads(sandbox.WORKER.with_name("knowledge.json").read_bytes()),
    ):
        ans = sandbox.transact("克洛丝的二技能怎么开？", {}, pack)
        assert ans["status"] == "conflict"
    result = sandbox.compare("1-7", 3, 2, "右", "克洛丝", "1")
    assert [4, 3] in result["右"] and [4, 3] not in result["左"]
    for stage in lessons.STAGES:
        assert "预案" in sandbox.transact("怎么摆位？", {"stage": stage})["text"]


def test_reject_forged(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        sandbox, "_mac", lambda data: sandbox.packet({"id": "old", "ok": True})
    )
    with pytest.raises(RuntimeError):
        sandbox.transact("", {})
    with pytest.raises(ValueError):
        sandbox.packet("a" * 65537)


@pytest.mark.skipif(
    sys.platform not in ("win32", "darwin"), reason="requires OS sandbox"
)
def test_all_frozen_answers_in_sandbox():
    import test_acceptance_content as bank

    for case in bank.POSITIVE + bank.NEGATIVE:
        ctx = {"depth": "标准", **case.context}
        assert sandbox.transact(case.prompt, ctx) == lessons.answer(case.prompt, ctx)
