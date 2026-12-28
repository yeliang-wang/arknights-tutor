"""Portable ABI, policy and failure-injection tests. Native checks require Windows."""

import ctypes as c
import json
import os
import sys
import zipfile
from pathlib import Path

import pytest

from battle_coach.sandbox import windows as box


def frame(body=b"{}"):
    return len(body).to_bytes(4, "big") + body


def test_x64_layout_and_launch_policy():
    assert c.sizeof(box._Startup) == 112
    assert box._Startup.attributes.offset == 104
    assert c.sizeof(box._JobLimits) == 144
    assert box._JobLimits.process_memory.offset == 112
    limits = box._limits()
    assert limits.active == 1 and limits.flags == 0x2308
    assert limits.process_memory == limits.job_memory == 256 * 1024**2
    assert box._CREATE & 0x80004 == 0x80004
    attrs = box._attributes(7, 8, 9, 10)
    assert list(attrs[0x20002]) == [9, 10]
    assert list(attrs[0x2000D]) == [8]
    assert attrs[0x20009].sid == 7 and attrs[0x20009].count == 0
    assert attrs[0x20009].caps is None
    assert attrs[0x2000E].value == attrs[0x2000F].value == 1
    assert box._sddl("owner", "package") == (
        "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;owner)(A;OICI;FRFX;;;package)"
    )


def test_frame_validated_before_process_creation():
    valid = frame(bytes(65536))
    assert box._frame(valid) == valid
    for invalid in (
        b"",
        b"{}",
        frame(b""),
        valid[:-1],
        frame() + frame(),
        frame(bytes(65537)),
        bytearray(valid),
    ):
        with pytest.raises(ValueError):
            box.run_worker(Path("worker.py"), invalid, 1)
    for timeout in (0, float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            box.run_worker(Path("worker.py"), valid, timeout)


@pytest.mark.skipif(os.name == "nt", reason="Non-Windows fail-closed behavior")
def test_no_ordinary_subprocess_fallback():
    with pytest.raises(RuntimeError, match="Windows"):
        box.run_worker(Path("worker.py"), frame(), 1)


def test_runtime_is_a_copy_not_a_shared_install(tmp_path):
    base, rules, stage = [tmp_path / name for name in ("base", "rules", "stage")]
    for parent in (base, rules, stage):
        parent.mkdir()
    for name in ("python.exe", "python312.dll", "unrelated.dll"):
        (base / name).write_bytes(b"fixture")
    for name in (
        "worker.py",
        "lessons.py",
        "knowledge.json",
        "profile.db",
        "speech.py",
        ".env",
    ):
        (rules / name).write_bytes(b"fixture")
    lib = base / "Lib"
    for pkg in (
        "collections",
        "encodings",
        "importlib",
        "json",
        "re",
        "urllib",
        "site-packages",
    ):
        (lib / pkg).mkdir(parents=True)
        (lib / pkg / "__init__.py").write_bytes(b"# example")
    (lib / "private.py").write_bytes(b"# unrelated")
    (lib / "pathlib.py").write_bytes(b"# stdlib")
    box._stage(stage, base.resolve(), rules.resolve())
    assert {path.name for path in stage.iterdir()} == {
        "python.exe",
        "python312.dll",
        "worker.py",
        "lessons.py",
        "knowledge.json",
        "python312.zip",
        "python312._pth",
    }
    assert not (rules / "worker.py").samefile(stage / "worker.py")
    assert (stage / "python312._pth").read_text().splitlines() == ["python312.zip", "."]
    with zipfile.ZipFile(stage / "python312.zip") as archive:
        assert "pathlib.py" in archive.namelist()
        assert "private.py" not in archive.namelist()
        assert not any("site-packages" in name for name in archive.namelist())


class FakeAPI:
    """Mimic just the Win32 calls exercised by the exchange and its checks."""

    def __init__(self, failure):
        self.failure = failure
        self.events = []
        self.response = frame()
        self.exited = False

    def CreateJobObjectW(self, *_):
        return 11

    def SetInformationJobObject(self, job, kind, data, size):
        assert job == 11 and kind == 9 and data._obj.active == 1
        return 1

    def QueryInformationJobObject(self, job, kind, data, size, result):
        limits = box._limits()
        if self.failure == "limits":
            limits.active = 2
        c.memmove(data, c.byref(limits), size)
        return 1

    def SetHandleInformation(self, handle, mask, flags):
        assert handle in (20, 23)
        return 1

    def IsProcessInJob(self, process, job, assigned):
        assigned._obj.value = self.failure != "job"
        return 1

    def OpenProcessToken(self, process, rights, token):
        token._obj.value = 30
        return 1

    def GetTokenInformation(self, token, kind, buf, capacity, size):
        size._obj.value = 8
        if not buf:
            return 0
        c.c_uint64.from_buffer(buf).value = {
            29: int(self.failure != "identity"),
            30: int(self.failure == "capability"),
            31: 777 if self.failure != "sid" else 555,
        }[kind]
        return 1

    def EqualSid(self, child_sid, expected):
        self.events.append("identity")
        return child_sid == expected

    def WriteFile(self, handle, data, size, written, extra):
        assert handle == 21 and data == frame()
        self.events.append("write")
        written._obj.value = size
        return 1

    def ResumeThread(self, handle):
        self.events.append("resume")
        self.exited = self.failure not in ("overflow", "timeout")
        return 1

    def WaitForSingleObject(self, process, ms):
        return 0 if self.exited else 258

    def PeekNamedPipe(self, handle, *_):
        assert handle == 22
        _[-2]._obj.value = 65541 if self.failure == "overflow" else len(self.response)
        return 1

    def GetExitCodeProcess(self, handle, code):
        code._obj.value = int(self.failure == "exit")
        return 1

    def ReadFile(self, handle, target, size, read, extra):
        target.raw = self.response
        read._obj.value = size
        self.events.append("read")
        return 1

    def TerminateProcess(self, process, code):
        self.exited = True
        self.events.append("terminate")
        return 1

    def CloseHandle(self, handle):
        self.events.append(handle)
        return 1


@pytest.mark.parametrize(
    "failure",
    [
        "limits",
        "job",
        "identity",
        "capability",
        "sid",
        "timeout",
        "exit",
        "overflow",
        None,
    ],
)
def test_verify_before_resume_and_discard_failures(monkeypatch, failure):
    api = FakeAPI(failure)
    pipes = iter([(20, 21), (22, 23)])
    monkeypatch.setattr(box, "_pipe", lambda *args: next(pipes))
    monkeypatch.setattr(box, "_spawn", lambda *args: box._Process(100, 101, 1, 2))
    if failure is None:
        assert box._exchange(api, None, 777, frame(), 1) == frame()
        assert (
            api.events.index("identity")
            < api.events.index("write")
            < api.events.index("resume")
        )
        assert "read" in api.events
    else:
        with pytest.raises((ValueError, RuntimeError, TimeoutError)):
            box._exchange(api, None, 777, frame(), 0.001 if failure == "timeout" else 1)
        assert "read" not in api.events
        if failure not in ("exit", "overflow", "timeout"):
            assert "write" not in api.events and "resume" not in api.events
        if failure not in ("limits", "exit"):
            assert "terminate" in api.events
    assert api.events[-1] == 11


@pytest.mark.skipif(
    os.name != "nt", reason="Requires native Windows AppContainer and Job APIs"
)
def test_windows_real_worker():
    from battle_coach.sandbox.client import packet

    response = box.run_worker(
        box._RULES / "worker.py", packet({"op": "probe", "id": "abc"}), 1
    )
    result = json.loads(response[4:])
    assert result["id"] == "abc" and result["ok"] is True


@pytest.mark.skipif(os.name != "nt", reason="Requires native Windows filesystem ACLs")
def test_windows_readonly_runtime_and_env(monkeypatch):
    monkeypatch.setenv("TUTOR_PRIVATE_SENTINEL", "host-only")
    api = box._Win()
    with box._profile(api) as sid, box._directory(api, sid) as folder:
        box._stage(folder, Path(sys.base_prefix).resolve(), box._RULES)
        # Fixed, local test fixture in a fresh copy. Never replace project files.
        (folder / "worker.py").write_text(
            """import os, sys
assert 'TUTOR_PRIVATE_SENTINEL' not in os.environ
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
assert open('knowledge.json','rb').read(1)
for path in ('knowledge.json', 'test-create.tmp'):
    try:
        with open(path, 'ab'):
            raise AssertionError('unexpected write permission')
    except PermissionError:
        pass
sys.stdout.buffer.write(sys.stdin.buffer.read())
""",
            encoding="utf-8",
        )
        maximum = frame(bytes(65536))
        assert box._exchange(api, folder, sid, maximum, 1) == maximum
    assert not folder.exists()


def test_spawn_forwards_only_required_environment_and_pipes(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "dummy-never-forward")
    seen = []

    class StartupAPI:
        def InitializeProcThreadAttributeList(self, buffer, count, flags, needed):
            assert count == 5
            needed._obj.value = 1024
            return int(buffer is not None)

        def UpdateProcThreadAttribute(self, attrs, flags, key, addr, size, *_):
            seen.append(key)
            return 1

        def GetWindowsDirectoryW(self, buf, size):
            buf.value = r"C:\Windows"
            return len(buf.value)

        def CreateProcessW(
            self, exe, command, sa1, sa2, inherit, flags, env, cwd, info, child
        ):
            assert exe == str(tmp_path / "python.exe")
            assert cwd == str(tmp_path)
            assert command.value == "python.exe -I -B -S worker.py"
            assert env[:] == "SystemRoot=C:\\Windows\0\0"
            assert flags == 0x08080404 and inherit == 1
            assert info._obj.stdin == 20
            assert info._obj.stdout == info._obj.stderr == 23
            child._obj.process = 100
            return 1

        def DeleteProcThreadAttributeList(self, attrs):
            seen.append("released")

    child = box._spawn(StartupAPI(), tmp_path, 777, 11, 20, 23)
    assert seen == [0x20002, 0x20009, 0x2000D, 0x2000E, 0x2000F, "released"]
    assert child.process == 100
