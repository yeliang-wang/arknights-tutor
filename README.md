# arknights-tutor · 副官

一款中文《明日方舟》桌面教学助手。只读教学，所有操作由玩家完成。个人试用开发版 0.1.0，非官方项目。

目前开发目标为国服普通 1-4 和 1-7、12 名干员。优先验证 macOS 离线规则与截图回放，Windows 11 真实游戏验收和奈涼教学试用另行进行。

- [知识来源与适用范围](docs/knowledge.md)
- [本地中文语音](docs/speech.md)
- [画面识别](docs/vision.md)
- [模型网关](docs/gateway.md)
- [资料更新](docs/packs.md)
- [Windows 规则沙箱](docs/win-sandbox.md)

测试使用 Python 3.12 和 uv。运行 `uv sync --locked` 后执行 `uv run --locked python -m pytest -q`。
