# 副官 v0.1 技术架构

[仓库首页](../README.md) · [启动环境](install.md) · [知识范围](knowledge.md)

本文面向接手桌面端的开发者，描述 v0.1.0 已实现的调用路径。**桌面主进程持有用户授权，受限子进程计算本地答案，云端只能对经过审核的句组提出排序建议。** 断开网络仍可练习两张地图。Windows 原生隔离、采集和游戏内表现仍待实机验证。

## 1. 运行时与信任边界

入口 [`__main__.py`](../src/battle_coach/__main__.py) 调用 [`main_window.main()`](../src/battle_coach/desktop/main_window.py)。Qt 主线程持有控件和会话，耗时任务通过 `QThreadPool` 等后台机制返回结果。规则计算每次启动一个新解释器。桌面程序不对外开放 HTTP 服务。

```mermaid
flowchart LR
    FILE["PNG / JPEG"] --> OCR
    WIN["用户选定的 Windows 窗口"] --> OCR
    subgraph HOST["桌面进程 · Python 3.12 + PySide6"]
        OCR["ObservationPanel 与本地 OCR"] -->|"候选与证据"| UI["MainWindow / Session"]
        MAP["BoardPanel"] -->|"确认后的格位和方向"| UI
        VOICE["语音控制器"] -->|"可编辑的转写"| UI
        DB[("档案与笔记")] <--> UI
        PACK["验签后的资料快照"] --> UI
        UI -->|"提问与上下文"| IPC["sandbox/client.py"]
        MAP -->|"比较四向覆盖"| IPC
        UI -->|"公开句组与语气"| GATE["model_gateway.py"]
        GATE -->|"本地重组原句"| UI
        UI -->|"本地原答或提醒"| VOICE
    end
    VOICE <--> ASR["离线转写子进程"]
    VOICE --> TTS["本机朗读进程"]
    IPC <-->|"长度帧 JSON"| WORKER["一次性受限进程 · worker.py + lessons.py"]
    GATE -->|"预览并逐次确认后发送"| API["DeepSeek"]
    API -->|"受约束的编号与选项"| GATE
```

箭头表示数据流。采集端只读用户选定窗口，程序没有向游戏回送点击、按键或技能操作的路径。沙箱只约束规则工作进程，Qt、图像解码、语音、SQLite、资料验证和 HTTPS 客户端都在该隔离范围之外。操作系统、基础解释器、安装目录和内置资料属于信任前提。

| 维护入口 | 职责和约束 |
| --- | --- |
| [main_window.py](../src/battle_coach/desktop/main_window.py)、[session.py](../src/battle_coach/teaching/session.py) | 组装状态、授予或撤回本轮输出资格、控制提醒及联网次数。无模型自动决策循环。 |
| [capture.py](../src/battle_coach/perception/capture.py)、[observation_panel.py](../src/battle_coach/desktop/observation_panel.py)、[vision.py](../src/battle_coach/perception/vision.py) | 选窗或读取文件，调度 RapidOCR / ONNX 推理并提取字段。见[识别契约与标定](vision.md)。 |
| [tactical_map.py](../src/battle_coach/desktop/tactical_map.py)、[lessons.py](../src/battle_coach/teaching/lessons.py) | 地图控件显示地形与覆盖，固定规则处理技能、选敌、培养、预算和复盘。事实来自[内置资料](../src/battle_coach/teaching/knowledge.json)或经验证的同结构更新。 |
| [player_library.py](../src/battle_coach/desktop/player_library.py)、[preferences.py](../src/battle_coach/desktop/preferences.py)、[packs.py](../src/battle_coach/teaching/packs.py) | 管理本人确认的档案、教师偏好及外部资料版本。私有笔记只在本地显示。 |
| [speech.py](../src/battle_coach/speech.py)、[model_gateway.py](../src/battle_coach/model_gateway.py) | [按键转写和系统朗读](speech.md)独立于[可选网络补充](gateway.md)。两者均不可用时仍可文字提问。 |

## 2. 一次问答如何完成

以普通 1-7、克洛丝、第三行第二列朝右为例。玩家选格并指定方向后可看到覆盖预览，只有确认标记后，这个位置才进入“为什么没打到？”的问答上下文。

1. `BoardPanel._start` 请求四个朝向的覆盖，`_confirm` 向主窗提交干员、行、列和朝向。地图使用从 1 开始的行列，左上角为原点。改变方向时原确认失效。
2. `MainWindow.ask` 使旧轮次失效，复制当前上下文。若选了对照方向，快捷问题附加“改朝…”条件。文字、按键转写和快捷问题共用这个入口。
3. `sandbox.client.transact` 将问题与资料快照交给规则进程。`lessons.answer` 根据问题中的名称、条件和关键词选择分支，`_board` 使用 `coverage` 判断射程差异。仅凭射程无法认定漏怪或失败原因。
4. `MainWindow.received` 核对轮次，再呈现状态和本地原答。复盘可附加最近五条临时记录，私人笔记按干员在本地追加。朗读使用规则原文，云端补充在通过校验后另行追加。
5. 在“偏好与资料”启用联网只使请求具备资格。用户还需预览这一次的正文并确认。取消、超时、模型返回非法内容时保留本地结果。

### 一轮问答的时序

```mermaid
sequenceDiagram
    actor P as 玩家
    participant UI as 主窗
    participant R as 规则进程
    participant G as 本机网关
    participant L as DeepSeek
    P->>UI: 提交问题与已确认的格位
    UI->>R: 问题、上下文与版本快照
    R-->>UI: 原答、状态、出处、候选句
    alt 轮次已失效
        UI-->>UI: 丢弃返回值
    else 当前轮次有效
        UI-->>P: 先展示本地回答
        opt 允许联网且玩家点云端补充
            UI->>G: 匹配审核句组
            G-->>UI: 生成请求预览
            UI-->>P: 展示正文与费用提示
            opt 确认且轮次、额度仍有效
                P->>UI: 仅发送这一次
                UI->>G: 提交同一份预览
                G->>L: 公开教学句和固定指令
                L-->>G: 排序编号与选项
                G-->>UI: 核验后重排原句，失败时返回错误
                UI-->>P: 仅有效结果追加显示，保留本地答案
            end
        end
    end
```

### 规则进程协议

对照 [client.py](../src/battle_coach/sandbox/client.py) 和 [worker.py](../src/battle_coach/teaching/worker.py) 修改两端。每个进程只处理一次请求。标准输入输出均使用 **4 字节无符号大端长度 + UTF-8 JSON**，单向正文最多 65,536 字节。不要把诊断日志写进响应管道。

| 操作 | 请求内容，另含 `id` 和 `op` | 结果 |
| --- | --- | --- |
| `answer` | `q`、`context`、`pack`。内置版本传 `null`，外部版本传已核验对象。 | `status`、`text`、`sources`、`facts`。后两项为字符串列表。 |
| `compare` | `args = [stage, row, col, operator, elite]`。调用方先检查所选方向，工作进程一次计算四向。 | 以上、下、左、右为键，每个值最多 77 个整数坐标对，行 1–7、列 1–11。 |
| `probe` | 无业务字段，供隔离测试使用。 | 仅返回响应信封，不走普通问答结果解析。 |

`answer.context` 仅允许 `operator`、`stage`、`roster`、`depth`、`event`、`history`、`budget`、`board`。原图、录音、私密笔记、模型密钥和任意脚本均无协议字段。提问和预算仍可能含私人输入，请勿记录原始报文。

父进程校验帧长度、`id`、`ok`、对完整请求帧计算的 SHA-256 摘要及业务结果结构。摘要用于匹配本轮请求，不能证明规则文件或资料的发布身份。当前信封没有独立的规则版本回执，界面版本来自主进程持有的资料。

| 结果 | 主窗行为 |
| --- | --- |
| `ok` | 显示本地讲解及可查依据。 |
| `missing` / `conflict` / `unsupported` | 分别提示补充条件、纠正前提、超出资料范围。保留规则返回的说明。 |
| 受限进程启动失败、超时或响应未通过校验 | 停止本次个性化计算，给出当前干员的 PRTS 入口。地图计算失败时不显示新覆盖。禁止回退到主进程直接执行同一请求。 |

### 操作系统与模型各自能做什么

- **Windows** 使用 [windows.py](../src/battle_coach/sandbox/windows.py) 建立 AppContainer、只读运行副本和 Job。配置上限为一个活动进程、256 MiB 提交内存，恢复执行后最多 1 秒。创建容器、准备副本和清理时间另计。详见[原生验证与已知边界](win-sandbox.md)。
- **macOS** 先加载可信规则及内置资料，再初始化 Seatbelt 并自检文件读取和本地绑定受阻，通过后才读请求。CPU 限额 1 秒，父进程等待上限 2 秒。其他操作系统由 `_exchange` 拒绝。
- **DeepSeek** 只接收经本机白名单匹配的公开句组、语气和固定指令。响应允许 `order`、`tone`、`follow_up` 三个字段。本机验证编号全集、前后依赖与选项后取回原句。模型不能新增技能描述、执行计算、读取档案或调用工具。使用外部资料包或多图回放时，主窗禁止云端补充。

## 3. 并发、撤回与状态寿命

| 范围 | 失效条件 | 设计意图 |
| --- | --- | --- |
| 画面 `ObservationPanel._epoch` | 停止、跳转或刷新使旧识别任务失效。OCR 同时保留一个在途任务和最新一个待办任务。 | 防止慢帧覆盖当前画面。实时每 500 毫秒轮询，连续两次识别签名相同且阶段已知才发布，过期结果丢弃。 |
| 地图 `BoardPanel._generation` | 改选格位、更换干员或清除标记使旧覆盖失效。只改朝向时撤回确认，复用同一格的四向结果。 | 仅将匹配当前代次且仍有选格的计算结果画到地图。 |
| 输出 `Session.turn` | 新问题、变更阶段、编辑输入、打断等递增轮次。关闭窗口或轮次不匹配时丢弃返回。 | 转写、问答与云端补充共享过期检查。撤回展示不能撤销已发出的网络请求。 |
| 本局 `Session.reset` | 切换来源、重选关卡或结束本局会重置历史、标记、提醒时间与联网额度。 | 每轮最多一次云端授权，每次会话最多十次，授权时计数。该限制不能代替账号侧费用控制。 |

识别签名包含阶段、关卡、姓名、详情字段与站位候选。实时无新帧达到 1.5 秒会停采，已稳定但缺少新 OCR 结果时会撤下建议。单图和回放不套用实时双帧门槛。关卡须手动确认，固定视角标定接口默认未接入主窗，未知站位应留空。

`Session.enter` 只为已选关卡的战前、暂停、结算产生固定提示。同阶段连续进入不重复提示，离开再进入时按阶段冷却 30 秒。回放按素材时间，其他模式用单调时钟。阶段历史最多 64 项，观察记录最多 32 项。回放保留临时记录，问答名单为空，禁止打开正式档案和保存笔记。

## 4. 持久化与版本

数据根目录由 Qt `AppLocalDataLocation` 决定，测试可以向 `MainWindow(folder)` 注入独立目录。

| 文件 | 内容与写入规则 |
| --- | --- |
| `library.sqlite3` | `profiles` 以姓名为主键，存档案 JSON、字段来源和修订值。`notes` 按编号存类型、干员、内容、提示开关、时间及修订值。SQLite 开启 `secure_delete`，未提供应用层加密。只有勾选提示的最新对应干员笔记会进入本地提示。 |
| `preferences.json` | 持久化教师和语音等偏好。联网开关与密钥只存当前进程，环境变量需显式导入。 |
| `packs/` | 保存按摘要命名的资料和版本指针。外部包需受信任的 Ed25519 公钥，默认未部署。启动、切换来源或关卡时重新读取已验证快照。详见[更新与回退](packs.md)。 |

外部包只能更新既有结构，不能任意增加干员、技能条目或修改地图地形。当前 `compare` 使用内置规则和基础资料，`answer` 可使用外部快照。将来若允许修改射程或地形，必须先统一两条路径的版本传递和一致性校验。

## 5. 变更时从哪里开始

| 变更 | 同步检查 | 相关测试 |
| --- | --- | --- |
| 新增干员、技能、术语或模组 | 核对来源与适用版本，调整内置结构、规则分派、档案校验和识别名单。公开句组须单独复核模板及内置摘要。 | [规则](../tests/test_lessons.py) · [问答题库](../tests/test_acceptance_content.py) · [档案](../tests/test_library.py) · [网关](../tests/test_gateway.py) |
| 新增关卡或玩法 | 同步主窗关卡选择、地形与坐标限额、识别与拒判、阶段提醒和教学例题。当前没有运行时玩法插件加载器。 | [地图](../tests/test_board.py) · [识别](../tests/test_vision.py) · [采样与回放](../tests/test_observation.py) |
| 变更协议或隔离策略 | 同步请求两端、受限解释器依赖清单、字节上限与错误处理。保留过期、伪造响应和失败关闭用例。 | [会话与协议](../tests/test_session.py) · [Windows 原生隔离](../tests/test_win_sandbox.py) · [资料包](../tests/test_packs.py) |
| 调整交互或个人设置 | 核对打断后迟到结果、隐私字段、私有笔记、授权取消、回放隔离和本地降级。 | [主窗](../tests/test_app.py) · [语音](../tests/test_speech.py) · [偏好](../tests/test_preferences.py) |

测试入口是仓库根目录下的 `uv run --locked python -m pytest -q -rs`。记录跳过原因，分开统计模拟连接、原生平台测试和游戏对局。题库回归只能说明已覆盖断言，教学效果还需独立评价，见[题库方法与局限](content-acceptance.md)。
