"""No credentials or external traffic. Replace the transport for every test."""

import json
import ssl
import threading
import time
from email.message import Message
from unittest.mock import MagicMock

import pytest

from battle_coach import model_gateway as gw
from battle_coach.teaching.lessons import OPERATORS, answer

KEY = "offline-credential-for-test"
FACTS = answer("克洛丝的一技能", {})["facts"]
VALID = {"order": ["F2", "F1"], "follow_up": "Q1", "tone": "直接"}


def envelope(content, *, finish="stop", message=None, choice=None):
    msg = {"role": "assistant", "content": content, **(message or {})}
    result = {"message": msg, "finish_reason": finish, "index": 0, "logprobs": None, **(choice or {})}
    return json.dumps({"choices": [result], "model": "deepseek-flash", "usage": {}}).encode()


@pytest.fixture(autouse=True)
def transport(monkeypatch):
    factory = MagicMock()
    monkeypatch.setattr(gw.http.client, "HTTPSConnection", factory)
    connection = factory.return_value
    response = connection.getresponse.return_value.__enter__.return_value
    response.headers = Message()
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    response.status = 200
    response.read.return_value = envelope(json.dumps(VALID))
    return factory, connection, response


def preview():
    return gw.make_preview(FACTS, "直接")


def test_post_exact_preview_once(transport):
    factory, conn, response = transport
    body = preview()
    factory.assert_not_called()
    assert KEY not in body
    wire = json.loads(body)
    assert wire["max_tokens"] == 256 and wire["model"] == "deepseek-flash"
    assert wire["stream"] is False and wire["response_format"] == {"type": "json_object"}
    assert wire["thinking"] == {"type": "disabled"}
    assert wire["tool_choice"] == "none" and "tools" not in wire
    assert [m["role"] for m in wire["messages"]] == ["system", "user"]
    assert json.loads(wire["messages"][1]["content"])["facts"] == {"F1": FACTS[0], "F2": FACTS[1]}
    assert gw.request(body, KEY) == f"{FACTS[1]}\n{FACTS[0]}\n你会先检查哪个条件？"
    factory.assert_called_once()
    assert factory.call_args.args == ("api.deepseek.com", 443)
    options = factory.call_args.kwargs
    assert 0 < options["timeout"] <= 8 and gw._TIMEOUT == 8
    assert options["context"].check_hostname and options["context"].verify_mode == ssl.CERT_REQUIRED
    conn.request.assert_called_once()
    assert conn.request.call_args.args == ("POST", "/chat/completions")
    assert conn.request.call_args.kwargs["body"] == body.encode("utf-8")
    assert conn.request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + KEY
    assert not conn.auto_open
    response.read.assert_called_once_with(65537)
    conn.close.assert_called_once()


@pytest.mark.parametrize("tone,follow", [("温和", "none"), ("直接", "Q1"), ("提问式", "Q2")])
def test_compare_offline_and_reordered_detail(transport, tone, follow):
    _, _, response = transport
    facts = answer("能天使带哪个技能", {"depth": "深入"})["facts"]
    order = ["F4", "F5", "F1", "F2", "F3", "F6", "F7"]
    response.read.return_value = envelope(json.dumps({"order": order, "tone": tone, "follow_up": follow}))
    lines = gw.request(gw.make_preview(facts, tone), KEY).splitlines()
    if follow == "Q1":
        assert lines.pop() == "你会先检查哪个条件？"
    if follow == "Q2":
        assert lines.pop(0) == "要不要再看一个具体例子？"
    assert sorted(lines) == sorted(facts)
    assert lines == [facts[int(item[1]) - 1] for item in order]


def test_complete_public_groups_no_profile_or_user_prose():
    private = {
        "operator": "能天使",
        "budget": "秘密预算123456",
        "stage": "1-7",
        "roster": [{"name": "能天使", "elite": "1", "level": "69", "note": "私密备注"}],
    }
    for question in [
        "先打谁",
        "阻挡数",
        "DPS",
        "HPS",
        "技力是什么",
        "战前布阵",
        "能天使模组一级",
        "能天使模组二级",
        "能天使模组三级",
        "能天使先培养谁",
    ]:
        response = answer(question + "，这是我的私人问题", private)
        body = gw.make_preview(response["facts"], "温和")
        for value in ("秘密预算", "123456", "私密备注", "私人问题", "69"):
            assert value not in body
    for name in OPERATORS:
        for depth in ("标准", "深入"):
            result = answer("带哪个技能", {"operator": name, "depth": depth})
            assert gw.make_preview(result["facts"], "直接")


def test_no_roster_export_and_no_unknown_pack(monkeypatch):
    ctx = {"roster": [{"name": "芙蓉"}, {"name": "能天使"}]}
    with pytest.raises(ValueError):
        gw.make_preview(answer("先培养谁", ctx)["facts"], "温和")
    # Max elite gives only a general reminder with no comparison, so stay local.
    top = {"roster": [{"name": "能天使", "elite": "2", "level": "69"}]}
    with pytest.raises(ValueError):
        gw.make_preview(answer("能天使先培养谁", top)["facts"], "温和")
    gw._approved.cache_clear()
    monkeypatch.setattr(gw, "_KNOWLEDGE_SHA256", "unknown")
    with pytest.raises(ValueError):
        preview()


@pytest.mark.parametrize(
    "facts",
    [
        [],
        ["可见的私人备注"],
        ["https://example.org"],
        [None],
        FACTS + ["原问题"],
        [FACTS[0]],
        FACTS[::-1],
        ["a" * 500],
    ],
)
def test_unapproved_or_partial_groups(transport, facts):
    with pytest.raises(ValueError):
        gw.make_preview(facts, "温和")
    transport[0].assert_not_called()


@pytest.mark.parametrize(
    "edit",
    [
        lambda s: s.replace("deepseek-flash", "other"),
        lambda s: s.replace("256", "1024"),
        lambda s: s.replace("克洛丝", "私密备注"),
        lambda s: s.replace('"tool_choice":"none"', '"tool_choice":"auto"'),
        lambda s: '{"messages":[],' + s[1:],
        lambda s: s[:-1] + ',"extra":"私密备注"}',
        lambda s: " " + s,
        lambda s: "",
        lambda s: "[" * 2000,
    ],
)
def test_no_request_if_preview_changed(transport, edit):
    with pytest.raises(ValueError, match="校验"):
        gw.request(edit(preview()), KEY)
    transport[0].assert_not_called()


def test_no_implicit_key_or_freeform_style(transport, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy-for-test")
    with pytest.raises(ValueError):
        gw.make_preview(FACTS, "偷偷发送我的档案")
    for key in ("", "  ", "secret\n", "密钥", "x" * 513):
        with pytest.raises(ValueError):
            gw.request(preview(), key)
    transport[0].assert_not_called()


@pytest.mark.parametrize(
    "update",
    [
        {"order": ["F1"]},
        {"order": ["F2", "F2"]},
        {"order": ["F1", "F99"]},
        {"order": [[1], [2]]},
        {"order": [True, "F2"]},
        {"order": "F1"},
        {"follow_up": "Q9"},
        {"follow_up": ["Q1"]},
        {"tone": "温和"},
        {"response": "这是模型编造的答案"},
        {"url": "https://example.org"},
        {"script": "none"},
    ],
)
def test_no_free_text_or_bad_ids(transport, update):
    _, _, response = transport
    response.read.return_value = envelope(json.dumps({**VALID, **update}))
    with pytest.raises(RuntimeError, match="编号"):
        gw.request(preview(), KEY)


def test_do_not_move_conclusion_before_condition(transport):
    facts = answer("克洛丝先打谁", {})["facts"]
    with pytest.raises(RuntimeError, match="编号"):
        gw.request(gw.make_preview(facts, "直接"), KEY)


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"\xff",
        b" " * 65537,
        b'{"choices":[]}',
        b'{"choices":[],"choices":[]}',
        envelope('{"order":[],"order":["F1","F2"],"tone":"直接","follow_up":"none"}'),
        envelope(" " * 100),
        envelope("[" * 3000),
        envelope("null"),
        envelope("NaN"),
        envelope(json.dumps(VALID), finish="length"),
        envelope(json.dumps(VALID), finish="tool_calls"),
        envelope(json.dumps(VALID), message={"tool_calls": [{}]}),
        envelope(json.dumps(VALID), message={"server_tool_calls": [{}]}),
        envelope(json.dumps(VALID), message={"role": "user"}),
        envelope(json.dumps(VALID), message={"reasoning_content": "不应显示的解释"}),
        envelope(json.dumps(VALID), choice={"unknown": "额外信息"}),
    ],
)
def test_inbound_rejects_malformed_and_tools(transport, body):
    _, conn, response = transport
    response.read.return_value = body
    with pytest.raises(RuntimeError, match="编号"):
        gw.request(preview(), KEY)
    conn.request.assert_called_once()
    conn.close.assert_called_once()


@pytest.mark.parametrize("status", [301, 302, 307, 308, 401, 402, 429, 500])
def test_http_error_never_redirect_retry_or_display_body(transport, status):
    factory, conn, response = transport
    response.status = status
    response.headers["Location"] = "https://example.org"
    response.read.return_value = KEY.encode()
    with pytest.raises(RuntimeError) as error:
        gw.request(preview(), KEY)
    assert KEY not in str(error.value)
    factory.assert_called_once()
    conn.request.assert_called_once()
    response.read.assert_not_called()
    conn.close.assert_called_once()


def test_no_network_exception_details(transport):
    _, conn, _ = transport
    conn.connect.side_effect = OSError(KEY)
    with pytest.raises(RuntimeError, match="连接") as error:
        gw.request(preview(), KEY)
    assert KEY not in str(error.value)
    conn.request.assert_not_called()
    conn.close.assert_called_once()


def test_total_timeout_and_late_connect_cannot_post(transport, monkeypatch):
    _, conn, _ = transport
    release, done = threading.Event(), threading.Event()
    conn.connect.side_effect = lambda: release.wait(2)
    conn.close.side_effect = done.set
    monkeypatch.setattr(gw, "_TIMEOUT", 0.08)
    start = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="超时"):
            gw.request(preview(), KEY)
        assert time.monotonic() - start < 1
    finally:
        release.set()
    assert done.wait(1)
    conn.request.assert_not_called()


def test_reject_html_even_with_valid_json_payload(transport):
    _, _, response = transport
    response.headers.replace_header("Content-Type", "text/html")
    with pytest.raises(RuntimeError):
        gw.request(preview(), KEY)
    response.read.assert_not_called()


def test_every_approved_group_keeps_entire_original_content(transport):
    _, _, response = transport
    for facts in gw._approved():
        body = gw.make_preview(list(facts), "直接")
        ids = [f"F{n + 1}" for n in range(len(facts))]
        response.read.return_value = envelope(json.dumps({"order": ids, "follow_up": "none", "tone": "直接"}))
        assert gw.request(body, KEY).splitlines() == list(facts)
