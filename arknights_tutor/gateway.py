"""One approved, non-streaming DeepSeek ordering request. No local profile access."""

from __future__ import annotations

import hashlib
import http.client
import json
import re
import ssl
import threading
import time
from functools import lru_cache
from pathlib import Path
from queue import Empty, Queue

HOST = "api.deepseek.com"
PATH = "/chat/completions"
MODEL = "deepseek-flash"
_TIMEOUT = 8.0
_LIMIT = 64 * 1024
_TONES = ("温和", "直接", "提问式")
_QUESTIONS = {"none": "", "Q1": "你会先检查哪个条件？", "Q2": "要不要再看一个具体例子？"}
_KNOWLEDGE_SHA256 = "6c8cfddb84ad35700b34879eee92e393ca95fb67856dfad68e1312c55d277dae"
_INSTRUCTION = (
    "你只负责排列明日方舟公开教学句子的编号。按 tone 排列，温和先讲基础，直接先讲重点，"
    "提问式可选择追问。order 必须包含每个编号恰好一次。before 中每对编号须前者在先。"
    "follow_up 只能是 none、Q1 或 Q2，tone 原样返回。不输出任何其他文字。"
    '仅返回 JSON，例如 {"order":["F1","F2"],"follow_up":"Q1","tone":"温和"}。'
)
_UNAPPROVED = "本次没有匹配的已审核公开句组，请使用本地回答。"
_INVALID = "云端返回内容不符合编号或排序规则，已保留本地回答。"
_TIMED_OUT = "云端讲解超时，已保留本地回答，不会自动重试。"
_NETWORK = "连接 DeepSeek 失败，已保留本地回答，不会自动重试。"


@lru_cache(maxsize=1)
def _approved():
    """Compile complete public groups from a pinned resource, never the active user pack."""
    raw = Path(__file__).with_name("knowledge.json").read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != _KNOWLEDGE_SHA256:
        raise ValueError(_UNAPPROVED)
    data = json.loads(raw)
    targeting = (
        "先看目标是否在射程内、能否被攻击，再比较优先级。",
        "克洛丝、能天使、杰西卡是速射手，通常优先攻击可选的空中目标。",
    )
    groups = {
        targeting: ((1, 2),),
        (*targeting, "铁卫应先检查自己阻挡的敌人。"): ((1, 2), (1, 3)),
        (
            "阻挡数表示通常能同时拦住多少名普通敌人。",
            "翎羽挡一，芬和讯使挡二，米格鲁和蛇屠箱通常挡三。",
            "有些目标需要更多阻挡数，满员后就可能漏过去。",
        ): ((1, 2), (1, 3)),
        (
            "技力是发动技能要攒的点数。",
            "自动回复随时间积攒，攻击回复需要出手。",
            "触发是另一回事，手动可以等，自动在条件满足后就会开。",
        ): ((1, 2), (1, 3)),
        ("每秒伤害（DPS）等于一段时间内实际总伤害除以秒数。", "例如10秒内造成1200点伤害，平均每秒120点。"): (
            (1, 2),
        ),
        (
            "每秒有效治疗量等于实际恢复的生命除以秒数，排除溢出治疗。",
            "例如10秒内实际恢复800点，平均每秒恢复80点。",
        ): ((1, 2),),
        ("对照时固定同一名干员与站位，只改朝向。", "路格落在范围内，还需核对目标能否被选中。"): (),
    }
    for stage, example in (
        ("1-4", "精英0克洛丝站第2行第4列，由朝下改朝上会失去第3行第3列的覆盖。"),
        ("1-7", "精英0克洛丝站第3行第2列，由朝右改朝左会失去第3行第3列的覆盖。"),
    ):
        groups[(data["stages"][stage]["lesson"], example, "初始部署费用为10，最多同时部署8名干员。")] = (
            (1, 2),
        )
    for name, op in data["operators"].items():
        pairs = []
        for i, (title, recovery, trigger, effect, _, example) in enumerate(op["skills"], 1):
            summary = f"{name}技能{i}「{title}」精英{i - 1}解锁，{recovery}，{trigger}。{effect}"
            detail = f"{title}技能7级未专精，技力{example}"
            pairs.append((summary, detail))
            groups[(op["tip"], summary)] = ()
            groups[(op["tip"], summary, detail)] = ((2, 3),)
        groups[(op["tip"], *(s for s, _ in pairs))] = ()
        groups[(op["tip"], *(s for pair in pairs for s in pair))] = tuple(
            (i * 2, i * 2 + 1) for i in range(1, len(pairs) + 1)
        )
        stars = op["stars"]
        caps = {3: (40,), 4: (45, 60), 5: (50, 70), 6: (50, 80)}[stars]
        for i, cost in enumerate(data["promotion"]["三星" if stars == 3 else name]):
            summary = (
                f"{name}从精英{i}等级{caps[i]}升精英{i + 1}需要"
                + "、".join(f"{item}×{amount}" for item, amount in cost.items())
                + "。"
            )
            groups[("先找出卡关原因，再核对精英阶段和材料。", summary)] = ((1, 2),)
    for level in range(3):
        facts = ["能天使的两个模组分支不能叠加。", "解锁要求精英2等级60并完成对应分支的任务。"]
        for code, module in data["modules"].items():
            effects = module["effects"]
            facts.append(code + " " + effects[0] + (effects[level] if level else ""))
        groups[tuple(facts)] = ((1, 3), (1, 4), (2, 3), (2, 4))
    return groups


def _dump(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _reject_constant(_):
    raise ValueError


def _parse(raw):
    return json.loads(raw, object_pairs_hook=_unique, parse_constant=_reject_constant)


def make_preview(facts: list[str], tone: str) -> str:
    """Return the exact UTF-8 body to show before consent. Credentials stay out."""
    if type(tone) is not str or tone not in _TONES:
        raise ValueError("请选择温和、直接或提问式。")
    if (
        type(facts) is not list
        or not 1 <= len(facts) <= 7
        or any(type(x) is not str or len(x) > 300 for x in facts)
    ):
        raise ValueError(_UNAPPROVED)
    try:
        before = _approved().get(tuple(facts))
    except (ValueError, OSError):
        raise ValueError(_UNAPPROVED) from None
    if before is None:
        raise ValueError(_UNAPPROVED)
    lesson = {
        "tone": tone,
        "facts": {f"F{i}": sentence for i, sentence in enumerate(facts, 1)},
        "before": [[f"F{a}", f"F{b}"] for a, b in before],
        "questions": _QUESTIONS,
    }
    return _dump(
        {
            "model": MODEL,
            "stream": False,
            "max_tokens": 256,
            "tool_choice": "none",
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": _INSTRUCTION},
                {"role": "user", "content": _dump(lesson)},
            ],
        }
    )


def _read_preview(preview):
    try:
        if type(preview) is not str or len(preview) > _LIMIT:
            raise ValueError
        lesson = _parse(_parse(preview)["messages"][1]["content"])
        canonical = make_preview(list(lesson["facts"].values()), lesson["tone"])
        if canonical != preview:
            raise ValueError
        return lesson
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, RecursionError):
        raise ValueError("发送前校验未通过，请重新生成并确认预览。") from None


def _render(raw, lesson):
    """Only local strings may reach the UI. Ignore transport metadata."""
    try:
        envelope = _parse(raw.decode("utf-8"))
        choices = envelope["choices"]
        if type(choices) is not list or len(choices) != 1:
            raise ValueError
        if set(envelope) - {
            "choices",
            "id",
            "object",
            "created",
            "model",
            "usage",
            "system_fingerprint",
            "service_tier",
        }:
            raise ValueError
        choice = choices[0]
        message = choice["message"]
        if set(choice) - {"index", "message", "finish_reason", "logprobs"}:
            raise ValueError
        if choice["finish_reason"] != "stop" or message["role"] != "assistant":
            raise ValueError
        if set(message) - {"role", "content", "reasoning_content", "tool_calls"}:
            raise ValueError
        if message.get("tool_calls") is not None or message.get("reasoning_content") not in (None, ""):
            raise ValueError
        content = message["content"]
        if type(content) is not str or not 1 <= len(content) <= 1024:
            raise ValueError
        result = _parse(content)
        if type(result) is not dict or set(result) != {"order", "tone", "follow_up"}:
            raise ValueError
        ids, facts = result["order"], lesson["facts"]
        if type(ids) is not list or len(ids) != len(facts) or set(ids) != set(facts):
            raise ValueError
        if any(ids.index(a) >= ids.index(b) for a, b in lesson["before"]):
            raise ValueError
        if result["tone"] != lesson["tone"]:
            raise ValueError
        question = _QUESTIONS[result["follow_up"]]
        lines = [facts[code] for code in ids]
        if question:
            lines.insert(0 if lesson["tone"] == "提问式" else len(lines), question)
        return "\n".join(lines)
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        raise RuntimeError(_INVALID) from None


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _post(body, key, deadline):
    conn = http.client.HTTPSConnection(
        HOST, 443, timeout=_remaining(deadline), context=ssl.create_default_context()
    )
    conn.set_debuglevel(0)
    conn.auto_open = False
    try:
        conn.connect()
        # DNS/TLS may return late. Never start a POST after the deadline.
        conn.sock.settimeout(_remaining(deadline))
        conn.request(
            "POST",
            PATH,
            body=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {key}",
            },
        )
        conn.sock.settimeout(_remaining(deadline))
        with conn.getresponse() as response:
            if response.status != 200:
                return None, {
                    401: "DeepSeek 密钥校验失败，请核对会话密钥。",
                    402: "DeepSeek 账户余额不足，请使用本地回答。",
                    429: "DeepSeek 当前限流，请使用本地回答。",
                }.get(response.status, "DeepSeek 未成功响应，不跟随跳转或重试。")
            if response.headers.get_content_type() != "application/json":
                return None, _INVALID
            data = response.read(_LIMIT + 1)
            if len(data) > _LIMIT:
                return None, _INVALID
            return data, ""
    finally:
        conn.close()


def request(preview: str, key: str) -> str:
    """Perform one caller-approved POST. No environment reads, retries or key storage."""
    lesson = _read_preview(preview)
    if type(key) is not str or not re.fullmatch(r"[!-~]{1,512}", key):
        raise ValueError("请先提供有效的 DeepSeek API 密钥。")
    deadline = time.monotonic() + _TIMEOUT
    replies = Queue(maxsize=1)

    def exchange():
        try:
            replies.put(_post(preview.encode("utf-8"), key, deadline))
        except TimeoutError:
            replies.put((None, _TIMED_OUT))
        except (OSError, http.client.HTTPException, UnicodeError, ValueError, RuntimeError):
            # Do not propagate endpoint response bodies, request headers or key data.
            replies.put((None, _NETWORK))

    try:
        threading.Thread(target=exchange, daemon=True, name="deepseek-order").start()
        raw, error = replies.get(timeout=_remaining(deadline))
        _remaining(deadline)
    except (Empty, TimeoutError):
        raise RuntimeError(_TIMED_OUT) from None
    except RuntimeError:
        raise RuntimeError(_NETWORK) from None
    if error:
        raise RuntimeError(error)
    return _render(raw, lesson)
