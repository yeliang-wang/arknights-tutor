"""Silent, local engineering probes. Emits aggregate JSON, never images or paths."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter

import numpy as np
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter

from battle_coach.perception import vision
from battle_coach.sandbox import client as sandbox
from battle_coach.teaching.session import HINTS, Session

TITLES = {
    "菜单": "干员列表",
    "干员详情": "干员详情",
    "战前": "快捷编队",
    "战斗": "剩余可放置角色",
    "暂停": "已暂停",
    "结算": "行动结束",
    "未知": "素材目录",
}
NAMES = (
    "杰西卡",
    "炎熔",
    "讯使",
    "芙蓉",
    "克洛丝",
    "能天使",
    "米格鲁",
    "蛇屠箱",
    "安赛尔",
    "翎羽",
)
SUBJECTS = (*NAMES, "芬", "阿米娅")
HISTORY = {
    "g1": ("战前", ""),
    "g3": ("战斗", ""),
    "k1": ("战前", "1-7"),
    "k2": ("战斗", ""),
    "k5": ("战斗", ""),
    "k7": ("结算", "1-7"),
}


def _timing(values):
    elapsed = sorted(values)
    if not elapsed:
        return {"n": 0}
    return {
        "n": len(elapsed),
        "median_ms": round(elapsed[math.ceil(len(elapsed) * 0.5) - 1], 2),
        "p95_ms": round(elapsed[math.ceil(len(elapsed) * 0.95) - 1], 2),
        "max_ms": round(elapsed[-1], 2),
    }


def _render(scene, i):
    """Draw independent labels on invented Qt layouts. Expected values precede OCR."""
    names, fields = [], {}
    stage = ("1-4" if i % 2 else "1-7") if scene in HINTS else ""
    labels = [TITLES[scene]]
    if scene == "菜单":
        names = [NAMES[(i + j) % len(NAMES)] for j in range(5)]
        labels.extend(names)
    elif scene == "干员详情":
        fields = {
            "name": "能天使",
            "elite": "2",
            "level": str(60 + i),
            "skill": str(i % 3 + 1),
            "rank": "7",
            "mastery": str((i + 1) % 3 + 1),
            "module": "MAR-X" if i % 2 else "MAR-Y",
            "module_level": str((i + 2) % 3 + 1),
        }
        for prefix, value in zip(
            (
                "",
                "精英阶段",
                "等级",
                "携带技能",
                "技能等级",
                "专精",
                "已装备模组",
                "模组等级",
            ),
            fields.values(),
            strict=True,
        ):
            labels.append(prefix + value)
    elif stage:
        labels.append(stage)
    elif scene == "未知":
        labels.extend(["存储空间", "下载完成"])
    else:
        labels.extend([f"{i}/41", "自动触发"])
    image = QImage(1280, 720, QImage.Format.Format_RGB32)
    dark = i % 4 < 2
    image.fill(QColor("#11243b" if dark else "#ebf0f6"))
    painter = QPainter(image)
    font = QFont("PingFang SC")
    font.setPixelSize(34 + i % 5)
    painter.setFont(font)
    painter.setPen(QColor("#ffffff" if dark else "#142634"))
    for j, label in enumerate(labels):
        x = 50 + (j // 5) * 595 + (i * 7) % 53
        y = 40 + (j % 5) * 124 + i % 3 * 8
        painter.fillRect(x, y, 530, 92, QColor("#25435b" if dark else "#ffffff"))
        painter.drawText(x + 24, y + 60, label)
    painter.end()
    bgr = image.convertToFormat(QImage.Format.Format_BGR888)
    return (
        np.frombuffer(bgr.constBits(), np.uint8).reshape(720, 1280, 3).copy(),
        stage,
        names,
        fields,
    )


def _ocr(read, source):
    start = perf_counter()
    try:
        row = read(source)
    except Exception:  # noqa: BLE001 - count failures without printing private diagnostic text
        row = {"scene": "读取失败", "stage": "", "fields": {}, "names": [], "board": {}}
    return row, (perf_counter() - start) * 1000


def _rules(rows, paths=None):
    counts = Counter()
    all_times = []
    ok_times = []
    full_times = []
    successful_full = []
    for index, original in enumerate(rows):
        for subject in SUBJECTS:
            started = perf_counter()
            row = original
            if paths is not None:
                row, _ = _ocr(vision.recognize, paths[index])
                if row["scene"] == "读取失败":
                    counts["read_error"] += 1
                    full_times.append((perf_counter() - started) * 1000)
                    continue
            context = {
                "stage": row["stage"],
                "event": row["scene"],
                "roster": [{"name": name} for name in row["names"]],
            }
            start = perf_counter()
            try:
                answer = sandbox.transact(f"{subject}的技能怎么用？", context)
                ok = (
                    answer["status"] == "ok"
                    and subject in answer["text"]
                    and bool(answer["sources"])
                )
                status = "ok" if ok else "mismatch"
            except Exception:  # noqa: BLE001 - count process and protocol failures
                status = "error"
            ms = (perf_counter() - start) * 1000
            total_ms = (perf_counter() - started) * 1000
            full_times.append(total_ms)
            all_times.append(ms)
            counts[status] += 1
            if status == "ok":
                ok_times.append(ms)
                successful_full.append(total_ms)
    result = {
        "contexts": len(rows),
        "counts": dict(counts),
        "attempts": _timing(all_times),
        "successful": _timing(ok_times),
    }
    if paths is not None:
        result["image_to_answer_attempts"] = _timing(full_times)
        result["image_to_answer_successful"] = _timing(successful_full)
    return result


def _synthetic():
    confusion = {scene: Counter() for scene in TITLES}
    fields, totals = Counter(), Counter()
    names = extra = stages = boards = 0
    ocr_times, reminder_times, attempts, rows = [], [], [], []
    reminders = Counter()
    duplicates = 0
    for scene in TITLES:
        for i in range(20):
            frame, stage, expected, profile = _render(scene, i)
            start = perf_counter()
            row, ms = _ocr(vision.recognize_frame, frame)
            ocr_times.append(ms)
            confusion[scene][row["scene"]] += 1
            boards += int(bool(row["board"]))
            if scene == "菜单":
                names += len(set(expected) & set(row["names"]))
                extra += len(set(row["names"]) - set(expected))
            for key, val in profile.items():
                totals[key] += 1
                fields[key] += int(row["fields"].get(key) == val)
            if stage:
                stages += int(stage == row["stage"])
            if scene in HINTS and i < 10:
                second, _ = _ocr(vision.recognize_frame, frame)
                session = Session()
                stable = all(
                    row[k] == second[k]
                    for k in ("scene", "stage", "names", "fields", "board")
                )
                hint = session.enter(row["scene"], row["stage"]) if stable else ""
                elapsed = (perf_counter() - start) * 1000
                attempts.append(elapsed)
                if hint and row["scene"] == scene and stage == row["stage"]:
                    reminder_times.append(elapsed)
                    reminders[scene] += 1
                if hint and session.enter(row["scene"], row["stage"]):
                    duplicates += 1
            if i == 0 and scene != "未知":
                rows.append(row)
    return {
        "scene_matrix": {k: dict(v) for k, v in confusion.items()},
        "scene_correct": sum(v[k] for k, v in confusion.items()),
        "names": {"expected": 100, "correct": names, "extra": extra},
        "fields": {k: {"expected": totals[k], "correct": fields[k]} for k in totals},
        "stage": {"expected": 60, "correct": stages},
        "unexpected_boards": boards,
        "single_ocr": _timing(ocr_times),
        "silent_hints": {
            "expected": 30,
            "correct_by_scene": dict(reminders),
            "duplicates": duplicates,
            "attempts": _timing(attempts),
            "successful": _timing(reminder_times),
        },
        "rules": _rules(rows),
    }


def _history(folder):
    rows, times, paths = [], [], []
    correct = matched = 0
    for stub, (scene, stage) in HISTORY.items():
        row, ms = _ocr(vision.recognize, str(folder / (stub + ".jpg")))
        correct += int(row["scene"] == scene)
        matched += int(row["scene"] == scene and row["stage"] == stage)
        times.append(ms)
        if row["scene"] != "读取失败":
            rows.append(row)
            paths.append(str(folder / (stub + ".jpg")))
    return {
        "expected": len(HISTORY),
        "read": len(rows),
        "correct_scene": correct,
        "correct_scene_and_stage": matched,
        "unexpected_boards": sum(bool(r["board"]) for r in rows),
        "ocr_attempts": _timing(times),
        "rules": _rules(rows, paths),
    }


def main():
    parser = argparse.ArgumentParser(
        description="macOS 本地工程探针，仅输出统计计数与耗时"
    )
    parser.add_argument("--history", type=Path, help="可选，历史图例所在目录")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("仅在 macOS 运行此探针。")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    result = {"engineering_only": True, "synthetic": _synthetic()}
    if args.history:
        result["historical_debug"] = _history(args.history)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    app.processEvents()


if __name__ == "__main__":
    main()
