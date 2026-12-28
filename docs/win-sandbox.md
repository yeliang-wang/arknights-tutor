# Windows 规则沙箱

[文档目录](README.md) · [操作手册](user-guide.md) · [技术架构](architecture.md) · [故障排查](troubleshooting.md)

**验证状态**　已在 macOS 上检查数据结构、通信边界与模拟故障处理。Windows 11 x64 原生启动、权限、网络隔离和实际时延仍待验证。只有目标系统的原生测试成功，才能确认受限计算在那台机器可用。

## 使用条件

在项目根目录按锁文件安装 Python 3.12 的 64 位 Windows 环境。使用本地固定磁盘，临时目录所在文件系统须支持持久 ACL。以普通用户身份运行以下命令，无需提前建立容器、运行管理员脚本或改动用户文件夹的权限。

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs tests\test_win_sandbox.py
```

Windows 需实际执行 `test_windows_real_worker` 和 `test_windows_readonly_runtime_and_env`。第一项要求真实规则进程在 Job 与 AppContainer 内返回匹配的探测结果。第二项用独立临时副本验证可读规则、拒绝修改和新建文件、未传入宿主哨兵环境变量、隔离解释器参数、最大长度管道往返与副本清理。测试不会替换源目录的工作进程文件。

若缺少运行库、磁盘权限、容器支持，或受企业安全策略及外层 Job 限制，调用必须失败。主窗停止本次个性化判断并提示查看静态资料。点「出处」可看到对应干员的 PRTS 地址。不要改用普通权限运行同一条请求，也不要为排错给用户目录或 Python 安装目录添加 AppContainer 权限。

## 启动和退出

1. `run_worker(worker, payload, timeout)` 只接受包内的 `worker.py`。请求和响应各使用四字节大端无符号长度及最多 65,536 字节正文。启动器只核对帧长和返回状态，业务层还须核对 UTF-8 JSON 结构、请求号、输入摘要、规则和资料版本。
2. 每次启动都创建随机命名的 [AppContainer 配置文件](https://learn.microsoft.com/windows/win32/secauthz/implementing-an-appcontainer)，不复用已存在的身份，不请求网络等能力。用 LPAC 策略退出所有应用包的默认授权。受限进程不继承宿主环境，仅显式传入系统目录。Windows 仍可能为容器设置自身的临时目录。
3. 在新的临时目录上创建受保护的访问控制列表。宿主用户和系统可管理目录，本次包 SID 仅被授予读取和执行权限。只复制基础 Python 解释器、固定运行库、选定标准库和三个业务文件 `worker.py`、`lessons.py`、`knowledge.json`。不复制虚拟环境启动器、站点包、用户档案、密钥、语音模型和截图。使用 `python312._pth` 将模块搜索路径固定到本次副本。
4. 通过 [进程创建属性](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute) 同时传入受限身份、Job、禁止派生子进程策略及两个可继承管道句柄。标准错误与标准输出共用响应管道，错误信息会使响应失效。启动固定命令 `python.exe -I -B -S worker.py`，主线程保持挂起。
5. [Job 限额](https://learn.microsoft.com/windows/win32/api/winnt/ns-winnt-jobobject_extended_limit_information) 设置后回读。允许一个活动进程，单进程和整个 Job 的提交内存上限各为 256 MiB，最后一个 Job 句柄关闭即终止作业。恢复执行前检查 Job 归属、AppContainer 标志、包 SID 相同及令牌能力数为零。只有通过这些检查才写入请求。
6. 从恢复执行开始计算墙钟预算，最多一秒，若调用方指定更短的正数则按更短时间执行。包括子解释器初始化，不含建立容器、准备运行副本和事后清理。超时或输出超限时终止进程，丢弃所有输出。正常清理会关闭句柄、移除运行副本并删除本次配置文件。若宿主异常崩溃，系统可能遗留专用临时目录或配置文件。

## 验收边界

运行副本只读不代表 Windows 容器全部系统资源均不可写。容器有自身的私有临时存储和注册表区域。上述实现未另设磁盘配额，未独立证明所有系统资源的访问控制，也不防护已被替换的宿主代码、基础解释器或管理员权限。空能力令牌与 LPAC 启动策略是配置证据，网络阻断仍须在受控 Windows 环境独立核验。

目标机需另外记录 Windows 版本、解释器与规则包版本、对组策略和嵌套 Job 的兼容性、中文路径、冷启动与运行时间、内存上限和禁止派生进程的实际结果。使用无私密信息的测试文件和受控网络端点验证目录外访问、网络访问及宿主退出后的清理。任一关键检查失败时保持关闭，不以其他平台的结构测试替代。
