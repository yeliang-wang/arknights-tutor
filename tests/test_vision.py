from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from battle_coach.perception import capture, vision


def parse(*words):
    return vision._parse(
        [vision._Word(vision._normalize(t), 0.99, 0.5, 0.5) for t in words]
    )


@pytest.mark.parametrize(
    "scene,stage,words",
    [
        ("菜单", "", ["干员管理", "芬", "讯使"]),
        ("战前", "", ["快捷编队", "克洛丝", "芙蓉"]),
        ("战前", "1-7", ["OPERATION", "暴君"]),
        ("战前", "1-4", ["开始行动", "1–4"]),
        ("战斗", "", ["剩余可放置角色", "技能等级7", "精英化2", "能天使", "暂停按钮"]),
        ("战斗", "", ["拖回中心区域取消", "杰西卡", "自动触发", "强力击"]),
        ("暂停", "", ["PAUSED", "剩余可放置角色"]),
        ("结算", "1-7", ["行动结束", "OPERATION", "1-7", "暴君"]),
        ("结算", "", ["行动失败", "1-4", "1-7"]),
        ("未知", "", ["1-4", "暂停", "下一步点击暂停"]),
    ],
)
def test_single_frame(scene, stage, words):
    result = parse(*words)
    assert result["scene"] == scene
    assert result["stage"] == stage
    assert result["evidence"] and not result["board"] and not result["fields"]


def test_details():
    result = parse(
        "干员详情",
        "能天使",
        "精英化二",
        "等级90",
        "当前携带技能3",
        "技能等级7",
        "专精三",
        "已装备模组MAR-X",
        "模组等级2",
    )
    assert result["fields"] == {
        "name": "能天使",
        "level": "90",
        "elite": "2",
        "skill": "3",
        "rank": "7",
        "mastery": "3",
        "module": "MAR-X",
        "module_level": "2",
    }
    assert parse("干员详情", "能天使", "技能2", "等级10", "等级20", "模组未装备")[
        "fields"
    ] == {"name": "能天使", "module": "未装备"}
    assert parse("干员详情", "能天使", "模组未解锁")["fields"]["module"] == "未解锁"
    assert not parse("干员详情", "能天使", "杰西卡", "精英2")["fields"]
    assert parse("干员列表", "克洛丝", "克洛丝", "寒芒克洛丝", "阿米娅")["names"] == [
        "克洛丝",
        "阿米娅",
    ]


def test_low_score_and_bad_shape():
    assert vision._parse([vision._Word("战斗暂停", 0.47, 0.5, 0.5)])["scene"] == "未知"
    assert vision.recognize_frame(np.zeros((60, 80, 3), np.uint8))["scene"] == "未知"


def test_real_ocr_ignores_filename(tmp_path):
    import cv2

    frame = np.zeros((480, 840, 3), np.uint8)
    cv2.putText(
        frame, "PAUSED", (210, 280), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 6
    )
    path = tmp_path / "结算1-4.jpg"
    Image.fromarray(frame).save(path)
    actual = vision.recognize(str(path))
    assert actual["scene"] == "暂停" and not actual["stage"]


def test_qt_own_widget(qtbot):
    from PySide6.QtWidgets import QLabel

    label = QLabel("PAUSED")
    qtbot.addWidget(label)
    label.setStyleSheet("color:white;background:black;font-size:60px;padding:60px")
    label.resize(801, 450)
    label.show()
    frame = capture.test_widget_frame(label)
    assert vision.recognize_frame(frame)["scene"] == "暂停"
    label.close()
    with pytest.raises(RuntimeError):
        capture.test_widget_frame(label)


def test_one_target_newest_only_and_timeout(monkeypatch):
    target = capture._Target(42, 1, "测试", "Widget")
    state = SimpleNamespace(valid=lambda t: True, target=lambda hwnd: target)
    events = {}
    now = [0.0]
    monkeypatch.setattr(capture, "monotonic", lambda: now[0])

    def backend(**kwargs):
        assert (
            kwargs.get("window_hwnd") == target.hwnd and "monitor_index" not in kwargs
        )
        control = SimpleNamespace(
            stop=lambda: events.update(stopped=True), is_finished=lambda: False
        )
        return SimpleNamespace(
            start_free_threaded=lambda: control,
            event=lambda fn: events.setdefault(fn.__name__, fn),
        )

    session = capture.WindowCapture(state, target, backend)
    frame = np.zeros((2, 2, 4), np.uint8)
    for i in range(2):
        frame.fill(i)
        events["on_frame_arrived"](SimpleNamespace(frame_buffer=frame), None)
    frame.fill(2)
    assert np.all(session.read() == 1)
    assert session.read() is None
    now[0] += 1.5
    with pytest.raises(RuntimeError):
        session.read()
    assert events["stopped"]
    session.stop()
    state.target = lambda hwnd: None
    with pytest.raises(RuntimeError):
        capture.WindowCapture(state, target, backend)


def test_calibration_recomputes_direction_and_rejects_occlusion():
    rng = np.random.default_rng(888)
    reference = rng.integers(0, 255, (640, 960, 3), np.uint8)
    samples = {d: rng.integers(0, 255, (40, 40, 3), np.uint8) for d in "右下"}
    marks = [
        (80, 80, 1, 1),
        (880, 80, 1, 11),
        (80, 560, 7, 1),
        (880, 560, 7, 11),
        (480, 320, 4, 6),
    ]
    for stage in ("1-7", "1-4"):
        model = vision.Calibration(stage, reference, marks, "克洛丝", samples)
        for direction in ("右", "下"):
            image = reference.copy()
            image[140:180, 140:180] = samples[direction]
            assert model.observe(image, stage) == {
                "operator": "克洛丝",
                "row": 2,
                "col": 2,
                "direction": direction,
            }
            assert not model.observe(image, "")
            changed = image.copy()
            changed[70:90, 70:90] = 0
            assert not model.observe(changed, stage)
            image[140:180, 140:180] = 0
            assert not model.observe(image, stage)
        with pytest.raises(ValueError):
            vision.Calibration(
                stage, reference, marks[:-1] + [(511, 320, 4, 6)], "克洛丝", samples
            )


@pytest.mark.parametrize("event", ["closed", "switched", "stopped"])
def test_pending_window_frames_discarded(event):
    target = capture._Target(97, 1, "测试", "Widget")
    state = SimpleNamespace(valid=lambda t: True, target=lambda hwnd: target)
    events = {}
    control = SimpleNamespace(
        stop=lambda: events.update(stopped=True), is_finished=lambda: False
    )

    def backend(**kwargs):
        return SimpleNamespace(
            start_free_threaded=lambda: control,
            event=lambda fn: events.setdefault(fn.__name__, fn),
        )

    session = capture.WindowCapture(state, target, backend)
    frame = SimpleNamespace(frame_buffer=np.ones((3, 4, 4), np.uint8))
    events["on_frame_arrived"](frame, control)
    if event == "closed":
        events["on_closed"]()
    elif event == "switched":
        state.valid = lambda t: False
    else:
        session.stop()
    with pytest.raises(RuntimeError):
        session.read()
    events["on_frame_arrived"](frame, control)
    assert events["stopped"] and session._latest is None


@pytest.mark.parametrize("case", [["突袭模式", "1-7"], ["1-7先兆"], ["1-4"], ["9-2"]])
def test_unsupported_or_conflicting_stage_does_not_invoke_calibration(case):
    words = [vision._Word(t, 0.99, 0.5, 0.5) for t in ["已暂停", *case]]
    data = vision._parse(
        words, frame=np.empty(1), calibration=object(), confirmed_stage="1-7"
    )
    assert data["scene"] == "暂停"
    assert not data["board"]
