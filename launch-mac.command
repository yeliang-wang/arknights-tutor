#!/bin/bash
set -eu

cd -P -- "$(/usr/bin/dirname "$0")"
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1
if [[ ! -x .venv/bin/python ]]; then
    printf '%s\n' '缺少本项目的 Python 环境。请在项目目录中运行以下命令后重试。' \
        'uv sync --locked --python 3.12 --managed-python' '详见 docs/install.md。' >&2
    exit 1
fi
exec .venv/bin/python -m arknights_tutor
