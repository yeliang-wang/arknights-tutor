# 本地画面识别与选窗

[文档目录](README.md) · [操作手册](user-guide.md) · [技术架构](architecture.md) · [故障排查](troubleshooting.md)

## 可用边界

`vision.recognize(path)` 按内容解码单帧 PNG 或 JPEG，接受中文路径。
`vision.recognize_frame(frame)` 读取内存中的 OpenCV BGR 数组。两者返回同一结构。
推理使用随 RapidOCR 安装的本地 ONNX 模型。首次调用包含加载耗时，应在后台执行。
输入不写盘，不分析文件名，不从预案、上张截图或玩家档案补空白。

| 键 | 解释 |
| --- | --- |
| scene | 菜单、干员详情、战前、战斗、暂停、结算或未知。名单归菜单，编队与关卡标题页归战前，部署中的技能面板归战斗 |
| stage | 仅支持 1-4、1-7。未见、矛盾和超范围时为空串。关卡名可以生成编号候选，难度需要另行确认 |
| names | 当前帧明确读到的样例名单内姓名，去重。仅有“阿米娅”时保留原文，职业未确认 |
| fields | 唯一详情姓名 name，精英阶段 elite，等级 level，携带技能 skill，技能等级 rank，专精 mastery，模组分支 module 与模组等级 module_level。数字以字符串传递 |
| evidence | 命中的可见文字、分数、识别框中心在整帧宽高中的百分比及缺项提示 |
| board | 默认为空字典。已标定且通过比对时才返回 operator、row、col、direction 候选 |

识别分数用于初筛，尚未用独立样本校准。场景和姓名门槛为 0.78，单字姓名 0.94，培养字段 0.85。只收带标签的完整字段，未见的键省略。明确“未解锁”或“未装备”才保留对应状态。仅有技能图标、单独数字或分支浏览页时请自行核对。结果须人工复核，不能直接覆盖档案。暂停按钮本身不足以认定暂停。过小、竖屏、过宽等不支持的画面拒判。解码上限为 1600 万像素。

## 选窗与失效

实时观察默认关闭。主窗在用户点击「实时选窗」后先询问是否已核实适用规则和授权，取消后不会打开选择器。Windows 端由界面线程调用
`capture.pick_window(parent)`。取消返回 `None`，成功返回带 `title` 的会话。
使用 Win32 枚举可见窗口，再在 Qt 对话框中明确选择唯一句柄。微软的[系统选择器](https://learn.microsoft.com/en-us/windows/apps/develop/media-authoring-processing/screen-capture)也提供显示器选项，因此此处仅向 [Windows Graphics Capture](https://learn.microsoft.com/en-us/windows/win32/api/windows.graphics.capture.interop/nf-windows-graphics-capture-interop-igraphicscaptureiteminterop-createforwindow) 的 [Python 绑定](https://pypi.org/project/windows-capture/2.0.1/) 传入选中窗口的 HWND。排除桌面、任务栏、最小化窗口与本进程窗口。保留系统默认的采集边框。没有桌面截取、同名窗口匹配或自动改选。

- 每 500 毫秒调用 `read()`，有新帧时取走最新一帧，否则返回 `None`。不得重复提交旧帧作为新证据。
- 句柄、所属进程、类名、标题、可见状态变化，切至所选窗口和副官以外的应用，或 1.5 秒无新帧时，读取抛出 `RuntimeError`。静止窗口也可能触发保守超时。
- 退出、停止、异常时调用 `stop()`，并在界面撤下建议，丢弃未完成的识别结果。恢复后重新选窗。底层采样间隔依系统和驱动支持，目标 Windows 环境尚需实测。
- macOS 仅验证截图与自有 Qt 控件。测试用的 `test_widget_frame(widget)` 直接渲染本进程控件，未调用桌面采集。

## 标定接口与限制

`Calibration(stage, reference, points, operator, directions)` 供工程验证，主界面默认不传标定。所有参考区域仅存于该对象内存。仅在有授权、已确认普通关卡、固定视角和缩放时使用。

1. 提供 BGR 参考帧和五个地标。每点为 `(x, y, row, col)`，像素坐标从 0 起，地图行列从左上角第 1 行第 1 列起。前四点确定透视变换，第五点独立复核，误差超过四分之一格拒判。
2. 用 `directions` 传入同一干员至少两个方向的局部 BGR 对照图。键为上、下、左、右，裁剪中心与干员所在格中心一致。只应使用经授权的本地参考区域。
3. 调用 `recognize_frame(frame, calibration=model, confirmed_stage=stage)`。每帧核对场景、关卡、尺寸和五处纹理。匹配分数须至少 0.97，与次选的差距须至少 0.06，且格位可部署。冲突、地标漂移、遮挡导致低分、同分候选均返回空字典。

这个接口验证单名干员在固定视角下的局部图像匹配。它尚不能自动从任意客户端画面获得地标、适配镜头运动和皮肤差异，也不恢复完整棋盘、费用或敌人状态。不随软件提供游戏素材。用户在小地图补正的记录应单列，不能计入自动识别成绩。

## 本地验证

在仓库根目录运行 `python -m pytest tests/test_vision.py`。测试包括真实 OCR、自有 Qt 控件、七类解析、同名与冲突、两张地图的合成朝向对照、遮挡和地标偏差、模拟窗口关闭与失效。合成纹理只检验几何与比对逻辑。

macOS 上曾在库外检查两组 2019 年公开历史缩略图，各帧独立处理，均未写入仓库。它们参与了缩放与识别规则调试，不计为独立验收样本。

| 画面 | 本地输出 |
| --- | --- |
| [爆肝工程师的编队示例](https://jingyan.baidu.com/article/e52e36153dfc0040c60c511e.html) | 战前。杰西卡、炎熔、讯使、芙蓉、阿米娅、米格鲁、安赛尔。名单外的流星未纳入 |
| 同来源的部署中示例 | 战斗。可见杰西卡，未认定站位或已完成部署 |
| [淘金2018的关卡标题示例](https://jingyan.baidu.com/article/b2c186c86e3f96c46ef6ffeb.html) | 战前。由 OPERATION 与暴君识别到 1-7 |
| 同来源的两张战斗示例 | 战斗。未读到关卡，站位为空 |
| 同来源的结算示例 | 结算。读到行动结束和 1-7 |

另用自制中文详情页确认八项字段能在显式文字布局中读出。上述检查未覆盖当前国服 PC 客户端、Windows WGC 真机、覆盖率或独立准确率、60 分钟运行与玩家验收。
