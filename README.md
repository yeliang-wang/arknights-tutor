# 副官 · Arknights Tutor

**为什么克洛丝换个方向，就打不到路口的敌人了？** 在副官的战术地图上选一个格子，试两个朝向，看看哪几格从射程里消失了。你也可以拿一张截图问问题，或用自己的干员名单规划培养顺序。

中文桌面教学助手 · **v0.1.0 源码预览** · Windows 11 x64 目标平台 · Python 3.12 / PySide6 · 非官方个人试用项目

[安装](docs/install.md) · [玩家手册](docs/user-guide.md) · [常见故障](docs/troubleshooting.md) · [隐私](docs/privacy.md) · [技术架构](docs/architecture.md) · [文档目录](docs/README.md)

![副官桌面界面。左侧显示普通主线 1-7 的部署预案，右侧解释克洛丝二连射的触发条件](docs/assets/lesson-v0.1.png)

*图为开发环境中的本地练习，未连接游戏。地图上的数字是建议顺序。*

## 在 Windows 上开始

准备已安装 [uv](docs/install.md) 的 Windows 11 x64 电脑。用有仓库读取权限的账号从 **Code → Download ZIP** 下载并完整解压，或用 Git 克隆。在含有 `uv.lock` 的项目根目录打开 PowerShell。

```powershell
.\install-windows.ps1
.\launch-windows.cmd
```

首次安装联网下载依赖。以后双击 **launch-windows.cmd** 即可。主窗出现「战术地图」和「本局教学」后，先保持静音和离线。**不需要游戏账号、麦克风或 API 密钥。** 还没有独立 EXE 安装包，Windows 实机和真实游戏端到端测试待做。

## 试一堂课

1. 选 **普通 1-7 暴君** 和 **克洛丝**。点「带哪个技能？」再点「出处」，核对自动触发的条件。
2. 点地图 **第 3 行第 2 列** 的高台，朝右，对照朝左，点「确认标记」。
3. 问「为什么没打到？」。按精英 0 示范，**第 4 行第 3 列** 的路口朝右时在范围内，朝左时移出范围。覆盖路口还要结合敌人是否可选来判断实际攻击。

看不到差异时，先核对行列、精英阶段和标记。下一步可以[导入自己的干员与回放](docs/user-guide.md)，或试试[普通 1-4 的对照练习](docs/knowledge.md)。

## v0.1 可以教什么

| 想做的事 | 当前范围 | 需要你确认 |
| --- | --- | --- |
| 看懂技能、比较培养成本 | [12 名干员、19 个技能](docs/knowledge.md)，单次精英化，能天使两条模组分支 | 实际练度、材料和客户端版本 |
| 规划与复盘 | 普通 1-4、1-7，建议部署顺序、射程对照、阶段记录 | 实际站位、朝向与战况。不会从一张结算图猜测败因 |
| 读画面、听提醒 | [单图与多图回放](docs/vision.md)，战前、暂停、结算提醒，[本地中文语音](docs/speech.md) | Windows 选窗待实测。仅在已确认适用规则允许且获授权时使用 |
| 调整老师 | 本机设置称呼、语气和深度，可选 [DeepSeek 补充](docs/gateway.md) | 每次发送前预览公开教学句，可能计费，真实云端效果待验证 |

副官只提供教学。不会点击、放技能、读取游戏进程内存或修改游戏数据。当前未覆盖全干员、活动、挑战、集成战略和卫戍协议。遇到识别错误请先停止当前观察，核对证据后再决定是否保存。

## 源码导航

应用代码集中在 [src/battle_coach](src/battle_coach)，安装后的启动命令保留为 `arknights-tutor`。从早期源码切换过来时，先重新执行安装脚本或 `uv sync --locked`，让本地环境指向新的源码目录。

| 模块 | 负责内容 |
| --- | --- |
| [desktop](src/battle_coach/desktop) | 主窗口、战术地图、截图回放面板、玩家档案和偏好 |
| [teaching](src/battle_coach/teaching) | 讲解规则、知识资料与更新、单局状态和规则工作进程 |
| [perception](src/battle_coach/perception) | 读取授权窗口、本地文字识别和场景判断 |
| [sandbox](src/battle_coach/sandbox) | 受限进程通信、Windows 隔离和资源上限 |
| [speech.py](src/battle_coach/speech.py) · [model_gateway.py](src/battle_coach/model_gateway.py) | 本地语音输入与朗读、可选模型请求与响应校验 |

## 参与维护

- [架构与接口](docs/architecture.md) · [开发和变更检查](CONTRIBUTING.md) · [Windows 验收计划](docs/windows-e2e.md)
- [资料出处](docs/knowledge.md) · [教学题回归](docs/content-acceptance.md) · [版本记录](CHANGELOG.md) · [同类项目调研](docs/references.md)
- [反馈问题](.github/ISSUE_TEMPLATE/bug_report.md) · [报告敏感问题](SECURITY.md)

《明日方舟》及相关内容归各自权利人所有。本项目与游戏官方无隶属或授权关系。
