"""Publisher-only, offline creation of a signed local knowledge package."""

from __future__ import annotations

import argparse
import getpass
import hashlib
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key

from battle_coach.teaching import packs


def sign(source: Path, destination: Path, key: Ed25519PrivateKey) -> str:
    if not isinstance(key, Ed25519PrivateKey):
        raise TypeError("需要 Ed25519 私钥。")
    data = packs._read(source, packs.LIMIT)
    version = packs.validate(source)
    if packs._read(source, packs.LIMIT) != data:
        raise ValueError("签名前资料发生变化，请重新核对。")
    message = packs.HEADER + hashlib.sha256(data).digest() + data
    encoded = message + key.sign(message)
    packs._verify(encoded, key.public_key())
    with destination.open("xb") as stream:
        stream.write(encoded)
    return version


def main():
    parser = argparse.ArgumentParser(description="签署经过人工核对的国服副官资料")
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--key", type=Path, required=True, help="加密的 Ed25519 PEM 私钥"
    )
    args = parser.parse_args()
    try:
        pem = packs._read(args.key, 16384)
        key = load_pem_private_key(pem, password=getpass.getpass("私钥口令 ").encode())
        print(sign(args.source, args.destination, key))
    except (TypeError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
