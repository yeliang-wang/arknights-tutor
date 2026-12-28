"""Entry point for the sandbox client only. Nothing from stdin is interpreted as code."""

import hashlib
import json
import sys
from pathlib import Path


def check_mac():
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (1, 1))
    import ctypes as c
    import socket

    lib = c.CDLL("/usr/lib/libsandbox.dylib")
    lib.sandbox_init.argtypes = [c.c_char_p, c.c_uint64, c.POINTER(c.c_char_p)]
    lib.sandbox_init.restype = c.c_int
    error = c.c_char_p()
    if lib.sandbox_init(
        b"(version 1)(deny default)(allow sysctl-read)", 0, c.byref(error)
    ):
        raise RuntimeError("Seatbelt initialization failed")
    # Preflight with a non-sensitive system file and a local-only socket.
    try:
        with open("/etc/hosts", "rb"):
            raise RuntimeError("Read not blocked")
    except PermissionError:
        pass
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            raise RuntimeError("Bind not blocked")
    except PermissionError:
        pass


def run():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lessons

    if sys.platform == "darwin":
        check_mac()
    head = sys.stdin.buffer.read(4)
    size = int.from_bytes(head, "big")
    if not 0 < size <= 65536:
        raise ValueError()
    raw = sys.stdin.buffer.read(size)
    if len(raw) != size:
        raise ValueError()
    msg = json.loads(raw)
    out = {
        "id": msg["id"],
        "ok": True,
        "digest": hashlib.sha256(head + raw).hexdigest(),
    }
    if msg["op"] == "answer" and set(msg) == {"id", "op", "q", "context", "pack"}:
        ctx = msg["context"]
        if not set(ctx) <= {
            "operator",
            "stage",
            "roster",
            "depth",
            "event",
            "history",
            "budget",
            "board",
        }:
            raise ValueError()
        if msg["pack"] is not None:
            data = msg["pack"]
            lessons._check_shape(data, lessons._BUILTIN)
            lessons._DATA = data
            lessons._OPS = data["operators"]
            lessons._MODULES = data["modules"]
            lessons._MAPS = data["stages"]
        out["result"] = lessons.answer(msg["q"], ctx)
    elif msg["op"] == "compare" and set(msg) == {"id", "op", "args"}:
        stage, row, col, who, elite = msg["args"]
        if stage not in lessons.STAGES or who not in lessons.OPERATORS:
            raise ValueError()
        out["result"] = {
            d: lessons.coverage(stage, row, col, d, who, elite) for d in "上下左右"
        }
    elif msg["op"] != "probe" or set(msg) != {"id", "op"}:
        raise ValueError()
    response = json.dumps(out, ensure_ascii=False).encode()
    if len(response) > 65536:
        raise ValueError()
    sys.stdout.buffer.write(len(response).to_bytes(4, "big") + response)


if __name__ == "__main__":
    run()
