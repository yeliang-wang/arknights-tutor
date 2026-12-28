"""Explicit, checksum-pinned installer. The desktop app never imports this script."""

import argparse
import hashlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from battle_coach.speech import MODEL_FILES, MODEL_NAME, check_model, model_dir

REVISION = "63ddc3cd0f2810b68289a7b3876e62ef5d53d6df"


def download(url: str, destination: Path, size: int, digest: str):
    h = hashlib.sha256()
    total = 0
    with urlopen(url, timeout=90) as response, destination.open("xb") as out:
        while block := response.read(256 * 1024):
            total += len(block)
            if total > size:
                raise ValueError("下载文件超出预期大小")
            h.update(block)
            out.write(block)
    if total != size or h.hexdigest() != digest:
        raise ValueError(f"{destination.name} 长度或 SHA-256 不符，已拒绝安装")


def main():
    parser = argparse.ArgumentParser(description="下载或离线校验副官的中文语音识别模型")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--mirror", action="store_true", help="明确改用 hf-mirror.com 镜像下载"
    )
    group.add_argument("--check", action="store_true", help="仅校验本地文件，不联网")
    args = parser.parse_args()
    directory = model_dir()
    if check_model(directory):
        print(f"校验通过  {directory}")
        return
    if args.check:
        raise SystemExit(f"模型缺失或 SHA-256 校验失败  {directory}")
    host = "hf-mirror.com" if args.mirror else "huggingface.co"
    base = f"https://{host}/csukuangfj/{MODEL_NAME}/resolve/{REVISION}"
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        for name, (size, digest) in MODEL_FILES.items():
            print(f"从 {host} 下载并校验 {name}（{size:,} 字节）", flush=True)
            download(f"{base}/{name}", Path(temp) / name, size, digest)
        for name in MODEL_FILES:
            (Path(temp) / name).replace(directory / name)
    print(f"安装完成  {directory}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(f"安装失败，请检查网络或离线部署。{error}") from None
