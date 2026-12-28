"""Windows 11 x64: one LPAC, one job, one framed request. No unsandboxed fallback."""

from __future__ import annotations

import ctypes as c
import math
import os
import shutil
import sys
import tempfile
import time
import uuid
import zipfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

from battle_coach.teaching import RULES_DIR as _RULES

P, D, W, Z, S = c.c_void_p, c.c_uint32, c.c_uint16, c.c_size_t, c.c_wchar_p
ref = c.byref
_MAX = 65540
_MEMORY = 256 * 1024 * 1024
_JOB_LIMITS = (
    0x0008 | 0x0100 | 0x0200 | 0x2000
)  # active, process/job memory, kill on close
_CREATE = (
    0x00000004 | 0x400 | 0x80000 | 0x08000000
)  # suspended, Unicode, extended, no window


class _SecurityAttributes(c.Structure):
    _fields_ = [("length", D), ("descriptor", P), ("inherit", D)]


class _Capabilities(c.Structure):
    _fields_ = [("sid", P), ("caps", P), ("count", D), ("reserved", D)]


class _Startup(c.Structure):
    # STARTUPINFOEXW, including all reserved fields.
    _fields_ = [
        ("cb", D),
        ("reserved", P),
        ("desktop", P),
        ("title", P),
        ("position_size_count_fill", D * 7),
        ("flags", D),
        ("show", W),
        ("reserved_size", W),
        ("reserved_ptr", P),
        ("stdin", P),
        ("stdout", P),
        ("stderr", P),
        ("attributes", P),
    ]


class _Process(c.Structure):
    _fields_ = [("process", P), ("thread", P), ("pid", D), ("tid", D)]


class _JobLimits(c.Structure):
    _fields_ = [
        ("times", c.c_int64 * 2),
        ("flags", D),
        ("min_ws", Z),
        ("max_ws", Z),
        ("active", D),
        ("affinity", Z),
        ("priority", D),
        ("scheduling", D),
        ("io", c.c_uint64 * 6),
        ("process_memory", Z),
        ("job_memory", Z),
        ("peak_process", Z),
        ("peak_job", Z),
    ]


class _Win:
    """Use explicit Windows ABI widths even for handles returned by functions."""

    def __init__(self):
        def bind(library, entries):
            dll = c.WinDLL(library, use_last_error=True, winmode=0x800)  # System32 only
            for name, result, *args in entries:
                fn = getattr(dll, name)
                fn.restype, fn.argtypes = result, args
                setattr(self, name, fn)

        bind(
            "userenv.dll",
            [
                ("CreateAppContainerProfile", D, S, S, S, P, D, P),
                ("DeleteAppContainerProfile", D, S),
            ],
        )
        bind(
            "advapi32.dll",
            [
                ("OpenProcessToken", D, P, D, P),
                ("GetTokenInformation", D, P, D, P, D, P),
                ("EqualSid", D, P, P),
                ("FreeSid", P, P),
                ("ConvertSidToStringSidW", D, P, P),
                ("ConvertStringSecurityDescriptorToSecurityDescriptorW", D, S, D, P, P),
            ],
        )
        bind(
            "kernel32.dll",
            [
                ("LocalFree", P, P),
                ("CloseHandle", D, P),
                ("GetCurrentProcess", P),
                ("GetWindowsDirectoryW", D, P, D),
                ("GetDriveTypeW", D, S),
                ("GetVolumeInformationW", D, S, P, D, P, P, P, P, D),
                ("CreateDirectoryW", D, S, P),
                ("CreateJobObjectW", P, P, S),
                ("SetInformationJobObject", D, P, D, P, D),
                ("QueryInformationJobObject", D, P, D, P, D, P),
                ("IsProcessInJob", D, P, P, P),
                ("InitializeProcThreadAttributeList", D, P, D, D, P),
                ("UpdateProcThreadAttribute", D, P, D, Z, P, Z, P, P),
                ("DeleteProcThreadAttributeList", None, P),
                ("CreateProcessW", D, S, P, P, P, D, D, P, S, P, P),
                ("ResumeThread", D, P),
                ("TerminateProcess", D, P, D),
                ("WaitForSingleObject", D, P, D),
                ("GetExitCodeProcess", D, P, P),
                ("CreatePipe", D, P, P, P, D),
                ("SetHandleInformation", D, P, D, D),
                ("GetNamedPipeInfo", D, P, P, P, P, P),
                ("PeekNamedPipe", D, P, P, D, P, P, P),
                ("WriteFile", D, P, P, D, P, P),
                ("ReadFile", D, P, P, D, P, P),
            ],
        )


def _ok(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


def _frame(data: bytes) -> bytes:
    if (
        type(data) is not bytes
        or not 4 < len(data) <= _MAX
        or int.from_bytes(data[:4], "big") != len(data) - 4
    ):
        raise ValueError("规则通信帧长度不合法")
    return data


def _token_info(api, token, kind):
    size = D()
    api.GetTokenInformation(token, kind, None, 0, ref(size))
    if not 4 <= size.value <= 65536:
        raise RuntimeError("无法读取受限令牌")
    buf = c.create_string_buffer(size.value)
    _ok(api.GetTokenInformation(token, kind, buf, len(buf), ref(size)))
    return buf


@contextmanager
def _token(api, process):
    token = P()
    _ok(api.OpenProcessToken(process, 8, ref(token)))  # TOKEN_QUERY
    try:
        yield token
    finally:
        api.CloseHandle(token)


def _sid_text(api, sid):
    text = P()
    _ok(api.ConvertSidToStringSidW(sid, ref(text)))
    try:
        return c.wstring_at(text)
    finally:
        api.LocalFree(text)


@contextmanager
def _profile(api):
    name = "ArknightsTutor.Rules." + uuid.uuid4().hex
    sid = P()
    hr = api.CreateAppContainerProfile(name, name, name, None, 0, ref(sid))
    if hr != 0:
        raise RuntimeError(f"创建独立 AppContainer 失败 0x{hr:08X}")
    try:
        if not sid.value:
            raise RuntimeError("缺少 AppContainer SID")
        yield sid.value
    finally:
        api.FreeSid(sid)
        hr = api.DeleteAppContainerProfile(name)
        if hr != 0:
            raise RuntimeError(f"清理独立 AppContainer 失败 0x{hr:08X}")


def _sddl(user, package):
    # Protected DACL. Child files inherit read/execute only for this unique package.
    return f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{user})(A;OICI;FRFX;;;{package})"


@contextmanager
def _directory(api, sid):
    parent = Path(tempfile.gettempdir()).resolve(strict=True)
    flags = D()
    if api.GetDriveTypeW(parent.anchor) != 3:
        raise RuntimeError("沙箱需要本机固定磁盘")
    _ok(
        api.GetVolumeInformationW(
            parent.anchor, None, 0, None, None, ref(flags), None, 0
        )
    )
    if not flags.value & 8:  # FILE_PERSISTENT_ACLS
        raise RuntimeError("沙箱临时卷不支持 ACL")
    folder = parent / ("TutorRules-" + uuid.uuid4().hex)
    with _token(api, api.GetCurrentProcess()) as token:
        user = _token_info(api, token, 1)  # TokenUser
        descriptor = _sddl(
            _sid_text(api, P.from_buffer(user).value), _sid_text(api, sid)
        )
    sd = P()
    _ok(
        api.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            descriptor, 1, ref(sd), None
        )
    )
    try:
        attrs = _SecurityAttributes(c.sizeof(_SecurityAttributes), sd.value, 0)
        _ok(api.CreateDirectoryW(str(folder), ref(attrs)))
    finally:
        api.LocalFree(sd)
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


def _regular(folder: Path, name: str) -> Path:
    src = folder / name
    if (
        src.is_symlink()
        or not src.is_file()
        or src.resolve(strict=True).parent != folder
    ):
        raise RuntimeError(f"缺少可信运行文件 {name}")
    return src


def _stage(folder: Path, base: Path, rules: Path):
    """Copy files, never hardlink or modify ACLs on the installation or user directories."""
    for name in ("worker.py", "lessons.py", "knowledge.json"):
        shutil.copyfile(_regular(rules, name), folder / name)
    for name in ("python.exe", "python312.dll"):
        shutil.copyfile(_regular(base, name), folder / name)
    for name in (
        "python3.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
        "libcrypto-3.dll",
        "_hashlib.pyd",
        "_sha2.pyd",
        "_sha3.pyd",
        "_blake2.pyd",
        "_json.pyd",
        "_struct.pyd",
        "_bz2.pyd",
        "unicodedata.pyd",
        "math.pyd",
        "_random.pyd",
    ):
        for origin in (base, base / "DLLs"):
            if (origin / name).exists():
                shutil.copyfile(_regular(origin, name), folder / name)
                break
    lib = base / "Lib"
    if lib.resolve(strict=True) != lib:
        raise RuntimeError("标准库路径异常")
    with zipfile.ZipFile(folder / "python312.zip", "x", zipfile.ZIP_STORED) as archive:
        for src in lib.glob("*.py"):
            if src.stem in sys.stdlib_module_names:
                archive.write(_regular(lib, src.name), src.name)
        for package in (
            "collections",
            "encodings",
            "importlib",
            "json",
            "re",
            "urllib",
        ):
            origin = lib / package
            if origin.resolve(strict=True) != origin:
                raise RuntimeError("标准库包路径异常")
            for src in origin.glob("*.py"):
                archive.write(_regular(origin, src.name), f"{package}/{src.name}")
    (folder / "python312._pth").write_text("python312.zip\n.\n", encoding="ascii")


def _limits():
    limits = _JobLimits()
    limits.flags = _JOB_LIMITS
    limits.active = 1
    limits.process_memory = limits.job_memory = _MEMORY
    return limits


def _create_job(api, stack):
    job = _ok(api.CreateJobObjectW(None, None))
    stack.callback(api.CloseHandle, job)
    limits = _limits()
    _ok(api.SetInformationJobObject(job, 9, ref(limits), c.sizeof(limits)))
    readback = _JobLimits()
    _ok(api.QueryInformationJobObject(job, 9, ref(readback), c.sizeof(readback), None))
    if (
        readback.flags != _JOB_LIMITS
        or readback.active != 1
        or readback.process_memory != _MEMORY
        or readback.job_memory != _MEMORY
    ):
        raise RuntimeError("Job 限额校验失败")
    return job


def _verify(api, child, job, sid):
    assigned = D()
    _ok(api.IsProcessInJob(child.process, job, ref(assigned)))
    if not assigned.value:
        raise RuntimeError("规则进程未绑定指定 Job")
    with _token(api, child.process) as token:
        isolated = _token_info(api, token, 29)  # TokenIsAppContainer
        caps = _token_info(api, token, 30)  # TokenCapabilities: TOKEN_GROUPS.GroupCount
        identity = _token_info(api, token, 31)  # TokenAppContainerSid
        actual = P.from_buffer(identity).value
        if (
            D.from_buffer(isolated).value != 1
            or D.from_buffer(caps).value != 0
            or not actual
            or not api.EqualSid(actual, sid)
        ):
            raise RuntimeError("AppContainer 身份或能力校验失败")


def _attributes(sid, job, stdin, stdout):
    # Windows SDK WinBase.h, ProcThreadAttributeValue(input=True).
    return {
        0x20002: (P * 2)(stdin, stdout),  # HANDLE_LIST
        0x20009: _Capabilities(sid, None, 0, 0),  # SECURITY_CAPABILITIES
        0x2000D: (P * 1)(job),  # JOB_LIST, assigned atomically at creation
        0x2000E: D(1),  # CHILD_PROCESS_RESTRICTED
        0x2000F: D(1),  # ALL_APPLICATION_PACKAGES_OPT_OUT (LPAC)
    }


def _spawn(api, folder, sid, job, stdin, stdout):
    values = _attributes(sid, job, stdin, stdout)
    needed = Z()
    api.InitializeProcThreadAttributeList(None, len(values), 0, ref(needed))
    if not 0 < needed.value <= 65536:
        raise RuntimeError("无法分配进程约束")
    attrs = c.create_string_buffer(needed.value)
    _ok(api.InitializeProcThreadAttributeList(attrs, len(values), 0, ref(needed)))
    try:
        for key, value in values.items():
            _ok(
                api.UpdateProcThreadAttribute(
                    attrs, 0, key, ref(value), c.sizeof(value), None, None
                )
            )
        startup = _Startup()
        startup.cb, startup.flags = c.sizeof(startup), 0x100  # STARTF_USESTDHANDLES
        startup.stdin, startup.stdout, startup.stderr = stdin, stdout, stdout
        startup.attributes = c.addressof(attrs)
        child = _Process()
        system = c.create_unicode_buffer(32768)
        if not 0 < api.GetWindowsDirectoryW(system, len(system)) < len(system):
            raise RuntimeError("无法确定 Windows 目录")
        env = c.create_unicode_buffer(f"SystemRoot={system.value}\0")
        command = c.create_unicode_buffer("python.exe -I -B -S worker.py")
        _ok(
            api.CreateProcessW(
                str(folder / "python.exe"),
                command,
                None,
                None,
                1,
                _CREATE,
                env,
                str(folder),
                ref(startup),
                ref(child),
            )
        )
        return child
    finally:
        api.DeleteProcThreadAttributeList(attrs)


def _pipe(api, reader_stack, writer_stack):
    read, write = P(), P()
    _ok(api.CreatePipe(ref(read), ref(write), None, 128 * 1024))
    reader_stack.callback(api.CloseHandle, read.value)
    writer_stack.callback(api.CloseHandle, write.value)
    # CreatePipe only promises a suggested size. Check the inbound quota before
    # writing a complete frame to a suspended process. The server is the reader.
    capacity = D()
    _ok(api.GetNamedPipeInfo(read, None, None, ref(capacity), None))
    if capacity.value <= _MAX:
        raise RuntimeError("规则管道容量不足")
    return read.value, write.value


def _collect(api, child, output, deadline):
    # Keep our copy of the output writer open. Peek never needs to rely on EOF.
    # There is only one reader and no competing operation on its handle.
    available = D()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("规则计算超时")
        state = api.WaitForSingleObject(
            child.process, min(5, math.ceil(remaining * 1000))
        )
        if state not in (0, 258):  # WAIT_OBJECT_0, WAIT_TIMEOUT
            raise RuntimeError("无法确认规则进程状态")
        _ok(api.PeekNamedPipe(output, None, 0, None, ref(available), None))
        if available.value > _MAX:
            raise ValueError("规则响应超过上限")
        if state == 0:
            break
    if time.monotonic() > deadline:
        raise TimeoutError("规则计算超时")
    code = D()
    _ok(api.GetExitCodeProcess(child.process, ref(code)))
    if code.value or available.value < 5:
        raise RuntimeError(f"受限规则进程失败 0x{code.value:08X}")
    response = c.create_string_buffer(available.value)
    count = D()
    _ok(api.ReadFile(output, response, len(response), ref(count), None))
    if count.value != len(response):
        raise ValueError("规则响应不完整")
    return _frame(response.raw)


def _exchange(api, folder, sid, payload, timeout):
    with ExitStack() as stack, ExitStack() as sender:
        job = _create_job(api, stack)
        stdin, send = _pipe(api, stack, sender)
        output, stdout = _pipe(api, stack, stack)
        for handle in (stdin, stdout):
            _ok(api.SetHandleInformation(handle, 1, 1))
        child = _spawn(api, folder, sid, job, stdin, stdout)
        stack.callback(api.CloseHandle, child.process)
        stack.callback(api.CloseHandle, child.thread)
        try:
            for handle in (stdin, stdout):
                _ok(api.SetHandleInformation(handle, 1, 0))
            _verify(api, child, job, sid)
            written = D()
            _ok(api.WriteFile(send, payload, len(payload), ref(written), None))
            if written.value != len(payload):
                raise RuntimeError("规则请求未完整送达")
            sender.close()
            deadline = time.monotonic() + timeout
            if api.ResumeThread(child.thread) != 1:
                raise RuntimeError("规则进程挂起状态异常")
            return _collect(api, child, output, deadline)
        finally:
            if api.WaitForSingleObject(child.process, 0) != 0:
                api.TerminateProcess(child.process, 1)
                if api.WaitForSingleObject(child.process, 2000) != 0:
                    raise RuntimeError("未确认规则进程已终止")


def run_worker(worker: Path, payload: bytes, timeout: float) -> bytes:
    """Launch only this package's fixed worker. Timeout starts at ResumeThread."""
    _frame(payload)
    if (
        not isinstance(timeout, (float, int))
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise ValueError("规则计算超时参数无效")
    if (
        os.name != "nt"
        or sys.platform != "win32"
        or c.sizeof(P) != 8
        or sys.version_info[:2] != (3, 12)
    ):
        raise RuntimeError("需要 Windows 64 位 Python 3.12 规则沙箱")
    if worker.absolute() != _RULES / "worker.py":
        raise ValueError("规则入口不在程序目录")
    api = _Win()
    with _profile(api) as sid, _directory(api, sid) as folder:
        _stage(folder, Path(sys.base_prefix).resolve(strict=True), _RULES)
        return _exchange(api, folder, sid, payload, min(timeout, 1.0))
