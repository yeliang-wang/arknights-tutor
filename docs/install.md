# 副官 · 从源码安装与启动

[文档目录](README.md) · [操作手册](user-guide.md) · [技术架构](architecture.md) · [故障排查](troubleshooting.md)

请将完整项目放在自己的可写本地目录，确认其中有 `pyproject.toml`、`uv.lock`、`src/battle_coach/` 和启动脚本。以下命令都在这个目录里执行。首次安装需要联网获取 Python 3.12 和依赖。日常启动直接调用项目里的 `.venv`，无需重新同步依赖、设置模型密钥或启动游戏。

## 旧源码升级

首次使用 `src/battle_coach/` 布局时，请在项目根目录重新运行对应的安装命令，更新 Python 的模块搜索路径。如果此前自定义了启动命令，改为 `python -m battle_coach`。安装脚本、双击入口与已保存的个人数据路径保持不变。默认语音模型仍放在根目录的 `.models/`。只有自行部署过资料签名公钥的维护者需要按[资料包说明](packs.md)重新核对并部署公钥。

## Windows 11 x64

1. 在项目目录打开 PowerShell，执行 `uv --version`。若找不到 uv，可按 [uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/#winget) 运行 `winget install --id=astral-sh.uv -e`，然后重新打开 PowerShell。
2. 运行下面的安装命令。默认只准备本地项目环境并检查关键组件，不主动下载语音识别模型，不创建快捷方式。
3. 安装成功后双击项目里的 **launch-windows.cmd**。启动时出现的控制台用于显示错误信息，请从副官主窗退出。

```powershell
.\install-windows.ps1
```

需要中文按键语音输入时可加 `-WithSpeech`，需要在当前用户桌面创建“副官”快捷方式时可加 `-DesktopShortcut`。两个选项可以单独使用，也可以一起使用。

```powershell
.\install-windows.ps1 -WithSpeech -DesktopShortcut
```

安装脚本会保留同名快捷方式。项目移动后，请在新位置重新安装，并检查原快捷方式的目标路径。脚本不会改动系统执行策略、自动授权麦克风、访问游戏窗口或发送游戏指令。

如果本机策略不允许运行 PowerShell 脚本，可在组织允许的终端中依次执行以下标准命令。若组织限制安装开发工具，请遵循本机管理要求。

```powershell
uv sync --locked --python 3.12 --managed-python
.\.venv\Scripts\python.exe -m battle_coach
```

Windows 规则计算依赖独立 AppContainer 和 Job。安装依赖成功后，还需进行[原生沙箱验证](win-sandbox.md)。若启动或自检失败，不要给用户目录增加权限。请记录错误，点「出处」查看资料入口。本次个性化计算会停用。

## macOS

已安装项目环境时，直接在 Finder 双击 **launch-mac.command**。使用新源码目录时，先检查 `uv --version`。若尚未安装 uv，可按 [uv 官方说明](https://docs.astral.sh/uv/getting-started/installation/#homebrew) 使用已有 Homebrew 安装 `brew install uv`，再执行以下命令。

```bash
uv sync --locked --python 3.12 --managed-python
./launch-mac.command
```

如果 ZIP 解压丢失了脚本执行位，可从终端运行 `/bin/bash ./launch-mac.command`。底层入口是 `.venv/bin/python -m battle_coach`。macOS 主要用于本地离线教学和截图回放，Windows 实机采集另行验证。

## 首次启动后

看到「战术地图」和「本局教学」后，保留默认的克洛丝，点「带哪个技能？」。若回答提到「二连射」和自动触发，说明该次本地问答能够返回。若出现「受限计算不可用」，请先看[故障排查](troubleshooting.md)。这个检查不涉及游戏、选窗、语音或联网。

## 可选语音与更新

- 依赖锁内包括语音运行库。中文语音输入另需约 82 MB 的本地识别模型。Windows 可使用安装选项，macOS 可单独运行 `.venv/bin/python tools/speech_model.py`。离线复制、文件摘要、显式镜像和无声检测见[本地中文语音](speech.md)。朗读使用本机中文语音，文字输入不依赖该模型。
- 更新或迁移前按[备份说明](privacy.md)保留本机档案。更换项目路径时按锁文件重建虚拟环境，另行保留可选的 `.models/`。更新同一项目时先关闭副官，再运行对应的安装命令。[uv 的锁定同步](https://docs.astral.sh/uv/concepts/projects/sync/) 会按锁文件调整项目环境。请勿把其他项目依赖或私人文件存入 `.venv`。如果锁文件与项目不一致，请核对两者是否来自同一份源码。
- 卸载时先在界面中按需清除私人档案和学习记录。关闭程序后，可自行移除该项目的环境、选装模型和快捷方式。复制或删除项目目录前请检查个人文件。用户单独指定的外部模型目录和系统工具需自行管理。
