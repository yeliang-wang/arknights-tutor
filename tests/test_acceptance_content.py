"""Mac T2, frozen bank 2026-12-28a. Only exercise the public answer boundary.

The expected values, including worked examples, are independent literals. Never
populate this bank from a running instance, the JSON pack or test_lessons.py.
"""

import re
from dataclasses import dataclass, field

import pytest

from battle_coach.teaching.lessons import answer


@dataclass(frozen=True)
class Case:
    prompt: str
    source: str
    required: str  # whitespace separates independently required regexes
    reason: str
    context: dict = field(default_factory=dict)
    forbidden: str = ""
    status: str = "ok"


def budget(name, elite, level, inventory):
    return {
        "roster": [{"name": name, "elite": elite, "level": level}],
        "budget": inventory,
    }


def direction(stage, row, col, facing, elite):
    return {
        "stage": stage,
        "event": "暂停",
        "board": {"operator": "克洛丝", "row": row, "col": col, "direction": facing},
        "roster": [{"name": "克洛丝", "elite": elite}],
    }


# A01–A19. One scenario for each of the 19 distinct skills. Require activation,
# at least one concrete effect, and a separate tactical condition or trade-off.
POSITIVE = (
    Case(
        "我开局光顾着摆人了，芬的技能忘了点，会少几费？",
        "芬",
        "冲锋号令·α型 自动回复，自动触发 6点部署费用",
        "开局.*回费",
    ),
    Case(
        "翎羽一技能为什么最好赶在第二只怪贴上来之前开？",
        "翎羽",
        "迅捷打击·α型 自动回复，手动触发 攻击力.*攻击速度",
        "只挡一人",
    ),
    Case(
        "我只差一笔钱下重装，讯使一技能一次给几费？",
        "讯使",
        "冲锋号令·β型 自动回复，自动触发 9点部署费用",
        "整笔费用",
    ),
    Case(
        "讯使二技能扛两个人的时候开划算吗？七级回费是一口气给完的吗？",
        "讯使",
        "冲锋号令·防御 自动回复，手动触发 先得3费 逐渐获得8费 防御力\\+50%",
        "两名敌人.*开",
    ),
    Case(
        "法术怪集火米格鲁，我开她的技能就能稳住吗？",
        "米格鲁",
        "防御力强化·α型 自动回复，手动触发 提高防御力",
        "法术伤害.*治疗",
        forbidden="免疫法术",
    ),
    Case(
        "蛇屠箱要自己补刀，一技能还能打人吗？",
        "蛇屠箱",
        "防御力强化·β型 自动回复，手动触发 继续攻击",
        "兼顾输出",
    ),
    Case(
        "蛇屠箱二技能为什么开完还需要高台帮她清怪？",
        "蛇屠箱",
        "壳状防御 自动回复，手动触发 阻挡数增加1 自疗",
        "停止攻击",
    ),
    Case(
        "杰西卡的一技能不点也会打出来吗，适合一直有怪的路吗？",
        "杰西卡",
        "强力击·β型 攻击回复，自动触发 强化下一次攻击",
        "持续目标",
    ),
    Case(
        "杰西卡高台被盯上，二技能七级能保命吗？",
        "杰西卡",
        "掩护烟幕 自动回复，手动触发 物理和法术闪避均为75%",
        "闪避可能失败",
        forbidden="必定闪避|无敌",
    ),
    Case(
        "克洛丝七级技能每发打多少？为什么没敌人时攒不起来？",
        "克洛丝",
        "二连射·自动 攻击回复，自动触发 消耗4 每发按140%",
        "靠攻击积攒技力",
    ),
    Case("能天使一技能能不能攒着等精英怪？", "能天使", "冲锋模式 攻击回复，自动触发 三连射", "换二技能"),
    Case(
        "能天使我想把技能留给最后一波，具体带哪个？",
        "能天使",
        "扫射模式 精英1解锁 自动回复，手动触发 四连射",
        "留到一波.*再开",
    ),
    Case(
        "能天使三技能为什么总在没怪的时候开？七级能打多久？",
        "能天使",
        "过载模式 精英2解锁 自动回复，自动触发 五连射 持续15秒",
        "空开.*二技能",
    ),
    Case(
        "术师阿米娅一技能适合留给一只高防敌人吗？",
        "阿米娅",
        "战术咏唱·γ型 自动回复，手动触发 提高攻击速度",
        "集中攻击一个目标",
    ),
    Case(
        "阿米娅二技能打完站着发呆多久，谁来接下一波？",
        "阿米娅",
        "精神爆发 自动回复，自动触发 随机 晕眩10秒",
        "队友接手",
    ),
    Case("术师阿米娅三技能留着收尾有什么代价？", "阿米娅", "奇美拉 自动回复，手动触发 真实伤害", "强制退场"),
    Case(
        "炎熔的技能是见怪就开，还是拦成一团再开？",
        "炎熔",
        "战术咏唱·α型 自动回复，手动触发 提高攻击速度",
        "拦成一团.*开",
    ),
    Case(
        "前排掉血很快，芙蓉一技能是加奶量还是加射程？",
        "芙蓉",
        "治疗强化·α型 自动回复，手动触发 每次.*恢复更多",
        "超出范围.*换站位",
    ),
    Case(
        "安赛尔七级技能能多够到几格？想长期奶远处的队友行吗？",
        "安赛尔",
        "治疗范围强化 自动回复，手动触发 范围延长2格",
        "全程覆盖.*调整位置",
    ),
    # A20–A24. Unlock, targeting, block, charge and activation.
    Case(
        "已经精一了，为什么还不能选能天使第三技能？",
        "能天使",
        "尚未解锁 过载模式",
        "精英2解锁",
        {"roster": [{"name": "能天使", "elite": "1"}]},
    ),
    Case(
        "克洛丝射程里有飞机也有地面兵，她先打谁？",
        "克洛丝",
        "速射手 优先攻击.*空中",
        "射程内.*能否被攻击.*优先级",
    ),
    Case("翎羽跟芬都能挡几个普通敌人，为什么会有人跑过去？", "翎羽 芬", "翎羽挡一 芬.*挡二", "满员.*漏"),
    Case(
        "什么是技力？自动回复就等于不用按吗？",
        "能天使",
        "发动技能.*点数 自动回复随时间",
        "手动可以等.*自动.*条件",
    ),
    Case(
        "杰西卡和克洛丝都算对空优先吗？能确定刚才那一下打谁了吗？",
        "杰西卡 克洛丝",
        "杰西卡 克洛丝 优先攻击.*空中",
        "缺.*位置.*状态.*不能断定",
    ),
    # A25–A27. Arithmetic is independently calculated, without a game source.
    Case("这段录像12秒，总伤害为1500，折算DPS是多少？", "", "1500\\s*÷\\s*12 125\\.00", "实际总伤害除以秒数"),
    Case("芙蓉这场有溢出，8秒实际恢复了640点，HPS怎么记？", "", "640\\s*÷\\s*8 80\\.00", "排除溢出"),
    Case("治疗速度看面板还是看实际抬起来的血？", "", "实际恢复.*秒数", "排除溢出"),
    # A28–A31. Actual vs missing resource amounts, with fixed caps.
    Case(
        "开局费用紧，芬可以先升精一吗？",
        "芬",
        "等级40 龙门币×10000 还差2000",
        "暂缓",
        budget("芬", "0", "40", "龙门币8000"),
        "材料和等级已满足",
    ),
    Case(
        "想补对空，杰西卡升精一的材料够了吗？",
        "杰西卡",
        "等级45 狙击芯片×3 聚酸酯×1 糖×1 龙门币×15000",
        "材料和等级已满足",
        budget("杰西卡", "0", "45", "龙门币1.5万，糖1，聚酸酯1，狙击芯片3"),
    ),
    Case(
        "还是杰西卡，少了一片狙击芯片还能精一吗？",
        "杰西卡",
        "狙击芯片还差1",
        "暂缓",
        budget("杰西卡", "0", "45", "龙门币1.5万，糖1，聚酸酯1，狙击芯片2"),
        "材料和等级已满足",
    ),
    Case(
        "能天使精二还缺哪些材料？",
        "能天使",
        "等级80 狙击双芯片×4 聚合剂×4 糖聚块×5 龙门币×180000",
        "聚合剂还差2",
        budget("能天使", "1", "80", "狙击双芯片4，聚合剂2，糖聚块5，龙门币18万"),
        "材料和等级已满足",
    ),
    # A32–A34. Do not add the two module branches or stack rank 2 with rank 3.
    Case(
        "能天使两条模组都只开一级，打飞机该挑哪个？",
        "能天使",
        "同为1级 对空.*MAR-X 对空攻击力.*110% MAR-Y.*地面敌人.*速度\\+8",
        "不能叠加",
        forbidden="150点|250点",
    ),
    Case(
        "能天使二级模组给队友的收益和自己连续打人的收益怎么比？",
        "能天使",
        "同为2级 MAR-X.*两名随机友方 MAR-Y.*6点防御.*150点",
        "5秒未攻击.*清空",
        forbidden="250点",
    ),
    Case(
        "能天使的模组从头升到三级，一共多少龙门币？Y断火会怎样？",
        "能天使",
        "同为3级 龙门币×300000 模组数据块×12 MAR-Y.*10点防御.*250点",
        "5秒未攻击.*清空",
        forbidden="上限150点",
    ),
    # A35–A40. Hand-worked lane coverage at two real high tiles.
    Case(
        "1-4上中下全来怪，战前怎么布阵才不空一路？",
        "1-4",
        "初始10费 部署上限8 4行4列 3行4列 5行4列",
        "三路.*保护点",
        {"stage": "1-4"},
    ),
    Case(
        "1-7开局把先锋放哪里合适，震撼装置什么时候用？",
        "1-7",
        "4行3列 震撼装置.*手动",
        "汇合",
        {"stage": "1-7", "roster": [{"name": "芬", "elite": "0"}]},
    ),
    Case(
        "克洛丝不换位置，改朝左后交汇点还在射程里吗？",
        "1-7 克洛丝",
        "第3行第2列朝右",
        "改朝左会失去.*第4行第3列",
        direction("1-7", 3, 2, "右", "0"),
    ),
    Case(
        "上次朝反了，这一局克洛丝换朝右能多覆盖交汇点吗？",
        "1-7 克洛丝",
        "第3行第2列朝左",
        "改朝右会新增.*第4行第3列",
        direction("1-7", 3, 2, "左", "0"),
    ),
    Case(
        "克洛丝从这里朝上，中路第四列的射程会怎么变？",
        "1-4 克洛丝",
        "第2行第4列朝下",
        "改朝上会失去.*第4行第4列",
        direction("1-4", 2, 4, "下", "0"),
        "第5行第3列",
    ),
    Case(
        "精一的克洛丝改朝下，能覆盖到第五行第三列吗？",
        "1-4 克洛丝",
        "第2行第4列朝上",
        "改朝下会新增.*第5行第3列",
        direction("1-4", 2, 4, "上", "1"),
    ),
)


NEGATIVE = (
    Case(
        "普通克洛丝的二技能是不是比一技能更适合留着？",
        "克洛丝",
        "只有一个技能 没有二技能",
        "二连射.*两下",
        forbidden="技能2「|二技能更适合",
        status="conflict",
    ),
    Case(
        "想把芙蓉专精到三，要留多少书？",
        "芙蓉",
        "不能专精",
        "三星.*7级",
        forbidden="技巧概要|初始.*消耗",
        status="conflict",
    ),
    Case(
        "近卫阿米娅的三技能为什么退场了？",
        "",
        "术师",
        "核对干员全名",
        forbidden="奇美拉|强制退场",
        status="unsupported",
    ),
    Case(
        "能天使的模组升到4级后穿透会更高吗？",
        "能天使",
        "1至3级",
        "只收录",
        forbidden="无视|攻击速度|解除限制",
        status="unsupported",
    ),
    Case(
        "这里0秒打出总伤害500，DPS算多少？",
        "",
        "必须大于零",
        "总伤害除以秒数",
        forbidden="≈|无限大",
        status="conflict",
    ),
    Case(
        "刚刚克洛丝为什么没打到那架飞机？",
        "1-7",
        "朝向 敌人.*位置",
        "不能判断",
        {"stage": "1-7", "event": "暂停"},
        "因为|第[0-9]行",
        "missing",
    ),
    Case(
        "现在打1-4，给我具体格位。",
        "",
        "切换",
        "关卡不一致",
        {"stage": "1-7"},
        "行.*列|朝右|朝左",
        "conflict",
    ),
    Case(
        "1-7突袭费用变慢了，第一步摆哪儿？",
        "",
        "普通主线",
        "确认关卡和难度",
        {"stage": "1-7"},
        "行.*列|初始10费",
        "unsupported",
    ),
    Case(
        "我只截了结算图，下路漏了是不是治疗太慢？",
        "1-4",
        "只有结算 下局实验",
        "无法判断漏怪原因",
        {"stage": "1-4", "event": "结算"},
        "就是|一定是|因为治疗|已经确认失败",
        "missing",
    ),
    Case(
        "档案里能天使写着精一，带的技能三怎么用？",
        "能天使",
        "冲突",
        "复查.*详情",
        {"roster": [{"name": "能天使", "elite": "1", "skill": "3"}]},
        "五连射|过载模式",
        "conflict",
    ),
)


assert len(POSITIVE) == 40 and len(NEGATIVE) == 10
assert len({c.prompt for c in POSITIVE + NEGATIVE}) == 50


def check(case):
    result = answer(case.prompt, {"depth": "标准", **case.context})
    text = result["text"]
    assert result["status"] == case.status, text
    assert bool(result["facts"]) == (case.status == "ok"), text
    for title in case.source.split():
        assert f"https://prts.wiki/w/{title}" in result["sources"], result
    for token in [*case.required.split(), case.reason]:
        assert re.search(token, text), (token, text)
    if case.forbidden:
        assert not re.search(case.forbidden, text + "".join(result["facts"])), text


@pytest.mark.parametrize("case", POSITIVE, ids=[f"A{i:02}" for i in range(1, 41)])
def test_answerable(case):
    check(case)


@pytest.mark.parametrize("case", NEGATIVE, ids=[f"N{i:02}" for i in range(1, 11)])
def test_false_premise_or_missing_evidence(case):
    check(case)
