# 维护副官 v0.1

[项目首页](README.md) · [模块与协议](docs/architecture.md) · [安全报告](SECURITY.md)

## 准备开发环境

使用仓库根目录、uv 和 Python 3.12。首次同步需要可用的软件源。Windows 安装与平台前提见[安装说明](docs/install.md)。

```sh
uv sync --locked --python 3.12 --managed-python
uv run --locked python -m battle_coach
```

第二条命令启动主窗。只改 Markdown 时无需启动程序、授权麦克风、连接云端或读取任何游戏窗口。不要将虚拟环境从另一条路径直接复制过来，移动后按锁文件重建。

## 源码与工具

[应用包](src/battle_coach)采用 Python 的 `src/` 布局。新增功能按职责放到[对应模块](README.md#源码导航)，通过 `battle_coach` 导入。测试在 [tests](tests) 中，模型安装、探测和资料签名等维护工具在 [tools](tools) 中。仓库根目录保留启动脚本和构建配置。

[规则工作进程](src/battle_coach/teaching/worker.py)在独立解释器中运行。Windows 只复制 `worker.py`、`lessons.py` 和 `knowledge.json` 三个业务文件，不要让该路径依赖桌面界面、网络客户端或完整应用包。

## 按改动选择检查

下表中的命令在项目根目录运行。完整测试包含平台专用用例，需看跳过原因。使用模拟连接的网关测试不需要真实密钥。

| 修改范围 | 建议检查 |
| --- | --- |
| 教学规则和材料 | `uv run --locked python -m pytest -q tests/test_lessons.py tests/test_acceptance_content.py` |
| 档案、偏好、资料更新 | `uv run --locked python -m pytest -q tests/test_library.py tests/test_preferences.py tests/test_packs.py` |
| 采集、地图与回放 | `uv run --locked python -m pytest -q tests/test_vision.py tests/test_board.py tests/test_observation.py` |
| 会话、授权和取消 | `uv run --locked python -m pytest -q tests/test_session.py tests/test_app.py tests/test_gateway.py tests/test_speech.py` |
| 原生运行环境 | `uv run --locked python -m pytest -q -rs tests/test_win_sandbox.py tests/test_launchers.py` |
| 代码风格及全套回归 | `uv run --locked ruff check --isolated .` 与 `uv run --locked python -m pytest -q -rs` |
| 文档 | 检查相对路径、图片、目录入口、界面标签、代码块和适用版本。暂存后运行 `git diff --cached --check` 并在 GitHub 预览 Mermaid |

## 提交前复核

- **改事实**　记录资料页面、修订号、适用服和前提。修改 [knowledge.json](src/battle_coach/teaching/knowledge.json) 时同步检查结构校验、计算、识别名单、档案、地图和网关。先复核公开句组，再考虑改变内置摘要。更新包的验签不能替代内容审阅。
- **改行为**　给出最小复现、修复前后差别和回归用例。保留错误前提、证据不足、打断、取消、超时和回放隔离的测试。不要为通过已知题改变题库期望，事实变更应保留修订理由及前后对照。
- **改文档**　首页只保留上手和能力范围。用户动作写进[手册](docs/user-guide.md)，输入输出和失败处理写进[架构](docs/architecture.md)，专项细节只维护一处。在[目录](docs/README.md)提供入口。
- **保护本地内容**　用自制、最小、可分享的样例。核对 `git diff --cached --stat` 和具体内容，不提交密钥、私钥、聊天记录、真实玩家截图、模型权重或数据库。预览图应来自空档案、无账号的副官自身窗口。

提交说明记录改动动机、影响范围、已执行和未执行的检查。行为变化同步更新[版本记录](CHANGELOG.md)。若改动能影响用户数据，说明备份和恢复路径。真实客户端表现单列到[Windows 计划](docs/windows-e2e.md)，仅提交代码或文档不会产生发布包。
