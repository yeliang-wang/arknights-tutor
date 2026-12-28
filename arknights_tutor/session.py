"""Per-battle state. A generation token must match at every asynchronous output."""

from dataclasses import dataclass, field
from time import monotonic

SCENES = ["未知", "菜单", "干员详情", "战前", "战斗", "暂停", "结算"]
HINTS = {
    "战前": "开局先核对先锋费用和每条路的阻挡。确认编队后，再看部署顺序。",
    "暂停": "先看路口是否在射程里。请在地图上确认格位和朝向，再比较覆盖。",
    "结算": "这局结束了。点「复盘这一局」区分画面证据与下一局可以验证的改法。",
}


@dataclass
class Session:
    mode: str = "无"
    turn: int = 0
    history: list[str] = field(default_factory=list)
    visits: dict = field(default_factory=dict)
    scene: str = "未知"
    mark: dict = field(default_factory=dict)
    calls: int = 0
    last_call: int = -1
    observations: list[str] = field(default_factory=list)

    def invalidate(self):
        self.turn += 1
        return self.turn

    def reset(self, mode="无"):
        self.invalidate()
        self.scene = "未知"
        self.mode = mode
        self.history.clear()
        self.visits.clear()
        self.observations.clear()
        self.mark = {}
        self.calls = 0

    def note(self, line):
        if not self.observations or line != self.observations[-1]:
            self.observations.append(line)
            del self.observations[:-32]

    def enter(self, scene, stage, now=None):
        if scene not in SCENES or scene == self.scene:
            return ""
        self.invalidate()
        self.scene = scene
        self.mark = {}
        self.history.append(scene)
        del self.history[:-64]
        t = monotonic() if now is None else now
        if stage and scene in HINTS and t - self.visits.get(scene, -1e9) >= 30:
            self.visits[scene] = t
            return HINTS[scene]
        return ""

    def allow_cloud(self, turn):
        if (
            self.mode == "回放"
            or self.calls >= 10
            or turn != self.turn
            or turn == self.last_call
        ):
            return False
        self.calls += 1
        self.last_call = turn
        return True
