"""Offline teaching rules. Public snippets must never contain profile or question data."""

from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

_DATA = json.loads(Path(__file__).with_name("knowledge.json").read_text(encoding="utf-8"))
_OPS = _DATA["operators"]
_MAPS = _DATA["stages"]
_MODULES = _DATA["modules"]
VERSION = _DATA["version"]
OPERATORS = list(_OPS)
STAGES = list(_MAPS)
_WIKI = "https://prts.wiki/w/"
_DIRS = {"上": (-1, 0), "下": (1, 0), "左": (0, -1), "右": (0, 1)}
_AMIYA = "阿米娅（术师）"
_ROLES = {
    "先锋": ["芬", "讯使"],
    "近战": ["讯使", "芬", "米格鲁", "蛇屠箱", "翎羽"],
    "重装": ["米格鲁", "蛇屠箱"],
    "狙击": ["克洛丝", "杰西卡", "能天使"],
    "医疗": ["芙蓉", "安赛尔"],
    "术师": [_AMIYA, "炎熔"],
}


def _name(value):
    return {"阿米娅": _AMIYA, "阿米娅(术师)": _AMIYA, "训使": "讯使"}.get(value, value)


def _sources(*subjects):
    urls = []
    for subject in dict.fromkeys(subjects):
        if subject in _MAPS or subject in _OPS:
            urls.append(_WIKI + subject.split("（")[0])
        if subject in _MAPS:
            urls.append(
                "https://github.com/Kengxxiao/ArknightsGameData/blob/master/"
                f"zh_CN/gamedata/levels/obt/main/level_main_01-0{subject[-1]}.json"
            )
    return urls


def _reply(text, sources=(), facts=(), status="ok"):
    # Call sites construct facts from literals or the bundled public tables only.
    return {
        "text": text,
        "sources": list(sources),
        "facts": list(facts) if status == "ok" else [],
        "status": status,
    }


def _elite(value):
    value = str(value).strip().replace("精英化", "").replace("精英", "").replace("精", "")
    value = value.upper().removeprefix("E").translate(str.maketrans("零一二", "012"))
    return int(value) if value in ("0", "1", "2") else None


def _number(value):
    match = re.fullmatch(
        r"(?:LV\.?|等级|技能|S|专精|专)?\s*(\d{1,3})(?:级|技能)?",
        str(value).strip().upper().translate(str.maketrans("零一二三四五六七", "01234567")),
    )
    return int(match[1]) if match else None


def stage_map(stage: str) -> dict:
    """Rows and columns start at 1 in the upper left, including the border."""
    data = deepcopy(_MAPS.get(stage, {"grid": [], "steps": []}))
    data["legend"] = dict(_DATA["legend"])
    return data


def _tile(stage, row, col):
    grid = _MAPS.get(stage, {}).get("grid", [])
    if type(row) is int and type(col) is int and 1 <= row <= len(grid) and 1 <= col <= len(grid[0]):
        return grid[row - 1][col - 1]
    return ""


def _platform(name):
    return "." if _OPS[name]["role"] in ("尖兵", "冲锋手", "铁卫") else "H"


def coverage(
    stage: str, row: int, col: int, direction: str, operator="克洛丝", elite=""
) -> list[tuple[int, int]]:
    """Road cells in the basic range only, ignoring skills and actual occupants."""
    name = _name(operator)
    if name not in _OPS or direction not in _DIRS or _tile(stage, row, col) != _platform(name):
        return []
    role = _OPS[name]["role"]
    advanced = bool(_elite(elite))
    # For each lane perpendicular to the attack vector, farthest forward cell.
    lengths = {
        "铁卫": (0,),
        "冲锋手": (1,),
        "尖兵": (1,),
        "中坚术师": (2, 3 if advanced else 2, 2),
        "扩散术师": (2, 2, 2) if advanced else (1, 2, 1),
    }.get(role, (3, 3, 3) if advanced else (2, 3, 2))
    dr, dc = _DIRS[direction]
    coords = []
    for side, end in enumerate(lengths, start=-(len(lengths) // 2)):
        for distance in range(end + 1):
            r = row + distance * dr + side * dc
            c = col + distance * dc - side * dr
            if _tile(stage, r, c) in (".", "_"):
                coords.append((r, c))
    return sorted(coords)


def _cell(point):
    return f"第{point[0]}行第{point[1]}列"


def _board(stage, board, profiles, question):
    r, c, d = (board.get(k) for k in ("row", "col", "direction"))
    who = _name(board.get("operator"))
    if who not in _OPS or d not in _DIRS or r is None or c is None:
        return _reply(
            "请在小地图确认本局干员、行列和朝向。预案不能证明她现在站在哪里。",
            _sources(stage),
            status="missing",
        )
    sources = _sources(stage, who)
    if _tile(stage, r, c) != _platform(who):
        return _reply(
            "标记与地图冲突。请核对普通关卡、行列，以及干员应站高台还是地面。", sources, status="conflict"
        )
    elite = profiles.get(who, {}).get("elite")

    def cells(direction):
        return set(coverage(stage, r, c, direction, who, elite))

    current = cells(d)
    ref = _MAPS[stage]["steps"][1]["direction"]
    requested = re.search(r"(?:改为|改成|改|转|换|朝|向|面向)(?:朝|向)?([上下左右])", question)
    other = requested[1] if requested and requested[1] != d else ref
    if other == d:
        other = {"上": "下", "下": "上", "左": "右", "右": "左"}[d]
    alt = cells(other)
    prefix = f"本局标记为{who}在{_cell((r, c))}朝{d}。"
    if _elite(elite) is None:
        prefix += "精英阶段未知，先按精英0保守示范。"
    text = prefix + f"基础范围覆盖{len(current)}格路面，仅把朝向换成{other}可覆盖{len(alt)}格。"
    for points, word in ((current - alt, "失去"), (alt - current, "新增")):
        if points:
            text += f"\n改朝{other}会{word}" + "、".join(_cell(p) for p in sorted(points)) + "。"
    if alt == current:
        text += "这两个朝向覆盖的路格相同。"
    text += "\n范围只表示几何覆盖，不含技能、实际目标、阻挡和治疗资格。"
    return _reply(
        text, sources, ["对照时固定同一名干员与站位，只改朝向。", "路格落在范围内，还需核对目标能否被选中。"]
    )


def _plan(stage, profiles, brief):
    data = _MAPS[stage]
    compare = data["steps"][1]
    r, c, d = compare["row"], compare["col"], compare["direction"]
    alt = "上" if d == "下" else "左"
    lost = sorted(set(coverage(stage, r, c, d)) - set(coverage(stage, r, c, alt)))
    fact = f"精英0克洛丝站{_cell((r, c))}，由朝{d}改朝{alt}会失去{_cell(lost[0])}的覆盖。"
    lines = [
        f"{stage} 普通「{data['name']}」战前预案。{data['lesson']}",
        "初始10费，部署上限8。每步先看剩余费用够不够支付卡面费用，括号为未计潜能等修正的参考费用。",
    ]
    used, gaps = [], []
    for i, step in enumerate(data["steps"], 1):
        role = step["role"]
        pool = _ROLES[role]
        chosen = next((x for x in pool if x not in used and x in profiles), None)
        if chosen:
            used.append(chosen)
            cost = _OPS[chosen]["cost"]
            phase = _elite(profiles[chosen].get("elite"))
            value = (
                cost[phase]
                if phase is not None and phase < len(cost)
                else "／".join(map(str, dict.fromkeys(cost)))
            )
            label = f"{chosen}（{value}费）"
        else:
            gaps.append(role)
            label = f"{role}缺口，可选" + "或".join(x for x in pool if x not in used)
        lines.append(
            f"{i}. {label} · {step['row']}行{step['col']}列朝{step['direction']}。"
            + ("" if brief else step["reason"])
        )
    if gaps:
        lines.append("缺口表示当前名单没有可分配人选，请先确认替补。翎羽通常只挡一人。")
    lines.append("朝向对照示例：" + fact)
    return _reply(
        "\n".join(lines),
        _sources(stage, "克洛丝", *used),
        [data["lesson"], fact, "初始部署费用为10，最多同时部署8名干员。"],
    )


def _inventory(text, material):
    # Ambiguous entries remain unknown. In particular 装置 and 全新装置 differ.
    prefix = r"(?<!新)" if material == "装置" else ""
    values = re.findall(
        prefix + re.escape(material) + r"\s*[xX×：:=]?\s*(\d{1,10}(?:\.\d{1,4})?)(?![\d.])\s*(万|[wW])?", text
    )
    if len(values) != 1:
        return None
    amount, unit = values[0]
    whole, _, fraction = amount.partition(".")
    return int(whole) * 10000 + int(fraction.ljust(4, "0")) if unit else int(whole)


def _module(question, profile, budget, deep):
    src = _sources("能天使")
    invalid_level = r"(?:[零四五六七八九十04-9]|\d{2,})\s*级"
    if re.search(r"MAR[- ]?(?![XY])[A-Z]", question.upper()) or re.search(
        rf"(?<![精英\d]){invalid_level}模组|(?:模组|MAR[- ]?[XY]|[XY]模)[想要从头升到至为开等只已经\s]{{0,12}}{invalid_level}",
        question,
        re.IGNORECASE,
    ):
        return _reply("当前只收录能天使 MAR-X、MAR-Y 的1至3级。", src, status="unsupported")
    target = re.search(r"([一二三123])级", question)
    level = _number(target[1]) if target else _number(profile.get("module_level")) or 1
    if level not in (1, 2, 3):
        return _reply("请确认模组等级为1、2或3。", src, status="conflict")
    facts = ["能天使的两个模组分支不能叠加。", "解锁要求精英2等级60并完成对应分支的任务。"]
    lines = [f"能天使 · 同为{level}级。对空优先看 MAR-X，持续接敌可看 MAR-Y。两条路线不能叠加。"]
    for key, mod in _MODULES.items():
        effects = mod["effects"]
        fact = key + " " + effects[0] + (effects[level - 1] if level > 1 else "")
        facts.append(fact)
        lines.append(fact)
        cost = Counter()
        for part in mod["materials"][:level]:
            cost.update(part)
        lines.append("从未解锁起累计需要" + "、".join(f"{k}×{v}" for k, v in cost.items()) + "。")
        if budget:
            have = {k: _inventory(budget, k) for k in cost}
            shortage = [
                f"{k}还差{v - have[k]}" for k, v in cost.items() if have[k] is not None and have[k] < v
            ]
            if shortage:
                lines.append("按从零解锁的预算，" + "、".join(shortage) + "，先暂缓。")
            elif None in have.values():
                lines.append("缺少部分材料数量，暂不判断够不够。")
            else:
                lines.append("从零计算的材料已够，仍须核对任务、信赖与已解锁进度。")
    lines.append(facts[1] + f"该等级要求信赖至少{[0, 50, 100][level - 1]}%。")
    if _elite(profile.get("elite")) != 2 or (_number(profile.get("level")) or 0) < 60:
        lines.append("档案尚未确认满足练度要求，先暂缓投入。")
    if not budget:
        lines.append("请补充卡关原因与资源余量。优先留出主队升级资源。")
    elif re.search("不够|不足|没有|紧张|短缺", budget):
        lines.append("资源偏紧，先暂缓模组，避免挤占主队升级预算。")
    if deep:
        lines.append("以上按潜能加成前比较，二、三级保留一级特性。已解锁部分不用重复支付。")
    return _reply("\n".join(lines), src, facts)


def _skills(question, name, profile, depth):
    op = _OPS[name]
    skills = op["skills"]
    src = _sources(name)
    explicit = re.search(r"(?:第?([一二三四五六七八九0-9])技能|(?:技能|S)\s*([0-9]))", question.upper())
    focus = _number(explicit[1] or explicit[2]) if explicit else None
    if focus is not None and not 1 <= focus <= len(skills):
        txt = f"{name}只有{len(skills)}个技能，没有第{focus}个技能。"
        if name == "克洛丝":
            txt = "普通克洛丝只有一个技能「二连射·自动」，没有二技能。二连射指一次连打两下，靠攻击积攒技力，满足条件会自动触发。请核对是否为异格。"
        return _reply(txt, src, status="conflict")
    phase = _elite(profile.get("elite"))
    current = _number(profile.get("skill"))
    rank = _number(profile.get("rank"))
    if (
        (rank and (rank > 7 or phase == 0 and rank > 4))
        or (current and (current > len(skills) or phase is not None and phase < current - 1))
        or (phase == 2 and op["stars"] == 3)
        or (_number(profile.get("mastery")) and (phase in (0, 1) or op["stars"] == 3))
    ):
        return _reply("档案中的精英阶段、技能或专精存在冲突。请先复查原始详情页。", src, status="conflict")
    lines = [name + " · " + op["role"] + "。" + op["tip"]]
    if "训使" in question:
        lines.insert(0, "干员名应写作「讯使」。")
    if name == "能天使" and re.search("留|等|一波|手动|时机", question):
        lines.insert(0, "想留到一波敌人再开，精英1解锁后可选二技能「扫射模式」。一技能和三技能都会自动触发。")
    if current:
        lines.append(f"档案标记携带技能{current}。")
    if rank:
        lines.append(f"档案技能等级为{rank}级。示例按技能7级未专精列出，不能直接套用到其他等级。")
    facts = [op["tip"]]
    for index, (title, recovery, trigger, effect, use, example) in enumerate(skills, 1):
        if focus and focus != index and not re.search("比较|区别|对比|和|还是|差别", question):
            continue
        fact = f"{name}技能{index}「{title}」精英{index - 1}解锁，{recovery}，{trigger}。{effect}"
        facts.append(fact)
        lock = "【尚未解锁】" if phase is not None and phase < index - 1 else ""
        lines.append(lock + fact + use)
        if depth == "深入" or re.search("技力|数值|消耗|持续|倍率|7级|七级|冷却", question):
            lines.append("技能7级未专精示例，技力" + example)
            facts.append(f"{title}技能7级未专精，技力" + example)
    if depth != "简明":
        lines.append("自动回复靠时间，攻击回复靠出手。手动技能攒够技力可以留着，自动技能满足条件就会发动。")
    return _reply("\n".join(lines), src, facts)


def _training(question, profiles, named, budget):
    if re.search("扛不住|倒下|暴毙|前排|拦不住", question):
        priorities, goal = ["米格鲁", "蛇屠箱", "芙蓉", "安赛尔"], "先稳住前排和治疗，暂缓额外输出"
    elif re.search("费用|下不去|回费", question):
        priorities, goal = ["芬", "讯使", "翎羽"], "优先开局先锋，暂缓高费输出"
    else:
        priorities, goal = (
            ["克洛丝", "杰西卡", "能天使", "芬", "米格鲁", "芙蓉"],
            "若卡在对空，先看速射手，暂缓不影响当前关卡的模组",
        )
    candidates = named or [x for x in dict.fromkeys(priorities + list(profiles)) if x in profiles][:3]
    if not candidates:
        return _reply(
            "请先确认已有干员、精英阶段、等级和材料上限，再说说卡在开局、对空还是前排。", status="missing"
        )
    lines = [goal + "。以下只算单次精英化材料，需先达到本阶段满级，升级消耗另算。"]
    facts = ["先找出卡关原因，再核对精英阶段和材料。"]
    feasible = []
    for name in candidates:
        phase = _elite(profiles.get(name, {}).get("elite"))
        stars = _OPS[name]["stars"]
        table = _DATA["promotion"]["三星" if stars == 3 else name]
        if stars == 3 and re.search("精(?:英)?[2二]", question):
            lines.append(name + "是三星干员，不能精英2或专精。")
            continue
        if phase is not None and phase >= len(table):
            lines.append(name + "已到最高精英阶段，可检查技能等级。")
            continue
        index = phase if phase is not None else 0
        if re.search("精(?:英)?[2二]", question):
            index = 1
        cost = table[index]
        needed = {3: [40], 4: [45, 60], 5: [50, 70], 6: [50, 80]}[stars][index]
        fact = (
            f"{name}从精英{index}等级{needed}升精英{index + 1}需要"
            + "、".join(f"{key}×{amt}" for key, amt in cost.items())
            + "。"
        )
        facts.append(fact)
        level = _number(profiles.get(name, {}).get("level"))
        gaps = []
        if phase != index or level != needed:
            gaps.append("请先核对或补足练度")
        for key, amt in cost.items():
            have = _inventory(budget, key)
            if have is None:
                gaps.append(key + "未确认")
            elif have < amt:
                gaps.append(f"{key}还差{amt - have}")
        if not gaps:
            feasible.append(name)
        lines.append(fact + ("、".join(gaps) + "，先暂缓。" if gaps else "本项材料和等级已满足。"))
    if feasible:
        lines.append("若符合这次卡点，可优先考虑" + feasible[0] + "，支付后其他候选需重新核算余额。")
    if not budget:
        lines.append("请补充材料余量，再判断哪一项负担得起。")
    return _reply("\n".join(lines), _sources(*candidates), facts)


def _review(context, question, stage):
    events = ("菜单", "干员详情", "战前", "战斗", "暂停", "结算", "未知")
    history = [e for e in context.get("history", []) if e in events]
    event = context.get("event")
    if event in events and (not history or event != history[-1]):
        history.append(event)
    observed = " → ".join(history) or "未提供阶段"
    lines = ["本局阶段记录：" + observed + "。"]
    if re.search("漏|倒下|失败|输了|没过", question):
        lines.append("玩家补充：提到了异常结果，尚未从过程画面核实。")
    if set(history) == {"结算"}:
        lines.append("只有结算记录，无法判断漏怪原因。")
    else:
        lines.append("阶段顺序不能证明胜负、漏怪或某一箭的目标。")
    lines.append("待验证：敌人经过时是否在射程内，前排是否已经挡满？")
    lines.append("下局实验：保留第一只敌人经过时的暂停图，固定阵容和位置，只改一个朝向，再比较同一路格。")
    return _reply("\n".join(lines), _sources(stage), status="missing")


def _rate(question, heal):
    label = "有效治疗量" if heal else "实际总伤害"
    desc = (
        "每秒有效治疗量等于实际恢复的生命除以秒数，排除溢出治疗。"
        if heal
        else "每秒伤害（DPS）等于一段时间内实际总伤害除以秒数。"
    )
    example = "例如10秒内" + (
        "实际恢复800点，平均每秒恢复80点。" if heal else "造成1200点伤害，平均每秒120点。"
    )
    duration = re.search(r"(-?\d+(?:\.\d+)?)\s*秒", question)
    total = re.search(
        (r"(?:有效治疗量?|实际恢复)" if heal else r"(?:实际总伤害|总伤害|造成)")
        + r"\s*[为是了=:：]?\s*(\d+(?:\.\d+)?)",
        question,
    )
    if (duration and len(duration[1]) > 18) or (total and len(total[1]) > 18):
        return _reply("数值超出可计算范围。", status="unsupported")
    if duration and float(duration[1]) <= 0:
        return _reply(desc + "统计时长必须大于零。", status="conflict")
    if duration and total:
        value = float(total[1]) / float(duration[1])
        return _reply(
            f"{desc}按你给的{label}计算，{total[1]} ÷ {duration[1]} ≈ {value:.2f} 点/秒。",
            facts=[desc, example],
        )
    if duration or total:
        return _reply(desc + "请同时提供正数秒数和" + label + "。", status="missing")
    return _reply(desc + example, facts=[desc, example])


def answer(question: str, context: dict) -> dict:
    """Resolve a single explicit intent against a caller-owned local snapshot."""
    q = question.strip().replace("－", "-").replace("–", "-")
    profiles = {_name(p.get("name")): p for p in context.get("roster", []) if _name(p.get("name")) in _OPS}
    selected = _name(context.get("operator"))
    named = [x for x in OPERATORS if x.split("（")[0] in q or x == "讯使" and "训使" in q]
    who = named[0] if named else selected
    stage = context.get("stage", "")
    requested = re.findall(r"(?<![A-Za-z0-9])(?:[A-Za-z]+-?)?\d+-\d+(?!\d)", q)
    budget = str(context.get("budget", ""))[:1000]
    depth = context.get("depth", "标准")
    if not q:
        return _reply("请说说想了解的技能、关卡或这一局的问题。", status="missing")
    if len(q) > 1000:
        return _reply("请把问题缩短到1000字以内。", status="unsupported")
    if re.search("剧情|剧透|结局|后续故事", q):
        return _reply("这里先讲战斗规则，不透露剧情。", status="unsupported")
    if re.search(
        "异格|寒芒|能天使·|新约能天使|历阵锐枪|涤火|芙蓉·|濯尘|纯烬|近卫阿米娅|医疗阿米娅|阿米娅.{0,2}(近卫|医疗)",
        q,
    ):
        return _reply("当前只覆盖名单中的原版形态，阿米娅仅覆盖术师。请核对干员全名。", status="unsupported")
    subject = re.match(
        r"^(?:请问|介绍一下|讲讲)?([一-龥A-Za-z·]{2,10}?)(?:的|有几个|第)?[一二三123]?(?:技能|模组|专精|精英化|[sS]\d)",
        q,
    )
    if (
        not named
        and subject
        and not re.search(
            "这个|她|他|当前|干员|什么|那个|留|一二|二三|第一|第二|第三|使用|放|开启|怎么开|哪一|时机|等|释放|有几个|哪个|哪个|怎么|带|选|比较|讲|介绍|一波|手动|自动|几个|区别|我的|攻击|回复|等级|哪种",
            subject[1],
        )
    ):
        return _reply("暂时无法确认这名干员。请使用名单中的全名或先选择干员再问。", status="unsupported")
    if re.search("突袭|磨难|危机合约|集成战略|肉鸽|活动关", q) or any(s not in STAGES for s in requested):
        return _reply("只收录普通主线1-4与1-7，请确认关卡和难度。", status="unsupported")
    if requested and (len(set(requested)) > 1 or stage and stage != requested[0]):
        return _reply("提问与当前选择的关卡不一致。请先切换并确认普通难度，再看格位。", status="conflict")
    if re.search("复盘|结算|为什么漏|怎么漏|为什么输|哪里错|为什么失败", q):
        return _review(context, q, stage)
    if re.search("DPS|每秒伤害|秒伤|总伤害", q, re.IGNORECASE):
        return _rate(q, False)
    if re.search("HPS|每秒治疗|每秒恢复|治疗速度|治疗量怎么算|奶量怎么算|有效治疗", q, re.IGNORECASE):
        return _rate(q, True)
    if re.search("模组|MAR[- ]?[XY]|[XY]模", q, re.IGNORECASE) and not re.search("先培养谁", q):
        if named and "能天使" not in named:
            return _reply("当前只有能天使收录了两条模组路线，无法比较其他干员的模组。", status="unsupported")
        return _module(q, profiles.get("能天使", {}), budget, depth == "深入")
    board_question = re.search(
        "覆盖|朝向|朝哪|朝[上下左右]|向[上下左右]|没打到|打不到|射程|范围|站位对比|转向", q
    )
    if (
        re.search("培养|养成|养谁|练谁|先练|先升|资源|材料|精英化|精[一二12]|怎么练|值得练", q)
        and not board_question
        and "技能" not in q
    ):
        return _training(q, profiles, named or ([who] if who in _OPS and "谁" not in q else []), budget)
    plan_question = re.search(
        "摆|布阵|站位|战前|预案|部署|上谁|怎么放|放哪|格位|顺序|怎么过|怎么打|攻略|震撼装置|替补", q
    )
    if (board_question or plan_question or requested) and not re.search(
        "技能|选敌|优先攻击|先打谁|优先打谁", q
    ):
        if stage not in STAGES:
            return _reply("请先确认普通主线1-4或1-7，再讨论具体格位。", status="missing")
        if board_question and not re.search("战前|预案|怎么摆|布阵", q):
            board = context.get("board") or {}
            if named and board and _name(board.get("operator")) not in named:
                return _reply("提问的干员和标记不一致，请先确认站位。", status="conflict")
            if not board and re.search("没打到|打不到", q):
                return _reply(
                    "先核对干员所在格、朝向和敌人的位置，再检查敌人能否被选中。缺少这些证据，暂时不能判断这一击。",
                    _sources(stage),
                    status="missing",
                )
            return _board(stage, board, profiles, q)
        return _plan(stage, profiles, depth == "简明")
    if re.search("选敌|选目标|先打|优先打|优先攻击|对空|空中|飞机|无人机|为什么打|攻击顺序|目标顺序", q):
        facts = [
            "先看目标是否在射程内、能否被攻击，再比较优先级。",
            "克洛丝、能天使、杰西卡是速射手，通常优先攻击可选的空中目标。",
        ]
        if who in _OPS and _OPS[who]["role"] == "铁卫":
            facts.append("铁卫应先检查自己阻挡的敌人。")
        return _reply(
            "".join(facts) + "若缺当时位置与敌人状态，就不能断定某一箭打了谁。",
            _sources("克洛丝", "能天使", "杰西卡", who),
            facts,
        )
    if re.search("阻挡|挡几|挡多少|挡二|挡三", q):
        facts = [
            "阻挡数表示通常能同时拦住多少名普通敌人。",
            "翎羽挡一，芬和讯使挡二，米格鲁和蛇屠箱通常挡三。",
            "有些目标需要更多阻挡数，满员后就可能漏过去。",
        ]
        return _reply("".join(facts), _sources("翎羽", "芬", "讯使", "米格鲁", "蛇屠箱"), facts)
    if re.search("什么是技力|技力是什么|自动回复和攻击回复|什么是攻击回复|什么是自动回复", q):
        facts = [
            "技力是发动技能要攒的点数。",
            "自动回复随时间积攒，攻击回复需要出手。",
            "触发是另一回事，手动可以等，自动在条件满足后就会开。",
        ]
        return _reply("".join(facts), _sources("能天使"), facts)
    if (
        re.search(
            "技能|怎么开|一波|手动|自动|专精|怎么用|介绍|讲讲|连射|模式|技力|怎么选|带哪个|带什么|[sS][1-9]",
            q,
        )
        or q in OPERATORS
    ):
        if len(named) > 1:
            return _reply("请先指定一名干员，再比较她的各个技能。", status="missing")
        if who not in _OPS:
            return _reply("请先选定干员及形态，才能核对技能。", status="missing")
        if re.search("专精|专三", q) and _OPS[who]["stars"] == 3:
            return _reply(f"{who}是三星干员，技能最高7级，不能专精。", _sources(who), status="conflict")
        return _skills(q, who, profiles.get(who, {}), depth)
    return _reply("这条问题暂时没有可核对的资料。可以问技能、选敌、养成、摆位或复盘。", status="unsupported")


_BUILTIN = _DATA


def _unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("资料包含重复字段")
    return result


def _check_shape(value, spec):
    if type(value) is not type(spec):
        raise ValueError("资料字段类型错误")
    if isinstance(spec, dict):
        if value.keys() != spec.keys():
            raise ValueError("资料字段、干员或关卡不匹配")
        for key, child in spec.items():
            _check_shape(value[key], child)
    elif isinstance(spec, list):
        if len(value) != len(spec):
            raise ValueError("资料条目数量不匹配")
        for current, child in zip(value, spec):
            _check_shape(current, child)
    elif isinstance(spec, str):
        if (
            not value.strip()
            or len(value) > 300
            or not value.isprintable()
            or re.search(r"[<>]|://|www\.", value, re.IGNORECASE)
        ):
            raise ValueError("资料文字为空、超长或含非法字符")
    elif isinstance(spec, int) and not 1 <= value <= 100_000_000:
        raise ValueError("资料数值超出范围")


def _read_pack(path):
    with Path(path).open("rb") as stream:
        content = stream.read(256 * 1024 + 1)
    if len(content) > 256 * 1024:
        raise ValueError("教学资料超过256 KiB")
    try:
        data = json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_pairs)
    except RecursionError as exc:
        raise ValueError("资料层级过深") from exc
    _check_shape(data, _BUILTIN)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", data["version"]):
        raise ValueError("版本号格式错误")
    if data["legend"] != _BUILTIN["legend"]:
        raise ValueError("图例与规则不匹配")
    for code, stage in data["stages"].items():
        base = _BUILTIN["stages"][code]
        if stage["grid"] != base["grid"]:
            raise ValueError("当前规则不允许改变地形")
        for step, original in zip(stage["steps"], base["steps"]):
            if any(step[key] != original[key] for key in ("role", "row", "col", "direction")):
                raise ValueError("预案位置、职业或朝向与规则不匹配")
    for name, op in data["operators"].items():
        if any(op[key] != _BUILTIN["operators"][name][key] for key in ("stars", "role")):
            raise ValueError("星级或分支与规则不匹配")
        if max(op["cost"]) > 99:
            raise ValueError("费用异常")
        for skill in op["skills"]:
            if skill[1] not in ("自动回复", "攻击回复") or skill[2] not in ("自动触发", "手动触发"):
                raise ValueError("不支持的技力回复或触发类型")
    return data


def validate_knowledge(path: str | Path) -> str:
    """Structural validation only. Trust and factual review belong to the caller."""
    return _read_pack(path)["version"]


def load_knowledge(path: str | Path | None = None) -> str:
    """Switch only between sessions, at worker start, before answering requests."""
    global _DATA, _OPS, _MAPS, _MODULES, VERSION
    data = _BUILTIN if path is None else _read_pack(path)
    _DATA, _OPS, _MAPS, _MODULES, VERSION = (
        data,
        data["operators"],
        data["stages"],
        data["modules"],
        data["version"],
    )
    return VERSION
