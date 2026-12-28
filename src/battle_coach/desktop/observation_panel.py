"""A bounded, read-only Qt source panel. No persistence or external services."""

from __future__ import annotations

import itertools
import sys
from pathlib import Path
from threading import Event
from time import monotonic

import cv2
import numpy as np
from PIL import Image, ImageOps
from PySide6.QtCore import (
    QEvent,
    QObject,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from battle_coach.perception import capture, vision


class _Events(QObject):
    done = Signal(int, float, object, object)
    icon = Signal(str, object)


class _Previews(QRunnable):
    def __init__(self, paths):
        super().__init__()
        self.paths = paths
        self.events = _Events()
        self.cancelled = Event()

    def run(self):
        for path in self.paths:
            if self.cancelled.is_set():
                return
            try:
                with Image.open(path, formats=("PNG", "JPEG")) as image:
                    if image.width * image.height > 16_000_000 or getattr(
                        image, "is_animated", False
                    ):
                        continue
                    image.thumbnail((112, 64))
                    rgb = ImageOps.exif_transpose(image).convert("RGB")
                    icon = QImage(
                        rgb.tobytes(),
                        rgb.width,
                        rgb.height,
                        rgb.width * 3,
                        QImage.Format.Format_RGB888,
                    ).copy()
                self.events.icon.emit(path, icon)
            except (OSError, ValueError, Image.DecompressionBombError):
                continue


class _FileList(QListWidget):
    @Slot(str, object)
    def put_icon(self, path, icon):
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == path:
                item.setIcon(QIcon(QPixmap.fromImage(icon)))
                break


class _Read(QRunnable):
    def __init__(self, events, epoch, timestamp, source, model, stage):
        super().__init__()
        self.events, self.epoch, self.timestamp = events, epoch, timestamp
        self.source, self.model, self.stage = source, model, stage

    def run(self):
        preview = result = None
        try:
            frame = self.source
            if isinstance(frame, str):
                with Image.open(frame, formats=("PNG", "JPEG")) as image:
                    if image.width * image.height > 16_000_000 or getattr(
                        image, "is_animated", False
                    ):
                        raise ValueError("unsupported")
                    rgb = np.asarray(ImageOps.exif_transpose(image).convert("RGB"))
                    frame = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
            h, w = frame.shape[:2]
            if w * h > 16_000_000:
                raise ValueError("oversized")
            preview = (
                QImage(frame.data, w, h, frame.strides[0], QImage.Format.Format_BGR888)
                .scaled(
                    960,
                    540,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                .copy()
            )
            result = vision.recognize_frame(
                frame, calibration=self.model, confirmed_stage=self.stage
            )
        except Exception:  # noqa: BLE001 - always complete the queue on backend errors
            # Qt workers never expose local paths, window titles or backend traces.
            result = None
        self.events.done.emit(self.epoch, self.timestamp, preview, result)


def _button(text, action):
    button = QPushButton(text)
    button.clicked.connect(action)
    return button


def _ordered(parent, paths):
    if len(paths) < 2:
        return paths
    dialog = QDialog(parent)
    dialog.setWindowTitle("确认本局回放顺序")
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("拖动图片名调整顺序。请只保留同一局的截图。"))
    listing = _FileList()
    listing.setIconSize(QSize(112, 64))
    listing.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
    for path in paths:
        item = QListWidgetItem(Path(path).name, listing)
        item.setToolTip(path)
        item.setData(Qt.ItemDataRole.UserRole, path)
    layout.addWidget(listing)
    buttons = QDialogButtonBox()
    remove = buttons.addButton("移除选中", QDialogButtonBox.ButtonRole.ActionRole)
    remove.clicked.connect(lambda: listing.takeItem(listing.currentRow()))
    buttons.addButton("载入", QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.resize(460, 340)
    thumbnails = _Previews(paths)
    thumbnails.events.icon.connect(listing.put_icon, Qt.ConnectionType.QueuedConnection)
    QThreadPool.globalInstance().start(thumbnails)
    try:
        if not dialog.exec():
            return []
        return [
            listing.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(listing.count())
        ]
    finally:
        thumbnails.cancelled.set()
        dialog.deleteLater()


class ObservationPanel(QWidget):
    sourceChanged = Signal(str)
    observed = Signal(dict)
    invalidated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.active_mode = "无"
        self.position_ms = 0
        self._epoch = 0
        self._busy = False
        self._stage = ""
        self._model = self._pending = self._session = self._thumb = None
        self._paths, self._offsets = [], []
        self._index = 0
        self._stable = self._pair = None
        self._playing = self._ready = False
        self._events = _Events()
        self._events.done.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self._next = QTimer(self, singleShot=True)
        self._next.timeout.connect(self._advance)
        self._poll = QTimer(self, interval=500)
        self._poll.timeout.connect(self._sample)
        self._watch = QTimer(self, interval=100)
        self._watch.timeout.connect(self._check_timeout)
        self._layout()
        self._clear()

    def _layout(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        card = QFrame(objectName="card")
        root.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        row = QHBoxLayout()
        title = QLabel("画面来源")
        title.setStyleSheet("font-weight:600")
        row.addWidget(title)
        row.addStretch()
        choose = _button("导入截图", self._choose)
        choose.setObjectName("primary")
        row.addWidget(choose)
        live = _button("实时选窗", self._pick)
        live.setEnabled(sys.platform == "win32")
        live.setToolTip("仅 Windows 可用。需先核实适用规则并确认授权。")
        row.addWidget(live)
        self._stop_button = _button("停止", self.stop)
        row.addWidget(self._stop_button)
        layout.addLayout(row)
        self._preview = QLabel()
        self._preview.installEventFilter(self)
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self._preview.setMinimumHeight(88)
        self._preview.setStyleSheet(
            "background:#edf3f4;color:#456274;border-radius:8px;"
        )
        layout.addWidget(self._preview, 1)
        row = QHBoxLayout()
        self._status = QLabel()
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        row.addWidget(self._status, 1)
        self._details = _button("识别依据", self._show_details)
        row.addWidget(self._details)
        layout.addLayout(row)
        self._controls = QWidget()
        controls = QVBoxLayout(self._controls)
        controls.setContentsMargins(0, 0, 0, 0)
        self._seek = QSlider(Qt.Orientation.Horizontal)
        self._seek.valueChanged.connect(self._jump)
        controls.addWidget(self._seek)
        row = QHBoxLayout()
        self._counter = QLabel()
        row.addWidget(self._counter)
        row.addStretch()
        self._previous = _button("上一张", lambda: self._jump(self._index - 1))
        self._play = _button("播放", self._toggle)
        self._forward = _button("下一张", lambda: self._jump(self._index + 1))
        for button in (
            self._previous,
            self._play,
            self._forward,
            _button("重开", lambda: self._jump(0)),
        ):
            row.addWidget(button)
        controls.addLayout(row)
        layout.addWidget(self._controls)
        self._dialog = QDialog(self)
        self._dialog.setWindowTitle("当前画面 · 识别依据")
        self._dialog.resize(440, 300)
        self._text = QPlainTextEdit(readOnly=True)
        QVBoxLayout(self._dialog).addWidget(self._text)

    def _show_details(self):
        self._dialog.show()
        self._dialog.raise_()

    def _draw(self):
        if self._thumb is not None:
            self._preview.setPixmap(
                self._thumb.scaled(
                    self._preview.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def eventFilter(self, widget, event):
        if widget is self._preview and event.type() == QEvent.Type.Resize:
            self._draw()
        return super().eventFilter(widget, event)

    def _choose(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "导入截图或按顺序回放", "", "截图 (*.png *.jpg *.jpeg)"
        )
        paths = _ordered(self, paths)
        if paths:
            self.load_paths(paths)

    def _invalidate(self):
        self._epoch += 1
        self._pending = self._thumb = self._stable = self._pair = None
        self._ready = False
        self._preview.setText("正在读取画面…")
        self._status.setText("正在识别，请稍候…")
        self._details.setEnabled(False)
        self._text.clear()
        self._dialog.close()
        self.invalidated.emit()

    def _clear(self):
        for timer in (self._poll, self._watch, self._next):
            timer.stop()
        self._playing = False
        self._play.setText("播放")
        self._controls.hide()
        self._paths, self._offsets = [], []
        self.position_ms = self._index = 0
        self._stop_button.setEnabled(False)
        self._preview.setText("选择单张截图，或多选图片回放\nPNG  ·  JPEG")
        self._status.setText("等待导入 · 本地识别")
        self._details.setEnabled(False)

    def _begin(self, mode):
        self._invalidate()
        self._clear()
        session, self._session = self._session, None
        if session:
            try:
                session.stop()
            except (OSError, RuntimeError):
                self._status.setText("窗口关闭异常，请检查采集状态。")
        self.active_mode = mode
        self._stop_button.setEnabled(mode != "无")
        self.sourceChanged.emit(mode)

    def stop(self):
        self._model = None
        self._stage = ""
        self._begin("无")

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)

    def set_stage(self, stage: str):
        if stage == self._stage:
            return
        self._stage = stage
        if self._model is not None and self.active_mode != "无":
            self._refresh()

    def set_calibration(self, model):
        self._model = model
        if self.active_mode != "无":
            self._refresh()

    def _refresh(self):
        self._invalidate()
        if self._paths:
            self._show_index(self._index)

    def load_paths(self, paths: list[str]):
        if not paths:
            return
        self._begin("回放" if len(paths) > 1 else "单图")
        self._paths = list(map(str, paths))
        self._controls.setVisible(len(paths) > 1)
        try:
            times = [Path(p).stat().st_mtime_ns // 1_000_000 for p in self._paths]
            if not all(a < b for a, b in itertools.pairwise(times)):
                raise ValueError()
            self._offsets = [t - times[0] for t in times]
            self._counter.setToolTip("按文件修改时间估算。播放每张停留 3 到 8 秒。")
        except (OSError, ValueError):
            self._offsets = [3000 * i for i in range(len(paths))]
            self._counter.setToolTip("缺少连续文件时间，按每张 3 秒估算。")
        self._show_index(0)

    def _show_index(self, index):
        self._index = index
        self.position_ms = self._offsets[index]
        mins, secs = divmod(self.position_ms // 1000, 60)
        self._counter.setText(f"{index + 1}/{len(self._paths)} · {mins:02d}:{secs:02d}")
        self._seek.blockSignals(True)
        self._seek.setRange(0, len(self._paths) - 1)
        self._seek.setValue(index)
        self._seek.blockSignals(False)
        self._previous.setEnabled(index > 0)
        self._forward.setEnabled(index < len(self._paths) - 1)
        if self._thumb is None:
            self._preview.setText("正在读取画面…")
        self._status.setText("正在识别…")
        self._submit(self._paths[index])

    def _jump(self, index):
        if not 0 <= index < len(self._paths):
            return
        self._playing = False
        self._play.setText("播放")
        self._next.stop()
        self._invalidate()
        self._show_index(index)

    def _toggle(self):
        if not self._playing and self._index == len(self._paths) - 1:
            self._jump(0)
        self._playing = not self._playing
        self._play.setText("暂停" if self._playing else "播放")
        self._schedule()

    def _schedule(self):
        self._next.stop()
        if not self._playing or not self._ready:
            return
        if self._index == len(self._paths) - 1:
            self._playing = False
            self._play.setText("播放")
            return
        delay = self._offsets[self._index + 1] - self.position_ms
        self._next.start(min(8000, max(3000, delay)))

    def _advance(self):
        if self._playing and self._index + 1 < len(self._paths):
            self._ready = False
            self._show_index(self._index + 1)

    def _pick(self):
        if (
            QMessageBox.question(
                self,
                "只读观察授权",
                "仅在已核实适用规则并获准观察的窗口使用。\n"
                "副官会在本机读取所选窗口，不操作游戏。已确认授权并继续选窗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if self.active_mode != "无":
            self.stop()
        try:
            session = capture.pick_window(self)
        except (ImportError, OSError, RuntimeError):
            self._status.setText("无法启动选窗，请检查系统支持或导入截图。")
            return
        if session:
            self._begin("实时")
            self._session = session
            self._preview.setText("正在等待所选窗口更新…")
            self._status.setText("实时 · " + session.title)
            self._last_frame = self._last_ocr = monotonic()
            self._poll.start()
            self._watch.start()

    def _check_timeout(self):
        if self._session and monotonic() - self._last_frame >= 1.5:
            self._lost()
        elif self._stable is not None and monotonic() - self._last_ocr >= 1.5:
            self._invalidate()

    def _lost(self):
        self.stop()
        self._status.setText("窗口失效或采集超时，请重新选窗。")

    def _sample(self):
        if not self._session:
            return
        try:
            frame = self._session.read()
        except (OSError, RuntimeError):
            self._lost()
            return
        if frame is not None:
            self._last_frame = monotonic()
            self._submit(frame)

    def _submit(self, source):
        job = _Read(
            self._events, self._epoch, monotonic(), source, self._model, self._stage
        )
        if self._busy:
            self._pending = job
        else:
            self._busy = True
            QThreadPool.globalInstance().start(job)

    @Slot(int, float, object, object)
    def _complete(self, epoch, stamp, preview, result):
        self._busy = False
        if epoch == self._epoch and self.active_mode != "无":
            self._accept(stamp, preview, result)
        if not self._busy and self._pending is not None:
            job, self._pending = self._pending, None
            self._busy = True
            QThreadPool.globalInstance().start(job)

    def _accept(self, stamp, preview, result):
        live = self.active_mode == "实时"
        if live and monotonic() - stamp >= 1.5:
            self._pair = None
            if self._stable is not None:
                self._stable = None
                self.invalidated.emit()
            return
        if not result:
            if live:
                self._lost()
                return
            if self._pair is not None:
                self._invalidate()
            self._preview.setText("无法识别，请换用清晰的 PNG 或 JPEG。")
            self._status.setText("识别失败，可跳过或重新导入。")
            self._ready = True
            self._schedule()
            return
        scene = result["scene"]
        stage = result["stage"]
        label = " · ".join(filter(None, [self.active_mode, scene, stage]))
        signature = (
            scene,
            stage,
            result["names"],
            result["fields"],
            result["board"],
        )
        epoch = self._epoch
        if self.active_mode == "回放":
            if self._pair is not None and signature != self._pair:
                self.invalidated.emit()
                if epoch != self._epoch:
                    return
            self._pair = signature
        if live:
            self._last_ocr = stamp
            if self._stable is not None and signature != self._stable:
                self._stable = None
                self.invalidated.emit()
                if epoch != self._epoch:
                    return
            stable = signature == self._pair and scene != "未知"
            self._pair = signature
            if not stable:
                label += " · 待核对"
            label += " · " + self._session.title
        self._thumb = QPixmap.fromImage(preview)
        self._draw()
        self._status.setText(
            self._status.fontMetrics().elidedText(
                label, Qt.TextElideMode.ElideRight, max(self._status.width(), 200)
            )
        )
        self._text.setPlainText(label + "\n\n" + "\n".join(result["evidence"]))
        self._details.setEnabled(True)
        self._ready = True
        self._schedule()
        if live:
            if not stable or signature == self._stable:
                return
            self._stable = signature
        self.observed.emit(result)
