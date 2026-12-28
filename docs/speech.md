# 副官的本地中文语音

[文档目录](README.md) · [操作手册](user-guide.md) · [技术架构](architecture.md) · [故障排查](troubleshooting.md)

文字输入和查看答案无需语音模型。朗读使用本机语音，按住说话需要额外的中文识别模型。桌面程序运行时不下载资源，不上传录音。

默认模型目录以源码或可编辑安装为准。自行安装独立 wheel 时，请用 `ARKNIGHTS_ASR_DIR` 指向包含下述两个模型文件的绝对路径。

## 安装与验证

在项目根目录完成 Python 3.12 依赖安装。语音依赖包括 sounddevice、NumPy、sherpa-onnx 和同版本的 sherpa-onnx-core。如果缺少核心库，可能看到找不到 libonnxruntime 的错误。请按项目锁文件重新同步环境。

在 Windows PowerShell 中执行以下命令。第一行在缺少有效模型时联网，后两行只使用本机资源。

```powershell
.\.venv\Scripts\python.exe tools\speech_model.py
.\.venv\Scripts\python.exe tools\speech_model.py --check
.\.venv\Scripts\python.exe tools\speech_probe.py
```

在 macOS 上执行以下命令。

```sh
.venv/bin/python tools/speech_model.py
.venv/bin/python tools/speech_model.py --check
.venv/bin/python tools/speech_probe.py
```

默认从 [Hugging Face 的固定版本](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-small-2024-03-09/tree/63ddc3cd0f2810b68289a7b3876e62ef5d53d6df) 获取 [sherpa-onnx 文档列出的 Paraformer 小模型](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-paraformer/paraformer-models.html)。如该站点无法访问，用户可在第一条命令末尾添加 `--mirror`，改从第三方镜像 hf-mirror.com 读取同一版本，并执行相同校验。

离线部署时只需把以下两个文件复制至项目根目录下的 `.models/sherpa-onnx-paraformer-zh-small-2024-03-09/`。也可设置 `ARKNIGHTS_ASR_DIR` 指向直接包含两个文件的目录，再执行带 `--check` 的命令。文件总计约 82 MB，不纳入源码版本控制。重新分发前需另行确认模型许可。

| 文件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| model.int8.onnx | 81,828,675 | `3ef6c19369b912f7caf3cef8e545c5ccd1a33d9d7ec792a46668dc41c4b229ec` |
| tokens.txt | 75,352 | `4b2d964e18b9cf139b473003b6698fb2ed9a2a5ec55b93daa677b28f578897aa` |

安装脚本在临时目录校验两个文件，均通过后才逐个替换。转写进程在加载模型前再次校验摘要。无声验证脚本在系统临时目录合成“请问这两个技能有什么区别？”，读取后删除样本，再用本地模型识别。输出包含“技能”和“区别”才算通过此项检查。该脚本不开麦、不放音，无法验证麦克风、扬声器或实机游戏中的时延。

## 使用与排错

- 按住说话时先停播，再打开默认输入设备。松开后关闭输入，将最多 30 秒单声道 16 位 PCM 经内存管道交给独立 Python 进程。超过 30 秒会停止收集，只转写前 30 秒。无声或过短的片段可能返回空文本。录音不写文件，转写默认供编辑，发送前请检查干员名字和关卡号。
- 麦克风不可用、权限被拒、丢帧或转写超时时改用文字。macOS 上需允许实际启动程序访问麦克风，Windows 上需允许桌面应用访问麦克风。
- macOS 朗读使用系统的 Tingting。Windows 使用 Windows PowerShell 和 System.Speech，选择首个已启用的 `zh-CN` [本地语音](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer.getinstalledvoices?view=netframework-4.8.1)。请确认已安装支持该组件的简体中文语音。语音不可用时，仍可查看文字。两平台均只调节本句音量，不修改游戏或系统音量。
- 朗读时新回答可以打断当前句子。主动提醒碰到正在播报、录音或转写时直接丢弃。勾选静音会停止当前播报，主窗不再提交新的朗读请求，个人音量设置仍保留。保存教师设置或切换对局会使旧轮次失效，晚到的回答会被忽略。

## 集成与测试

`Speech.input_issue()` 仅预检依赖与文件大小。空字符串表示允许尝试，不代表已获录音权限。按下调用 `start_recording()`，松开立即在工作线程调用 `finish_recording()`，切换上下文时调用 `cancel_recording()`。及时处理按键失焦和窗口关闭，避免遗漏松开事件。调用方负责核验会话与轮次后再展示转写、调用 `speak(text, volume, reminder=False)`。通过 `speaking` 查询播放状态，`output_error` 获取异步失败原因。调用 `stop()` 停播，退出时调用 `close()`。当前入口使用项目 Python 解释器运行，不支持冻结为单个可执行文件。

运行 `python -m pytest tests/test_speech.py` 可在不访问真实设备、下载模型或联网的条件下验证打断与错误处理。正式验收还需在目标 Windows 机器独立检查麦克风权限拒绝、按住说话、释放后编辑、失焦取消、静音、换老师时打断、系统音量保持不变及游戏并行时延。
