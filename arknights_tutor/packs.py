"""Local signed knowledge, with a single atomic current/previous pointer."""

from __future__ import annotations

import hashlib
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from . import lessons

PUBLISHER = Path(__file__).resolve().with_name("publisher.pem")
LIMIT = 32 * 1024
HEADER = b"arknights-tutor/cn/knowledge/1\x00"
_MAX_PACK = len(HEADER) + 32 + LIMIT + 64
_BUILTIN = lessons._BUILTIN["version"]
_WRITER = Lock()


def _read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("需要普通文件，不能使用目录或链接。")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("文件为空或过大，原始资料上限为 32 KiB。")
    return data


def _key() -> Ed25519PublicKey:
    try:
        key = load_pem_public_key(_read(PUBLISHER, 4096))
        if not isinstance(key, Ed25519PublicKey):
            raise TypeError("资料发布公钥类型不符。")
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise ValueError("未部署有效的资料发布公钥，仅使用内置资料。") from exc
    return key


def _version(text: str) -> tuple[int, ...]:
    if not re.fullmatch(r"cn-(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", text):
        raise ValueError("需要 cn-主版本.次版本.修订号 格式的资料。")
    return tuple(map(int, text[3:].split(".")))


def validate(path: Path) -> str:
    """Publisher-side preflight and local structural check after verification."""
    _read(path, LIMIT)
    version = lessons.validate_knowledge(path)
    if _version(version) <= _version(_BUILTIN):
        raise ValueError("资料版本必须高于内置版本。")
    return version


def _verify(encoded: bytes, key: Ed25519PublicKey) -> bytes:
    if not len(HEADER) + 96 < len(encoded) <= _MAX_PACK or not encoded.startswith(
        HEADER
    ):
        raise ValueError("资料包格式或大小不符合要求。")
    message, signature = encoded[:-64], encoded[-64:]
    try:
        key.verify(signature, message)
    except InvalidSignature as exc:
        raise ValueError("资料签名验证失败。") from exc
    digest, data = message[len(HEADER) : len(HEADER) + 32], message[len(HEADER) + 32 :]
    if hashlib.sha256(data).digest() != digest:
        raise ValueError("资料摘要不一致。")
    return data


@contextmanager
def _staged(folder, payload):
    with NamedTemporaryFile(dir=folder, prefix=".pending-", delete=False) as stream:
        path = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            path.unlink(missing_ok=True)
            raise
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def _writer(folder):
    """Serialize concurrent installers, including separate app instances."""
    with _WRITER:
        folder.mkdir(parents=True, exist_ok=True)
        lock = folder / ".update.lock"
        if lock.is_symlink() or folder.is_symlink() or folder.is_junction():
            raise ValueError("资料目录或锁文件不能是链接。")
        with lock.open("a+b") as stream:
            stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX)
            # Closing the handle releases the OS lock even after an exception.
            yield


@dataclass(frozen=True)
class _Item:
    digest: str = "-"
    version: str = _BUILTIN
    path: Path | None = None
    data: bytes | None = None


class Packs:
    """Use a dedicated user data directory. Never trust a key from that directory."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.notice = ""
        self._state = self.folder / "active"

    def _publish(self, current: _Item, previous: _Item = _Item()):
        payload = f"{current.digest}\n{previous.digest}\n".encode("ascii")
        with _staged(self.folder, payload) as staged:
            os.replace(staged, self._state)

    def _item(self, digest: str, key: Ed25519PublicKey) -> _Item:
        if digest == "-":
            return _Item()
        data = _verify(_read(self.folder / (digest + ".aktpack"), _MAX_PACK), key)
        path = self.folder / (digest + ".json")
        if hashlib.sha256(data).hexdigest() != digest or _read(path, LIMIT) != data:
            raise ValueError("本地资料与签名记录不符。")
        return _Item(digest, validate(path), path, data)

    def _select(self, key: Ed25519PublicKey) -> tuple[_Item, str]:
        self.notice = ""
        if not self._state.exists():
            return _Item(), "-"
        try:
            raw = _read(self._state, 130)
            if not re.fullmatch(rb"(?:-|[0-9a-f]{64})\n(?:-|[0-9a-f]{64})\n", raw):
                raise ValueError("资料指针格式无效。")
            current, previous = raw.decode("ascii").splitlines()
            if current == previous == "-":
                return _Item(), "-"
            if current == "-" or previous == current:
                raise ValueError("资料指针无效。")
            try:
                return self._item(current, key), previous
            except (OSError, ValueError):
                fallback = self._item(previous, key)
                self.notice = f"当前资料校验失败，已回退到 {fallback.version}。"
                return fallback, "-"
        except (OSError, ValueError):
            self.notice = "无法确认资料版本，已恢复内置资料。"
            return _Item(), "-"

    def _current(self):
        self.notice = ""
        if not self._state.exists():
            return _Item()
        try:
            key = _key()
        except ValueError as exc:
            self.notice = str(exc)
            return _Item()
        return self._select(key)[0]

    def active(self) -> Path | None:
        """Reverify the selected raw JSON, returning None for built-in knowledge."""
        return self._current().path

    def verified_bytes(self) -> bytes | None:
        """Prefer this for worker requests. Pin the verified bytes for one session."""
        return self._current().data

    def install(self, path: Path) -> str:
        key = _key()
        package = _read(Path(path), _MAX_PACK)
        data = _verify(package, key)
        digest = hashlib.sha256(data).hexdigest()
        with _writer(self.folder), _staged(self.folder, data) as staged:
            version = validate(staged)
            current, _ = self._select(key)
            if _version(version) <= _version(current.version):
                raise ValueError("请安装比当前版本更新的资料，降级请使用回退。")
            with _staged(self.folder, package) as signed:
                os.replace(signed, self.folder / (digest + ".aktpack"))
            os.replace(staged, self.folder / (digest + ".json"))
            candidate = self._item(digest, key)
            self._publish(candidate, current)
            self.notice = ""
            return candidate.version

    def rollback(self) -> str:
        key = _key()
        with _writer(self.folder):
            current, previous = self._select(key)
            if self.notice:
                # A failed current slot already selected the verified fallback.
                self._publish(current)
                return current.version
            if not current.path:
                raise ValueError("当前使用内置资料，没有更早版本。")
            fallback = self._item(previous, key)
            if _version(fallback.version) >= _version(current.version):
                raise ValueError("上一版资料标识不符合回退要求。")
            self._publish(fallback)
            return fallback.version
