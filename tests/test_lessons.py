import json
from pathlib import Path

import pytest

from battle_coach.teaching import lessons as l


def ask(question, **ctx):
    return l.answer(question, {"operator": "克洛丝", "stage": "1-7", **ctx})


@pytest.mark.parametrize(
    "name,titles",
    [
        ("芬", ["冲锋号令·α型"]),
        ("翎羽", ["迅捷打击·α型"]),
        ("讯使", ["冲锋号令·β型", "冲锋号令·防御"]),
        ("米格鲁", ["防御力强化·α型"]),
        ("蛇屠箱", ["防御力强化·β型", "壳状防御"]),
        ("杰西卡", ["强力击·β型", "掩护烟幕"]),
        ("克洛丝", ["二连射·自动"]),
        ("能天使", ["冲锋模式", "扫射模式", "过载模式"]),
        ("阿米娅（术师）", ["战术咏唱·γ型", "精神爆发", "奇美拉"]),
        ("炎熔", ["战术咏唱·α型"]),
        ("芙蓉", ["治疗强化·α型"]),
        ("安赛尔", ["治疗范围强化"]),
    ],
)
def test_skills(name, titles):
    assert name in l.OPERATORS
    result = ask("带哪个技能？", operator=name, depth="深入")
    assert result["status"] == "ok" and result["sources"] and result["facts"]
    assert result["text"].count("技能7级未专精") == len(titles)
    for number, title in enumerate(titles, 1):
        response = ask(f"{name}第{number}技能怎么开？")
        assert f"「{title}」精英{number - 1}解锁" in response["text"]
    assert ask(f"{name}第{len(titles) + 1}技能")["status"] == "conflict"


def test_examples_and_conflicts():
    assert len(l.OPERATORS) == 12
    assert "只有一个技能" in ask("克洛丝的二技能怎么开？")["text"]
    assert "攻击回复" in ask("克洛丝技能")["text"]
    assert "75%" in ask("杰西卡二技能7级")["text"]
    assert "自动触发" in ask("阿米娅二技能")["text"]
    assert "强制退场" in ask("阿米娅三技能")["text"]
    assert "停止攻击" in ask("蛇屠箱二技能")["text"]
    assert "扫射模式" in ask("想留到一波再开", operator="能天使")["text"]
    assert "尚未解锁" in ask("能天使三技能", roster=[{"name": "能天使", "elite": "精一"}])["text"]
    assert ask("能天使技能", roster=[{"name": "能天使", "elite": "1", "skill": "3"}])["status"] == "conflict"
    assert ask("克洛丝专精")["status"] == "conflict"
    assert "讯使" in ask("训使的技能")["text"]
    assert "能否被攻击" in ask("克洛丝先打谁")["text"]
    assert "自动回复" in ask("什么是技力")["text"]
    assert "挡二" in ask("阻挡数是什么")["text"]


@pytest.mark.parametrize(
    "question,status",
    [
        ("", "missing"),
        ("突袭1-7怎么摆？", "unsupported"),
        ("1-4怎么摆", "conflict"),
        ("剧情会怎样", "unsupported"),
        ("寒芒克洛丝技能", "unsupported"),
        ("医疗阿米娅技能", "unsupported"),
        ("1-9布阵", "unsupported"),
        ("为什么没打到？", "missing"),
        ("克洛丝模组", "unsupported"),
        ("怎么改电脑密码", "unsupported"),
        ("没选关怎么过", "missing"),
    ],
)
def test_no_fact_fallback(question, status):
    result = ask(question, stage="" if "没选关" in question else "1-7")
    assert result["status"] == status and not result["facts"]


def test_modules_level_and_budget():
    answer = ask("能天使3级模组怎么选？", budget="龙门币 30万 模组数据块 11")
    for text in ("MAR-X", "MAR-Y", "250点", "还差1", "龙门币×300000", "不能叠加", "100%"):
        assert text in answer["text"]
    assert "150点" in ask("能天使2级模组")["text"]
    assert "250点" not in ask("模组怎么选？")["text"]
    assert "烧结核凝晶" in ask("模组怎么选？")["text"]


def test_resource_change():
    profile = [{"name": "能天使", "elite": "0", "level": "50"}]
    budget = "龙门币3万 固源岩12 酮凝集4 狙击芯片"
    yes = ask("先培养谁？", roster=profile, budget=budget + "5")
    no = ask("先培养谁？", roster=profile, budget=budget + "4")
    assert "材料和等级已满足" in yes["text"]
    assert "狙击芯片还差1" in no["text"]
    assert yes["facts"] == no["facts"]
    assert ask("先培养谁？")["status"] == "missing"
    assert (
        "龙门币还差5000" in ask("先培养谁？", roster=[{"name": "芬"}], budget="龙门币 5000，芯片 0")["text"]
    )


def test_rates_without_private_carryover():
    assert "120.00" in ask("10秒总伤害1200，DPS多少")["text"]
    assert "80.00" in ask("10秒有效治疗800，HPS")["text"]
    assert "溢出" in ask("治疗速度")["text"]
    assert ask("0秒总伤害30")["status"] == "conflict"
    assert ask("总伤害50")["status"] == "missing"
    for question in ("技能", "模组", "怎么摆", "复盘", "DPS"):
        result = ask(
            question + "私人内容", history=["私人内容"], budget="私人内容", roster=[{"name": "私人内容"}]
        )
        assert "私人内容" not in str(result)


@pytest.mark.parametrize(
    "stage,row,col,a,b,lost", [("1-7", 3, 2, "右", "左", (4, 3)), ("1-4", 2, 4, "下", "上", (4, 4))]
)
def test_map_and_direction_comparison(stage, row, col, a, b, lost):
    game = l.stage_map(stage)
    assert len(game["grid"]) == 7 and all(len(r) == 11 for r in game["grid"])
    assert set("".join(game["grid"])) <= game["legend"].keys()
    assert len({(s["row"], s["col"]) for s in game["steps"]}) == len(game["steps"]) <= 8
    for step in game["steps"]:
        expected = "." if step["role"] in ("先锋", "近战", "重装") else "H"
        assert game["grid"][step["row"] - 1][step["col"] - 1] == expected
    assert lost in l.coverage(stage, row, col, a)
    assert lost not in l.coverage(stage, row, col, b)
    for d, effect in [(a, "失去"), (b, "新增")]:
        board = {"row": row, "col": col, "operator": "克洛丝", "direction": d}
        result = ask("朝向覆盖？", stage=stage, board=board)
        assert effect in result["text"] and f"第{lost[0]}行第{lost[1]}列" in result["text"]
        assert ask("朝向覆盖？", stage=stage, board={**board, "row": 1})["status"] == "conflict"
    game["steps"].clear()
    assert l.stage_map(stage)["steps"]


def test_range_shape_and_plan():
    assert (5, 3) not in l.coverage("1-4", 2, 4, "下", "克洛丝", "精0")
    assert (5, 3) in l.coverage("1-4", 2, 4, "下", "克洛丝", "精英1")
    assert l.coverage("1-7", 4, 4, "下", "芬") == []
    assert l.stage_map("1-7")["grid"][3][3] == "E"
    assert l.stage_map("1-4")["grid"].count("B.........R") == 3
    assert l.stage_map("unknown")["grid"] == []
    assert "缺口" in ask("怎么摆位？")["text"]
    plan = ask("怎么摆位？", roster=[{"name": x} for x in l.OPERATORS if x != "克洛丝"])
    assert "杰西卡" in plan["text"] and "缺口" not in plan["text"]


def test_review_without_evidence():
    result = ask("复盘这一局", event="结算")
    assert "只有结算" in result["text"] and result["status"] == "missing"
    result = ask("复盘", history=["战前", "战斗"], event="结算")
    assert "战前 → 战斗 → 结算" in result["text"] and "下局实验" in result["text"]


def test_pack_validation(tmp_path):
    pack = json.loads(Path(l.__file__).with_name("knowledge.json").read_text(encoding="utf-8"))
    version = l.VERSION
    pack["version"] = "test-v2"
    dest = tmp_path / "kb.json"

    def write():
        dest.write_text(json.dumps(pack), encoding="utf-8")

    write()
    assert l.validate_knowledge(dest) == "test-v2" and l.VERSION == version
    try:
        assert l.load_knowledge(dest) == "test-v2"
        pack["stages"]["1-4"]["grid"][0] = "INVALID"
        write()
        with pytest.raises(ValueError):
            l.load_knowledge(dest)
        assert l.VERSION == "test-v2"
        dest.write_text('{"a":1,"a":2}', encoding="utf-8")
        with pytest.raises(ValueError):
            l.validate_knowledge(dest)
    finally:
        assert l.load_knowledge() == version


@pytest.mark.parametrize("question", ["银灰三技能", "夜莺的模组", "山的技能介绍", "伊芙利特专精"])
def test_unlisted_operator(question):
    assert ask(question)["status"] == "unsupported"


def test_rank_conflict():
    assert ask("技能", roster=[{"name": "克洛丝", "elite": "精0", "rank": "7"}])["status"] == "conflict"


@pytest.mark.parametrize("question", ["我想留技能", "一二三技能区别", "想等一波敌人来了再开技能"])
def test_implicit_selected_operator(question):
    assert "扫射模式" in ask(question, operator="能天使")["text"]
