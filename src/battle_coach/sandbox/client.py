"""One bounded message per OS-confined interpreter. Never run the worker directly."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

from battle_coach.teaching import RULES_DIR

WORKER = RULES_DIR / "worker.py"
LIMIT = 65536


def packet(obj):
    data = json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    if len(data) > LIMIT:
        raise ValueError("本次教学内容过长")
    return len(data).to_bytes(4, "big") + data


def _mac(payload):
    python = str(Path(sys.executable).resolve())
    result = subprocess.run(
        [python, "-I", "-B", "-S", str(WORKER)],
        input=payload,
        capture_output=True,
        check=False,
        env={"LC_CTYPE": "UTF-8"},
        cwd="/",
        timeout=2,
        close_fds=True,
    )
    if result.returncode:
        raise RuntimeError("规则沙箱启动或隔离自检失败")
    return result.stdout


def transact(question, context, pack=None):
    req = {
        "id": uuid.uuid4().hex,
        "op": "answer",
        "q": question,
        "context": context,
        "pack": pack,
    }
    return _exchange(req)


def _exchange(req):
    payload = packet(req)
    if sys.platform == "darwin":
        raw = _mac(payload)
    elif sys.platform == "win32":
        from .windows import run_worker

        raw = run_worker(WORKER, payload, 1.0)
    else:
        raise RuntimeError("此平台没有可用的规则沙箱")
    if not 4 < len(raw) <= LIMIT + 4 or int.from_bytes(raw[:4], "big") != len(raw) - 4:
        raise RuntimeError("无效的规则响应")
    msg = json.loads(raw[4:])
    if (
        msg.get("id") != req["id"]
        or not msg.get("ok")
        or msg.get("digest") != hashlib.sha256(payload).hexdigest()
    ):
        raise RuntimeError("沙箱未返回可核对的本轮结果")
    ans = msg["result"]
    if req["op"] == "compare":
        if (
            not isinstance(ans, dict)
            or set(ans) != set("上下左右")
            or not all(
                isinstance(points, list)
                and len(points) <= 77
                and all(
                    isinstance(x, list)
                    and len(x) == 2
                    and all(type(v) is int for v in x)
                    and 1 <= x[0] <= 7
                    and 1 <= x[1] <= 11
                    for x in points
                )
                for points in ans.values()
            )
        ):
            raise RuntimeError("范围结果不匹配")
        return ans
    if (
        set(ans) != {"status", "sources", "facts", "text"}
        or ans["status"] not in ("ok", "conflict", "missing", "unsupported")
        or not isinstance(ans["text"], str)
        or not all(
            isinstance(ans[k], list) and all(isinstance(x, str) for x in ans[k])
            for k in ("sources", "facts")
        )
    ):
        raise RuntimeError("讲解数据格式不符")
    return ans


def compare(stage, row, col, direction, operator, elite):
    if direction not in ("上", "下", "左", "右"):
        raise ValueError("未知方向")
    return _exchange(
        {
            "id": uuid.uuid4().hex,
            "op": "compare",
            "args": [stage, row, col, operator, elite],
        }
    )
