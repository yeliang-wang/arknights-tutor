"""Player-owned position marks. The map is an illustration, never a game input."""

from __future__ import annotations

from contextlib import suppress
from subprocess import SubprocessError

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from battle_coach.teaching.lessons import OPERATORS, stage_map

_DIRECTIONS = {"上": "↑", "右": "→", "下": "↓", "左": "←"}
_OPPOSITE = {"上": "下", "右": "左", "下": "上", "左": "右"}
_GROUND = {"芬", "翎羽", "讯使", "米格鲁", "蛇屠箱"}
_COLORS = {
    "#": "#243747",
    ".": "#475E71",
    "H": "#23637A",
    "_": "#354655",
    "B": "#276CC3",
    "R": "#CB5D2E",
    "E": "#675682",
}
_CENTRE = Qt.AlignmentFlag.AlignCenter


class _Results(QObject):
    ready = Signal(int, object)


class _CompareTask(QRunnable):
    """Do not block the Qt event loop during sandbox startup."""

    def __init__(self, channel, generation, args):
        super().__init__()
        self.channel = channel
        self.generation = generation
        self.args = args

    @Slot()
    def run(self):
        try:
            from battle_coach.sandbox.client import compare

            data = compare(*self.args)
            if type(data) is not dict or data.keys() != _DIRECTIONS.keys():
                raise ValueError
            for points in data.values():
                if type(points) is not list or len(points) > 77:
                    raise ValueError
                for point in points:
                    if (
                        type(point) is not list
                        or len(point) != 2
                        or any(type(n) is not int for n in point)
                        or not 1 <= point[0] <= 7
                        or not 1 <= point[1] <= 11
                    ):
                        raise ValueError
        except (ImportError, ValueError, KeyError, OSError, RuntimeError, SubprocessError, TypeError):
            data = None
        # A late sandbox reply can outlive QApplication during shutdown.
        with suppress(RuntimeError):
            self.channel.ready.emit(self.generation, data)


class _Grid(QWidget):
    picked = Signal(int, int)

    def __init__(self, parent):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("战术地图，方向键选择格子，回车标记")
        self.setMinimumSize(300, 180)
        self.data = stage_map("")
        self.show_plan = True
        self.hover = None
        self.selected = None
        self.facing = ""
        self.comparison = ""
        self.ranges = None
        self.locked = False
        self.unavailable = False

    def sizeHint(self):
        return QSize(440, 264)

    def cell_rect(self, row, col):
        w = (self.width() - 34) / 11
        h = (self.height() - 54) / 7
        return QRectF(24 + (col - 1) * w, 21 + (row - 1) * h, w, h)

    def _point(self, pos):
        if self.data["grid"]:
            first = self.cell_rect(1, 1)
            row = 1 + int((pos.y() - first.y()) // first.height())
            col = 1 + int((pos.x() - first.x()) // first.width())
            if 1 <= row <= 7 and 1 <= col <= 11:
                return row, col
        return None

    def mouseMoveEvent(self, event):
        point = self._point(event.position())
        if point != self.hover:
            self.hover = point
            self.update()
        if point:
            r, c = point
            tile = self.data["grid"][r - 1][c - 1]
            hint = self.data["legend"][tile]
            if self.show_plan:
                for i, step in enumerate(self.data["steps"], 1):
                    if (step["row"], step["col"]) == point:
                        hint += f"　预案 {i} · {step['role']} 朝{step['direction']}\n{step['reason']}"
            self.setToolTip(f"{r} 行 {c} 列 · {hint}")
        else:
            self.setToolTip("")

    def leaveEvent(self, event):
        self.hover = None
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            point = self._point(event.position())
            if point:
                self.picked.emit(*point)

    def keyPressEvent(self, event):
        keys = {
            Qt.Key.Key_Up: (-1, 0),
            Qt.Key.Key_Down: (1, 0),
            Qt.Key.Key_Left: (0, -1),
            Qt.Key.Key_Right: (0, 1),
        }
        point = self.hover or self.selected or (4, 6)
        if event.key() in keys and self.data["grid"]:
            dr, dc = keys[event.key()]
            self.hover = min(7, max(1, point[0] + dr)), min(11, max(1, point[1] + dc))
            self.update()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.data["grid"]:
            self.picked.emit(*point)
        else:
            super().keyPressEvent(event)

    @staticmethod
    def _arrow(painter, center, direction, radius, color):
        painter.save()
        painter.translate(center)
        painter.rotate({"上": 0, "右": 90, "下": 180, "左": 270}[direction])
        painter.setPen(
            QPen(QColor(color), max(1.8, radius * 0.3), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        )
        painter.drawLine(QPointF(0, radius), QPointF(0, -radius))
        painter.drawPolyline(
            QPolygonF(
                [
                    QPointF(-radius * 0.76, -0.15 * radius),
                    QPointF(0, -radius),
                    QPointF(radius * 0.76, -0.15 * radius),
                ]
            )
        )
        painter.restore()

    @staticmethod
    def _label(painter, rect, text, color, size=11, bold=False):
        font = QFont(painter.font())
        font.setPixelSize(size)
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor(color))
        painter.drawText(rect, _CENTRE, text)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#182C3B"))
        p.drawRoundedRect(QRectF(self.rect()), 11, 11)
        if not self.data["grid"]:
            self._label(p, QRectF(self.rect()), "请先确认普通关卡  1-4  或  1-7", "#C3D4DF", 14)
            p.end()
            return
        lookup = {(s["row"], s["col"]): (i, s["direction"]) for i, s in enumerate(self.data["steps"], 1)}
        for row, line in enumerate(self.data["grid"], 1):
            for col, tile in enumerate(line, 1):
                cell = self.cell_rect(row, col)
                if row == 1:
                    self._label(p, QRectF(cell.x(), 1, cell.width(), 19), str(col), "#A8BCCB")
                if col == 1:
                    self._label(p, QRectF(2, cell.y(), 20, cell.height()), str(row), "#A8BCCB")
                point = row, col
                box = cell.adjusted(1.3, 1.3, -1.3, -1.3)
                center = box.center()
                color = _COLORS[tile]
                edge = ""
                if self.ranges:
                    current = [row, col] in self.ranges[self.facing]
                    alternative = [row, col] in self.ranges[self.comparison]
                    if current and alternative:
                        color = "#2A856E"
                    elif current:
                        color, edge = "#2A856E", "#FFC074"
                    elif alternative:
                        color, edge = "#345D66", "#87EACB"
                p.setBrush(QColor(color))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(box, 4, 4)
                if tile in "BRE_":
                    self._label(
                        p, box, {"R": "入", "B": "守", "E": "震", "_": "×"}[tile], "#FFFFFF", 12, True
                    )
                elif tile == "H":
                    p.setPen(QPen(QColor("#4C97AA"), 1.4))
                    p.drawLine(box.topLeft() + QPointF(5, 4), box.topRight() + QPointF(-5, 4))
                if edge:
                    pen = QPen(QColor(edge), 1.6)
                    if not current:
                        pen.setStyle(Qt.PenStyle.DashLine)
                    p.setPen(pen)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 3, 3)
                if point == self.selected:
                    accent = "#A1F5D3" if self.locked else "#FFDB8B"
                    p.setPen(QPen(QColor(accent), 2))
                    p.setBrush(QColor("#123545"))
                    p.drawRoundedRect(box, 4, 4)
                    if self.facing:
                        self._arrow(p, center, self.facing, min(8, box.height() * 0.32), accent)
                    else:
                        self._label(p, box, "?", accent, 15, True)
                elif self.show_plan and point in lookup:
                    number, direction = lookup[point]
                    radius = min(box.height() * 0.34, box.width() * 0.23, 10)
                    badge = center - QPointF(radius * 0.67, 0)
                    p.setBrush(QColor("#E0EFF6"))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawEllipse(badge, radius, radius)
                    self._label(
                        p,
                        box.translated(-radius * 0.67, 0),
                        str(number),
                        "#16364D",
                        max(9, int(radius * 1.45)),
                        True,
                    )
                    self._arrow(p, center + QPointF(radius * 1.25, 0), direction, radius * 0.57, "#DAF2F8")
                if self.hover == point:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor("#E7FAFF"), 1.4, Qt.PenStyle.DotLine))
                    p.drawRoundedRect(box, 3, 3)
        if self.unavailable:
            self._label(
                p,
                QRectF(0, self.height() - 29, self.width(), 25),
                "覆盖计算暂不可用 · 仅显示地图与标记",
                "#FFCB95",
                12,
            )
        else:
            items = (
                [("#63DDB6", "当前覆盖"), ("#FFC074", "改向失去"), ("#87EACB", "改向新增")]
                if self.ranges
                else [("#438AEB", "保护点"), ("#E57D45", "入口"), ("#4594B1", "高台"), ("#8099AB", "地面")]
            )
            step = min(115, self.width() / len(items))
            for i, (color, title) in enumerate(items):
                x = (self.width() - step * len(items)) * 0.5 + i * step + (step - 70) * 0.5
                marker = QRectF(x, self.height() - 21, 11, 9)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(color))
                if self.ranges and i:
                    p.setPen(
                        QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine if i == 1 else Qt.PenStyle.DashLine)
                    )
                    p.setBrush(QColor("#2A856E" if i == 1 else "#345D66"))
                p.drawRoundedRect(marker, 2, 2)
                self._label(p, QRectF(x + 10, self.height() - 29, 60, 25), title, "#C4D6E3", 11)
        p.end()


class BoardPanel(QWidget):
    confirmed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._config = ("", "", "")
        self._generation = 0
        self._channel = _Results()
        self._channel.ready.connect(self._apply)
        self._timer = QTimer(self, singleShot=True, interval=65)
        self._timer.timeout.connect(self._start)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        header = QHBoxLayout()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.plan = QCheckBox("显示预案")
        self.plan.setChecked(True)
        self.plan.setToolTip("圆形数字和浅色箭头是建议顺序与方向，不代表实际部署")
        self.plan.toggled.connect(self._toggle)
        header.addWidget(self.status, 1)
        header.addWidget(self.plan)
        layout.addLayout(header)
        self.grid = _Grid(self)
        self.grid.picked.connect(self._pick)
        layout.addWidget(self.grid, 1)

        controls = QHBoxLayout()
        controls.setSpacing(5)
        self._buttons = QButtonGroup(self)
        self.directions = {}
        for direction, arrow in _DIRECTIONS.items():
            button = QPushButton(arrow)
            button.setCheckable(True)
            button.setAccessibleName("标记朝" + direction)
            button.setToolTip("标记干员面向" + direction)
            button.setFixedSize(33, 32)
            button.setStyleSheet(
                "QPushButton {padding:0px;min-width:30px;min-height:29px;font-size:17px;}"
                "QPushButton:checked {background:#D6F5ED;color:#065E57;border:1px solid #209382;}"
            )
            self._buttons.addButton(button)
            self.directions[direction] = button
            button.clicked.connect(lambda _, d=direction: self._face(d))
            controls.addWidget(button)
        controls.addSpacing(3)
        self.other = QComboBox()
        self.other.setAccessibleName("仅作对照的朝向")
        self.other.setToolTip("选一个假设的方向作对照，不会改变实际标记")
        self.other.setMinimumWidth(88)
        self.other.setStyleSheet("QComboBox {padding:3px 5px;min-width:74px; min-height:23px;}")
        self.other.addItem("对照朝向", "")
        self.other.currentIndexChanged.connect(self._alternative)
        controls.addWidget(self.other)
        controls.addStretch()
        self.clear_button = QPushButton("清除")
        self.clear_button.clicked.connect(self.clear_mark)
        self.confirm_button = QPushButton("确认标记")
        self.confirm_button.setObjectName("primary")
        self.confirm_button.clicked.connect(self._confirm)
        controls.addWidget(self.clear_button)
        controls.addWidget(self.confirm_button)
        layout.addLayout(controls)
        self.clear_mark()

    def configure(self, stage: str, operator: str, elite: str):
        config = (stage, operator, elite)
        if config == self._config:
            return
        self._config = config
        self.grid.data = stage_map(stage)
        self.grid.hover = None
        self.grid.setToolTip("")
        self.clear_mark()

    def _toggle(self, checked):
        self.grid.show_plan = checked
        self.grid.update()

    def _invalidate(self):
        if self.grid.locked:
            self.grid.locked = False
            self.confirmed.emit({})

    def _reset_ranges(self):
        self._generation += 1
        self._timer.stop()
        self.grid.ranges = None
        self.grid.unavailable = False

    def clear_mark(self):
        self._reset_ranges()
        self.grid.selected = None
        self.grid.facing = self.grid.comparison = ""
        self._invalidate()
        self._buttons.setExclusive(False)
        for button in self.directions.values():
            button.setChecked(False)
        self._buttons.setExclusive(True)
        self.other.blockSignals(True)
        self.other.clear()
        self.other.addItem("对照朝向", "")
        self.other.blockSignals(False)
        self._refresh()

    def _refresh(self, notice=""):
        stage, who, _ = self._config
        ready = bool(self.grid.selected and self.grid.facing)
        self.clear_button.setEnabled(bool(self.grid.selected))
        self.confirm_button.setEnabled(ready and not self.grid.locked)
        self.other.setEnabled(ready)
        for btn in self.directions.values():
            btn.setEnabled(bool(self.grid.selected))
        if notice:
            text = notice
        elif not self.grid.data["grid"]:
            text = "等待确认关卡"
        elif not who:
            text = "请选择干员，再标记位置"
        elif self.grid.selected:
            r, c = self.grid.selected
            direction = "朝" + self.grid.facing if self.grid.facing else "请选择朝向"
            state = "已确认" if self.grid.locked else "待确认"
            text = f"{state} · {who}　{r} 行 {c} 列　{direction}"
        else:
            text = f"{stage} · {who}　点格子标记实际位置"
        self.status.setText(text)
        self.status.setToolTip(text)
        self.grid.update()

    def _pick(self, row, col):
        _, who, _ = self._config
        if not self.grid.data["grid"] or who not in OPERATORS:
            self._refresh("请先确认关卡和干员")
            return
        expected = "." if who in _GROUND else "H"
        if self.grid.data["grid"][row - 1][col - 1] != expected:
            self._refresh(f"{who}需要选择" + ("可部署地面" if expected == "." else "高台"))
            return
        if self.grid.selected == (row, col):
            self._refresh()
            return
        self.clear_mark()
        self.grid.selected = row, col
        self._refresh()

    def _face(self, direction):
        if not self.grid.selected or direction not in _DIRECTIONS or self.grid.facing == direction:
            return
        self._invalidate()
        self.grid.facing = direction
        self.directions[direction].setChecked(True)
        self.other.blockSignals(True)
        self.other.clear()
        for d in _DIRECTIONS:
            if d != direction:
                self.other.addItem("对照朝" + d, d)
        self.other.setCurrentIndex(self.other.findData(_OPPOSITE[direction]))
        self.other.blockSignals(False)
        self._alternative()
        if self.grid.ranges is None:
            self._timer.start()
        self._refresh()

    def _alternative(self):
        self.grid.comparison = self.other.currentData()
        self.grid.update()

    def candidate(self, board: dict):
        self.clear_mark()
        if not board:
            return
        stage, operator, _ = self._config
        if board.get("operator", operator) != operator or board.get("stage", stage) != stage:
            self._refresh("候选与关卡或干员不符，请先核对")
            return
        row, col = board.get("row"), board.get("col")
        if type(row) is not int or type(col) is not int or not 1 <= row <= 7 or not 1 <= col <= 11:
            self._refresh("候选位置不完整，请手动点选")
            return
        self._pick(row, col)
        if not self.grid.selected:
            return
        direction = board.get("direction")
        if isinstance(direction, str) and direction in _DIRECTIONS:
            self._face(direction)
        label = f"朝{self.grid.facing}" if self.grid.facing else "请选朝向"
        self._refresh(f"识别候选 · {operator}　{row} 行 {col} 列　{label} · 待确认")

    def _confirm(self):
        if self.grid.selected and self.grid.facing and not self.grid.locked:
            self.grid.locked = True
            self._refresh()
            row, col = self.grid.selected
            self.confirmed.emit(
                {"operator": self._config[1], "row": row, "col": col, "direction": self.grid.facing}
            )

    def _start(self):
        stage, operator, elite = self._config
        if self.grid.selected and self.grid.facing:
            args = stage, *self.grid.selected, self.grid.facing, operator, elite
            QThreadPool.globalInstance().start(_CompareTask(self._channel, self._generation, args))

    @Slot(int, object)
    def _apply(self, generation, data):
        if generation == self._generation and self.grid.selected:
            self.grid.ranges = data
            self.grid.unavailable = data is None
            self.grid.update()
