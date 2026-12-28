# macOS 本地识别与响应测量

[文档目录](README.md) · [操作手册](user-guide.md) · [技术架构](architecture.md) · [故障排查](troubleshooting.md)

这组测量只用于工程回归。合成界面与历史调试图均未覆盖当前 Windows 游戏客户端、独立对局或玩家试用。没有真人提问、麦克风、发声、联网或自动操控游戏。不能将计数直接记作产品验收通过。

## 复测

在仓库根目录运行下列命令。第一条只使用内存中的自制 Qt 样张。第二条还读取指定目录内的六张历史图例，目录须由测试者自行准备并有权使用。

```sh
.venv/bin/python -m tools.mac_acceptance
.venv/bin/python -m tools.mac_acceptance --history /path/to/authorized-fixtures
```

标准输出是一份 JSON，只包括测试类别、计数和毫秒统计。程序不下载图例或保存图片、路径、OCR 原文、问答正文。错误和漏识计入统计，进程正常退出只表示测量结束。若缺少历史图，先检查 `historical_debug.read` 和实际调用数，不用零次失败代替通过。

## 2026-12-28 本机记录

macOS 26.4 arm64，Python 3.12.13，PySide6 Essentials 6.10.3，RapidOCR ONNXRuntime 1.4.4，ONNX Runtime 1.32.0，OpenCV 4.14.0.94。使用带历史图参数的完整运行。耗时以单调时钟测量，按升序第 ⌈p × n⌉ 项取分位数，30 次的 P95 为第 29 项。

| 测量项 | 实测计数 |
| --- | --- |
| 合成场景 | 140/140，七类各 20/20 |
| 名单内姓名 | 100/100，额外识别 0 |
| 详情字段 | 姓名、精英阶段、等级、携带技能、技能等级、专精、模组分支及等级各 20/20 |
| 合成关卡 | 60/60 |
| 无声提醒 | 30/30，战前、暂停、结算各 10 次，重复 0 次 |
| 历史图调试 | 6/6 场景和可见关卡符合预期 |
| 未标定时输出站位 | 合成样张 0 次，历史图首遍 0 次 |
| 规则返回状态、主题与来源 | 合成图上下文 72/72，历史图上下文 72/72 |

| 计时范围 | 次数 | 中位数（毫秒） | P95（毫秒） | 最大值（毫秒） |
| --- | ---: | ---: | ---: | ---: |
| 合成样张单遍 OCR | 140 | 128.11 | 215.06 | 255.08 |
| 合成样张两遍 OCR 至无声提醒 | 30 | 246.65 | 252.36 | 257.69 |
| 合成上下文的规则往返 | 72 | 26.85 | 28.93 | 29.50 |
| 历史图首遍解码与 OCR | 6 | 260.01 | 342.83 | 342.83 |
| 历史图上下文的规则往返 | 72 | 28.76 | 33.06 | 58.53 |
| 历史图重新解码、OCR 至规则返回 | 72 | 309.81 | 379.71 | 388.75 |

## 如何解释

- **合成识别。** Qt 用 1280 × 720 内存画布绘制自制中文标签，改变明暗、字号和位置。七类各 20 张，未知类为不含游戏标志的素材菜单。名单仅在菜单画面计分，每张 5 个姓名，10 个名字轮换，按完整匹配统计，重复出现不代表不同干员。详情页固定能天使，使用明确标签，变换等级、技能、专精、模组分支及等级。战前、暂停、结算各 20 张带关卡编号。首遍直接调用真实 OCR，无人工修正。清晰标签和重复布局不能代表游戏图标、特效遮挡或真实分辨率下的准确率。
- **无声提醒。** 取战前、暂停和结算各自前 10 张，每张用同一幅图连续执行两遍 OCR，比较阶段、关卡、姓名、详情和棋盘。只有读取一致才调用新会话的 `Session.enter`。重复进入同阶段检查是否重复提醒。计时从首遍 OCR 前到本地提示文字返回，不含实时窗口采样间隔、界面排队、绘制或语音首音。
- **历史图例。** [画面来源说明](vision.md)记录两个出处。按文件名只选择 g1、g3、k1、k2、k5、k7 六个 .jpg 文件，独立处理，预期依次是战前、战斗、战前、战斗、战斗、结算。仅关卡标题和结算预期 1-7，其余要求关卡为空。不拼接成一局。图例参与过调试，不能作为独立准确率证据。
- **规则往返。** 自制图中每种已知场景取第一张，共六个上下文。历史图每张单独构建上下文。每个上下文针对 12 名样例干员各问一次技能，每次都通过 `sandbox.client.transact` 进入真实受限进程。只核对返回状态、主题姓名和非空来源，教学是否正确另见[独立内容题库](content-acceptance.md)。每组 72 次是 6 张图 × 12 个问题，共 6 个图像上下文。历史图的整段耗时每次重新读取和 OCR，再构造上下文并获取答复。单独的规则耗时已经包含在整段内，两者不能相加。

<details>
<summary>本次程序输出的聚合 JSON</summary>

```json
{
  "engineering_only": true,
  "synthetic": {
    "scene_matrix": {
      "菜单": {
        "菜单": 20
      },
      "干员详情": {
        "干员详情": 20
      },
      "战前": {
        "战前": 20
      },
      "战斗": {
        "战斗": 20
      },
      "暂停": {
        "暂停": 20
      },
      "结算": {
        "结算": 20
      },
      "未知": {
        "未知": 20
      }
    },
    "scene_correct": 140,
    "names": {
      "expected": 100,
      "correct": 100,
      "extra": 0
    },
    "fields": {
      "name": {
        "expected": 20,
        "correct": 20
      },
      "elite": {
        "expected": 20,
        "correct": 20
      },
      "level": {
        "expected": 20,
        "correct": 20
      },
      "skill": {
        "expected": 20,
        "correct": 20
      },
      "rank": {
        "expected": 20,
        "correct": 20
      },
      "mastery": {
        "expected": 20,
        "correct": 20
      },
      "module": {
        "expected": 20,
        "correct": 20
      },
      "module_level": {
        "expected": 20,
        "correct": 20
      }
    },
    "stage": {
      "expected": 60,
      "correct": 60
    },
    "unexpected_boards": 0,
    "single_ocr": {
      "n": 140,
      "median_ms": 128.11,
      "p95_ms": 215.06,
      "max_ms": 255.08
    },
    "silent_hints": {
      "expected": 30,
      "correct_by_scene": {
        "战前": 10,
        "暂停": 10,
        "结算": 10
      },
      "duplicates": 0,
      "attempts": {
        "n": 30,
        "median_ms": 246.65,
        "p95_ms": 252.36,
        "max_ms": 257.69
      },
      "successful": {
        "n": 30,
        "median_ms": 246.65,
        "p95_ms": 252.36,
        "max_ms": 257.69
      }
    },
    "rules": {
      "contexts": 6,
      "counts": {
        "ok": 72
      },
      "attempts": {
        "n": 72,
        "median_ms": 26.85,
        "p95_ms": 28.93,
        "max_ms": 29.5
      },
      "successful": {
        "n": 72,
        "median_ms": 26.85,
        "p95_ms": 28.93,
        "max_ms": 29.5
      }
    }
  },
  "historical_debug": {
    "expected": 6,
    "read": 6,
    "correct_scene": 6,
    "correct_scene_and_stage": 6,
    "unexpected_boards": 0,
    "ocr_attempts": {
      "n": 6,
      "median_ms": 260.01,
      "p95_ms": 342.83,
      "max_ms": 342.83
    },
    "rules": {
      "contexts": 6,
      "counts": {
        "ok": 72
      },
      "attempts": {
        "n": 72,
        "median_ms": 28.76,
        "p95_ms": 33.06,
        "max_ms": 58.53
      },
      "successful": {
        "n": 72,
        "median_ms": 28.76,
        "p95_ms": 33.06,
        "max_ms": 58.53
      },
      "image_to_answer_attempts": {
        "n": 72,
        "median_ms": 309.81,
        "p95_ms": 379.71,
        "max_ms": 388.75
      },
      "image_to_answer_successful": {
        "n": 72,
        "median_ms": 309.81,
        "p95_ms": 379.71,
        "max_ms": 388.75
      }
    }
  }
}
```

</details>

