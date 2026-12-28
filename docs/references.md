# 同类项目调研与文档取舍

[文档目录](README.md) · [架构](architecture.md) · [教学事实来源](knowledge.md)

**最接近副官的案例取决于玩家的问题。** 想看明日方舟的识别结果如何呈现，先看 ASP Assistant。想了解如何拆分视觉、知识与决策，先看 arknights-llm-agent。想知道一款桌面语音伴侣应怎样向用户说明授权，先看 OpenGameMate。

本次在 GitHub 搜索「明日方舟 助手」「Arknights OCR」「明日方舟 智能体 PRTS」「game companion AI screen voice」，从结果中选取以下六个不同侧重的项目。链接固定到阅读时的 README 提交和段落。仅对照公开文档，未运行第三方程序，也未独立验证其性能和兼容性。

| 项目与相关章节 | 值得参考的做法 | 副官 v0.1 的落点与边界 |
| --- | --- | --- |
| [Moonfair / ASP_Assistant](https://github.com/Moonfair/ASP_Assistant/blob/9480818aff1fe1494020bf823350ca267fc6ba3d/README.md#L15-L101) | 在卫戍协议侧栏中区分尚未读到的数值和真实数值，说明自动识别、手选及跨局重置 | [操作手册](user-guide.md)区分「未看到」、已确认、待清除和手动标记。当前不支持卫戍协议 |
| [arknights-llm-agent](https://github.com/axdvgnjzxcvbnml/arknights-llm-agent/blob/1d74cec9db612befaf1d015e7878c69be68f0058/README.md#L21-L196) | 将模拟启动、感知、知识、决策和各模块完成状态分开说明 | [技术架构](architecture.md)按实际调用路径列输入、输出和拒绝条件。副官只教玩家，未接入自动执行、模型训练或实时检索服务 |
| [Remersal / OpenGameMate](https://github.com/Remersal/OpenGameMate/blob/9f023642fa5d698202a740f4779c66e664487cbe/README.md#L35-L106) | 将上手步骤、屏幕分享触发条件、隐私和已知限制放在安装入口附近 | [数据说明](privacy.md)逐项写清本地和外发边界。副官不会把游戏画面传给模型，云端只处理经过预览的公开教学句 |
| [MaaAssistantArknights](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/bcbc416362253aa4fd4c90044940055320b9e328/README.md#L44-L100) | 首页用截图呈现功能，将安装、手册和平台支持拆成不同入口 | [首页](../README.md)展示副官真实界面，按玩家和维护者分流。自动日常与代操作不在本项目范围 |
| [arkntools / arknights-toolbox](https://github.com/arkntools/arknights-toolbox/blob/8ea6e84b14e28b94a6b1d95ff41de803e9c27fe7/README.md#L27-L66) | 按招募、材料和升级等具体任务列工具，另列数据来源 | [教学资料](knowledge.md)说明预算如何填写、计算包含什么、还需核对哪些前提。这里引用 GitHub 快照，原仓库已提示迁往 GitLab |
| [riceshowerX / arknights-operator-skill](https://github.com/riceshowerX/arknights-operator-skill/blob/29b23da70d8bad2226e83486fdb0e963432ad6a0/README.md#L396-L531) | 说明产物契约、检查方法和已知边界，区分自动校验与质量判断 | [资料包](packs.md)列出格式和回退条件，[教学回归](content-acceptance.md)标明机器检查局限。教师称呼和语气由用户设定，不导入角色人格包 |

## 评审新文档时可以直接问的四个问题

1. 新用户能否不配密钥、不打开游戏就完成一次有可见结果的练习？
2. 遇到未知字段、过期画面和规则失败时，玩家能否判断哪些信息仍可信？
3. 每项外部请求能否说明触发人、目的地、内容、费用风险与撤回限制？
4. 每个“通过”是否能追到样本、环境和判定方法？[实机计划](windows-e2e.md)和早期测量应分别记录。

以上项目只用于对比功能边界与文档组织。未引入其源代码、角色素材、文案或训练数据。干员事实应回到对应的游戏资料与修订号核对。
