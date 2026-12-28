"""Read-only, local OCR. Results are review candidates, never persisted facts."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from threading import Lock

import cv2
import numpy as np
from PIL import Image, ImageOps

from battle_coach.teaching.lessons import OPERATORS, STAGES, _platform, stage_map

_LOCK = Lock()
_NAMES = {name.replace("（", "(").replace("）", ")"): name for name in OPERATORS}
_NAMES["阿米娅"] = "阿米娅"  # class is not visible
_STAGE_NAMES = {stage_map(key)["name"]: key for key in STAGES}
_NUMERALS = str.maketrans("零一二三四五六七", "01234567")
_FIELD_PATTERNS = {
    "elite": r"(?:精英(?:化|阶段)?|精|E):?([012])",
    "level": r"(?:干员等级|等级|LV\.?):?([1-9]\d?|90)(?:级|/\d{1,2})?",
    "skill": r"(?:当前|携带|已装备|当前携带|装备)技能:?([123]|未装备|未解锁)",
    "rank": r"(?:技能等级|技能LV\.?|RANK):?([1-7])",
    "mastery": r"(?:技能)?专精(?:等级)?:?([0123]|未解锁)",
    "module": r"(?:当前|已装备|携带|装备)?模组(?:分支)?:?(MAR-[XY]|未装备|未解锁)",
    "module_level": r"模组(?:等级|LV\.?):?([123]|未解锁)",
}


@dataclass(frozen=True)
class _Word:
    text: str
    score: float
    x: float  # center, normalized to the current frame
    y: float

    def evidence(self):
        return f"{self.text}（识别分数 {self.score:.2f}，位置 {self.x:.0%} / {self.y:.0%}）"


def _normalize(text):
    text = unicodedata.normalize("NFKC", text).upper()
    return re.sub("[‐‑–—−]", "-", re.sub(r"\s+", "", text))


def _scene(words, names):
    lookup = {w.text: w for w in words}

    def hit(*labels):
        return next((lookup[s] for s in labels if s in lookup), None)

    end = hit(
        "行动结束",
        "行动失败",
        "作战失败",
        "作战胜利",
        "任务失败",
        "MISSIONACCOMPLISHED",
        "MISSIONFAILED",
        "作战结算",
    )
    if end:
        return "结算", [end]
    counter = next(
        (
            w
            for w in words
            if w.y < 0.18
            and 0.23 < w.x < 0.75
            and re.fullmatch(r"\d{1,3}/[1-9]\d{0,2}", w.text)
            and int(w.text.split("/")[0]) <= int(w.text.split("/")[1])
        ),
        None,
    )
    pause = hit(
        "已暂停", "战斗暂停", "作战暂停", "游戏暂停", "PAUSED", "继续作战", "继续战斗"
    )
    # A pause button in the top bar is not an observation of the paused state.
    if pause or (hit("暂停") and 0.25 < lookup["暂停"].y < 0.75 and counter):
        return "暂停", [pause or lookup["暂停"]]
    hud = next(
        (
            w
            for w in words
            if "剩余可放置" in w.text
            or "剩余可部署" in w.text
            or "区域取消" in w.text
            or "取消部署" in w.text
        ),
        None,
    )
    edge = hit("剩余可")
    if counter and edge and edge.x > 0.75 and edge.y > 0.55:
        return "战斗", [counter, edge]
    if hud:
        return "战斗", [hud]
    speed = hit("1X", "2X", "X1", "X2")
    if counter and speed and speed.x > 0.72 and speed.y < 0.2:
        return "战斗", [counter, speed]
    battle = hit("战斗中", "作战中", "部署中")
    if battle:
        return "战斗", [battle]
    pre = hit(
        "快捷编队",
        "快速编队",
        "开始行动",
        "行动开始",
        "开始作战",
        "作战编队",
        "支援单位",
        "战前编队",
        "队伍编成",
        "准备作战",
    )
    if pre:
        return "战前", [pre]
    if hit("开始") and hit("行动"):
        return "战前", [lookup["开始"], lookup["行动"]]
    if hit("OPERATION") and any(
        w.text in _STAGE_NAMES or w.text in STAGES for w in words
    ):
        return "战前", [lookup["OPERATION"]]
    if hit("编队") and (names or hit("助战", "支援")):
        return "战前", [lookup["编队"]]
    detail = hit("干员详情", "干员信息", "干员档案")
    if detail:
        return "干员详情", [detail]
    features = [
        w
        for w in words
        if re.match(
            r"^(?:精英化|精英阶段|精英[012一二零]|技能等级|专精|信赖值|潜能|天赋|模组|携带技能|LV\.?\d)",
            w.text,
        )
    ]
    if len(names) == 1 and len(features) >= 2 and not counter:
        return "干员详情", features[:2]
    menu = hit(
        "干员列表", "干员管理", "干员一览", "干员寻访", "公开招募", "主菜单", "终端"
    )
    if menu:
        return "菜单", [menu]
    if len(names) >= 2 and hit("干员", "等级", "稀有度", "职业", "筛选"):
        return "菜单", [hit("干员", "等级", "稀有度", "职业", "筛选")]
    return "未知", []


def _parse(words, *, frame=None, calibration=None, confirmed_stage=""):
    reliable = [w for w in words if w.score >= 0.78 and len(w.text) <= 32]
    names = {}
    for w in reliable:
        key = re.sub("^(姓名|干员名称):?", "", w.text)
        if key in _NAMES and (len(key) > 1 or w.score >= 0.94):
            names[_NAMES[key]] = w
    scene, markers = _scene(reliable, names)
    evidence = [w.evidence() for w in markers]
    stage, fields, board = "", {}, {}
    conflict = False
    if scene == "未知":
        evidence.append("缺少可靠场景标志，请手动选择或换清晰截图。")
    if scene in {"战前", "战斗", "暂停", "结算"}:
        codes = {}
        for w in reliable:
            match = re.fullmatch(
                r"(?:主线|普通|关卡|OPERATION)?:?(\d{1,2}-\d{1,2})(暴君|先兆)?",
                w.text,
            )
            if match:
                codes[match[1]] = w
                if match[2]:
                    codes[_STAGE_NAMES[match[2]]] = w
            if w.text in _STAGE_NAMES:
                codes[_STAGE_NAMES[w.text]] = w
        if any(w.text.startswith(("突袭", "磨难", "高难")) for w in reliable):
            conflict = True
            evidence.append("当前难度可能不在普通关范围内，请重新核对。")
        elif len(codes) == 1 and next(iter(codes)) in STAGES:
            stage, source = next(iter(codes.items()))
            evidence.append(source.evidence())
        elif codes:
            conflict = True
            evidence.append("关卡冲突或不在范围内，请核对编号。")
        else:
            evidence.append("本帧未读到关卡。")
    if scene in {"干员详情", "战前", "菜单", "战斗", "暂停"}:
        evidence.extend(w.evidence() for w in names.values())
        if "阿米娅" in names:
            evidence.append("阿米娅的职业待核实。")
    else:
        names.clear()
    if scene == "干员详情":
        if len(names) == 1:
            fields["name"] = next(iter(names))
            for key, pattern in _FIELD_PATTERNS.items():
                if key == "module_level" and fields.get("module") in {
                    "未装备",
                    "未解锁",
                }:
                    continue
                values = {}
                for w in reliable:
                    match = re.fullmatch(pattern, w.text.translate(_NUMERALS))
                    if match and w.score >= 0.85:
                        values[match[1]] = w
                if len(values) == 1:
                    value, source = next(iter(values.items()))
                    if key != "level" or int(value) <= 90:
                        fields[key] = value
                        evidence.append(source.evidence())
                elif values:
                    evidence.append(f"{key} 存在冲突，请核对。")
        else:
            evidence.append("未读到唯一姓名，培养信息不关联到档案。")
    if scene in {"战斗", "暂停"}:
        if (
            calibration
            and frame is not None
            and not conflict
            and stage in {"", confirmed_stage}
        ):
            board = calibration.observe(frame, confirmed_stage)
        if board:
            evidence.append(
                f"五处地标与本机朝向样本匹配，候选为{board['operator']}"
                f"第{board['row']}行第{board['col']}列朝{board['direction']}，请确认。"
            )
        else:
            evidence.append("缺少可靠站位证据，请核对小地图的干员、格位和朝向。")
    return {
        "scene": scene,
        "stage": stage,
        "names": list(names),
        "fields": fields,
        "evidence": evidence,
        "board": board,
    }


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(
        use_cls=False, text_score=0.75, intra_op_num_threads=2, inter_op_num_threads=1
    )


def recognize_frame(
    frame: np.ndarray, *, calibration: Calibration | None = None, confirmed_stage=""
) -> dict:
    """Process an owned uint8 BGR frame. No prior observations or file names are inputs."""
    if frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("需要三通道 BGR 图像。")
    original = frame
    height, width = frame.shape[:2]
    if (
        width < 300
        or height < 160
        or width * height > 16_000_000
        or not 1.25 < width / height < 2.4
    ):
        result = _parse([])
        result["evidence"] = ["分辨率或比例不支持，请选用完整横向截图。"]
        return result
    if width < 960:
        factor = min(2.4, 1200 / width)
        frame = cv2.resize(
            frame, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC
        )
    h, w = frame.shape[:2]
    with _LOCK:
        raw, _ = _engine()(frame)
    words = []
    for box, text, score in raw or []:
        x, y = np.mean(box, axis=0)
        words.append(_Word(_normalize(text), float(score), float(x / w), float(y / h)))
    return _parse(
        words, frame=original, calibration=calibration, confirmed_stage=confirmed_stage
    )


def recognize(path: str) -> dict:
    """Decode PNG/JPEG based on image contents, including Unicode paths."""
    with Image.open(path, formats=["PNG", "JPEG"]) as image:
        if image.width * image.height > 16_000_000 or getattr(
            image, "is_animated", False
        ):
            raise ValueError("请选择不超过 1600 万像素的单张 PNG 或 JPEG。")
        rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
    return recognize_frame(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))


class Calibration:
    """Optional per-view recognition using authorized in-memory reference patches.

    Five points (x, y, row, col) are supplied in original-frame pixels. The
    fifth verifies the mapping. Crops must be centred on the occupied cell.
    """

    def __init__(
        self,
        stage: str,
        reference: np.ndarray,
        points,
        operator: str,
        directions: dict[str, np.ndarray],
    ):
        if stage not in STAGES or operator not in OPERATORS or len(points) != 5:
            raise ValueError("需要支持的普通关、干员和五个地标。")
        if len(directions) < 2 or not directions.keys() <= set("上下左右"):
            raise ValueError("至少需要两张只改变朝向的对照图。")
        self._templates = {}
        self._shape = reference.shape
        self.stage, self.operator = stage, operator
        for key, image in directions.items():
            if (
                image.dtype != np.uint8
                or image.ndim != 3
                or image.shape[-1] != 3
                or min(image.shape[:2]) < 12
                or image.std(axis=(0, 1)).max() < 8
                or any(a > b for a, b in zip(image.shape, reference.shape))
            ):
                raise ValueError("干员对照区域过小、模糊或尺寸无效。")
            self._templates[key] = image.copy()
        self._marks = []
        self._grid = stage_map(stage)["grid"]
        for x, y, row, col in points:
            if not (
                6 <= x <= reference.shape[1] - 6
                and 6 <= y <= reference.shape[0] - 6
                and 1 <= row <= len(self._grid)
                and 1 <= col <= len(self._grid[0])
            ):
                raise ValueError("地标超出画面或地图。")
            area = np.s_[y - 6 : y + 6, x - 6 : x + 6]
            patch = reference[area]
            if patch.std(axis=(0, 1)).max() < 8:
                raise ValueError("地标纹理不足。")
            self._marks.append((area, patch.copy()))
        coords = np.asarray(points, dtype=np.float32)
        if min(len(np.unique(coords[:, i : i + 2], axis=0)) for i in (0, 2)) < 5:
            raise ValueError("复核地标与标定点必须互相独立。")
        xy, rc = np.split(coords, 2, axis=1)
        self._matrix = cv2.getPerspectiveTransform(xy[:4].copy(), rc[:4].copy())
        if np.linalg.matrix_rank(self._matrix) < 3 or self.locate(*xy[4]) != tuple(
            rc[4]
        ):
            raise ValueError("地标不足或复核误差超过四分之一格。")

    def locate(self, x, y):
        vector = self._matrix @ [x, y, 1]
        if abs(vector[2]) < 1e-8:
            return None
        rc = vector[:2] / vector[2]
        row, col = np.rint(rc).astype(int)
        if (
            np.linalg.norm(rc - [row, col]) > 0.25
            or not 1 <= row <= len(self._grid)
            or not 1 <= col <= len(self._grid[0])
        ):
            return None
        return int(row), int(col)

    def observe(self, frame: np.ndarray, confirmed_stage: str) -> dict:
        if self.stage != confirmed_stage or frame.shape != self._shape:
            return {}
        for area, patch in self._marks:
            if cv2.absdiff(frame[area], patch).mean() > 6:
                return {}
        matches = []
        for direction, image in self._templates.items():
            h, w = image.shape[:2]
            scores = cv2.matchTemplate(frame, image, cv2.TM_CCOEFF_NORMED)
            _, best, _, (x, y) = cv2.minMaxLoc(scores)
            scores[
                max(0, y - h // 2) : y + h // 2, max(0, x - w // 2) : x + w // 2
            ] = -1
            if best >= 0.97 and scores.max() >= best - 0.06:
                return {}
            matches.append((best, direction, self.locate(x + w / 2, y + h / 2)))
        matches.sort(reverse=True)
        score, direction, cell = matches[0]
        if not cell or score < 0.97 or score - matches[1][0] < 0.06:
            return {}
        row, col = cell
        if self._grid[row - 1][col - 1] != _platform(self.operator):
            return {}
        return {
            "operator": self.operator,
            "row": row,
            "col": col,
            "direction": direction,
        }
