"""PTZ (pan / tilt / zoom) control panel for the live preview page.

The panel is deliberately decoupled from the network layer: it drives any
object exposing the :class:`~onvif_scanner.workers.PtzWorker` interface
(``move``/``stop``/``focus``/``focus_stop``/preset methods plus the
``presets_ready``/``command_failed``/``command_ok`` signals).  That keeps it
testable offline and lets the demo script plug in a fake worker.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .models import PtzPreset
from .widgets import make_vector_icon

# Eight compass sectors, counter-clockwise from "right"; (pan, tilt) unit vectors.
_DIRECTIONS: tuple[tuple[str, float, float], ...] = (
    ("right", 1.0, 0.0),
    ("up-right", 1.0, 1.0),
    ("up", 0.0, 1.0),
    ("up-left", -1.0, 1.0),
    ("left", -1.0, 0.0),
    ("down-left", -1.0, -1.0),
    ("down", 0.0, -1.0),
    ("down-right", 1.0, -1.0),
)

_KEY_VECTORS: dict[int, tuple[float, float]] = {
    int(Qt.Key.Key_Left): (-1.0, 0.0),
    int(Qt.Key.Key_Right): (1.0, 0.0),
    int(Qt.Key.Key_Up): (0.0, 1.0),
    int(Qt.Key.Key_Down): (0.0, -1.0),
}


class PtzPad(QWidget):
    """Circular 8-way direction pad with a centre "home" button.

    Press and hold a sector to move; dragging across sectors changes the
    direction, releasing anywhere stops.
    """

    direction_pressed = Signal(float, float)
    direction_released = Signal()
    home_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(196, 196)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover: int | None = None  # sector index, -1 = centre
        self._pressed: int | None = None
        self._icons = {
            name: make_vector_icon(name, theme.TEXT, 18)
            for name in ("up", "down", "left", "right")
        }
        self._home_icon = make_vector_icon("home", theme.TEXT, 18)

    # ----- geometry -----
    def _centre(self) -> QPointF:
        return QPointF(self.width() / 2, self.height() / 2)

    def _radii(self) -> tuple[float, float]:
        outer = min(self.width(), self.height()) / 2 - 6
        return outer, outer * 0.34

    def hit_test(self, pos: QPointF) -> int | None:
        """Return sector 0..7, -1 for the centre button, or None outside."""
        centre = self._centre()
        dx = pos.x() - centre.x()
        dy = centre.y() - pos.y()
        dist = math.hypot(dx, dy)
        outer, inner = self._radii()
        if dist > outer:
            return None
        if dist <= inner:
            return -1
        angle = math.degrees(math.atan2(dy, dx)) % 360
        return int(((angle + 22.5) % 360) // 45)

    @staticmethod
    def vector_for(sector: int) -> tuple[float, float]:
        _name, pan, tilt = _DIRECTIONS[sector]
        return pan, tilt

    # ----- interaction -----
    def mousePressEvent(self, event: object) -> None:
        if not self.isEnabled() or event.button() != Qt.MouseButton.LeftButton:
            return
        hit = self.hit_test(event.position())
        if hit is None:
            return
        self._pressed = hit
        if hit >= 0:
            self.direction_pressed.emit(*self.vector_for(hit))
        self.update()

    def mouseMoveEvent(self, event: object) -> None:
        hit = self.hit_test(event.position())
        if self._pressed is not None and self._pressed >= 0:
            if hit is not None and hit >= 0 and hit != self._pressed:
                self._pressed = hit
                self.direction_pressed.emit(*self.vector_for(hit))
        if hit != self._hover:
            self._hover = hit
            self.update()

    def mouseReleaseEvent(self, event: object) -> None:
        pressed = self._pressed
        self._pressed = None
        if pressed is None:
            return
        if pressed >= 0:
            self.direction_released.emit()
        elif self.hit_test(event.position()) == -1:
            self.home_clicked.emit()
        self.update()

    def leaveEvent(self, _event: object) -> None:
        self._hover = None
        self.update()

    def cancel(self) -> None:
        """Abort an in-progress press (e.g. the panel was hidden or rebound)."""
        if self._pressed is not None and self._pressed >= 0:
            self._pressed = None
            self.direction_released.emit()
        self._pressed = None
        self.update()

    def hideEvent(self, event: object) -> None:
        self.cancel()
        super().hideEvent(event)

    def changeEvent(self, event: object) -> None:
        if not self.isEnabled():
            self.cancel()
        super().changeEvent(event)

    # ----- painting -----
    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        painter.setOpacity(1.0 if enabled else 0.38)
        centre = self._centre()
        outer, inner = self._radii()
        outer_rect = QRectF(centre.x() - outer, centre.y() - outer, outer * 2, outer * 2)

        # Base disc with a soft vertical gradient feel (two stacked fills).
        painter.setPen(QPen(QColor(theme.BORDER_STRONG), 1.2))
        painter.setBrush(QColor("#121922"))
        painter.drawEllipse(outer_rect)
        ring_inset = 7.0
        painter.setPen(QPen(QColor("#1a232e"), 1.0))
        painter.setBrush(QColor(theme.CARD))
        painter.drawEllipse(outer_rect.adjusted(ring_inset, ring_inset, -ring_inset, -ring_inset))

        # Highlight hovered / pressed sector.
        active = self._pressed if self._pressed is not None else self._hover
        if enabled and active is not None and active >= 0:
            path = QPainterPath()
            start = active * 45 - 22.5
            r = outer - ring_inset
            path.moveTo(centre)
            path.arcTo(QRectF(centre.x() - r, centre.y() - r, r * 2, r * 2), start, 45)
            path.closeSubpath()
            hole = QPainterPath()
            hole.addEllipse(centre, inner + 4, inner + 4)
            path = path.subtracted(hole)
            accent = QColor(theme.ACCENT)
            accent.setAlphaF(0.30 if self._pressed is not None else 0.12)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawPath(path)
            if self._pressed is not None:
                painter.setPen(QPen(QColor(theme.ACCENT), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawArc(outer_rect.adjusted(2, 2, -2, -2), int((start + 6) * 16), int(33 * 16))

        # Subtle sector separators.
        painter.setPen(QPen(QColor("#1f2935"), 1.0))
        for i in range(8):
            angle = math.radians(i * 45 + 22.5)
            p1 = QPointF(centre.x() + math.cos(angle) * (inner + 6), centre.y() - math.sin(angle) * (inner + 6))
            p2 = QPointF(
                centre.x() + math.cos(angle) * (outer - ring_inset - 4),
                centre.y() - math.sin(angle) * (outer - ring_inset - 4),
            )
            painter.drawLine(p1, p2)

        # Cardinal chevrons and diagonal dots.
        glyph_r = (outer - ring_inset + inner) / 2 + 4
        for i, (name, _pan, _tilt) in enumerate(_DIRECTIONS):
            angle = math.radians(i * 45)
            cx = centre.x() + math.cos(angle) * glyph_r
            cy = centre.y() - math.sin(angle) * glyph_r
            if name in self._icons:
                colour = theme.ACCENT if (enabled and active == i) else theme.TEXT
                icon = make_vector_icon(name, colour, 18) if colour != theme.TEXT else self._icons[name]
                icon.paint(painter, int(cx - 10), int(cy - 10), 20, 20)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.ACCENT if (enabled and active == i) else theme.TEXT_MUTED))
                painter.drawEllipse(QPointF(cx, cy), 2.6, 2.6)

        # Centre home button.
        pressed_centre = self._pressed == -1
        hover_centre = self._hover == -1
        painter.setPen(QPen(QColor(theme.ACCENT if (hover_centre or pressed_centre) and enabled else theme.BORDER_STRONG), 1.4))
        painter.setBrush(QColor("#1c3a37" if pressed_centre else "#19222d"))
        painter.drawEllipse(centre, inner, inner)
        self._home_icon.paint(painter, int(centre.x() - 10), int(centre.y() - 15), 20, 20)
        font = QFont(self.font())
        font.setPixelSize(9)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_MUTED))
        painter.drawText(
            QRectF(centre.x() - inner, centre.y() + 4, inner * 2, 14),
            Qt.AlignmentFlag.AlignCenter,
            "HOME",
        )
        painter.end()


class _HoldButton(QToolButton):
    def __init__(self, icon_name: str, text: str, tooltip: str) -> None:
        super().__init__()
        self.setObjectName("ptzHoldBtn")
        self.setIcon(make_vector_icon(icon_name, theme.TEXT, 14))
        self.setIconSize(QSize(13, 13))
        self.setText(text)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setToolTip(tooltip)
        self.setFixedHeight(32)
        self.setMinimumWidth(56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRepeat(False)


class PtzPanel(QFrame):
    """Right-hand dock on the preview page driving the active tile's camera."""

    close_requested = Signal()
    feedback = Signal(str, str)  # message, kind

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ptzPanel")
        self.setFixedWidth(292)
        self._worker: object | None = None
        self._profile_token = ""
        self._source_token = ""
        self._supports_focus = False
        self._moving = False
        self._focusing = False
        self._held_keys: set[int] = set()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QFrame()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 12, 10, 8)
        header_layout.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(make_vector_icon("joystick", theme.ACCENT, 18).pixmap(18, 18))
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title = QLabel("云台控制")
        title.setObjectName("ptzTitle")
        self.target_label = QLabel("未绑定画面")
        self.target_label.setObjectName("ptzTarget")
        self.target_label.setWordWrap(False)
        title_box.addWidget(title)
        title_box.addWidget(self.target_label)
        self.close_button = QToolButton()
        self.close_button.setObjectName("inlineCopyBtn")
        self.close_button.setIcon(make_vector_icon("close", theme.TEXT_2, 12))
        self.close_button.setFixedSize(26, 26)
        self.close_button.setToolTip("收起云台面板")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        header_layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        header_layout.addLayout(title_box, 1)
        header_layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scrollBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(14, 4, 14, 12)
        layout.setSpacing(10)

        self.hint_label = QLabel("点击一个预览画面以绑定云台")
        self.hint_label.setObjectName("ptzHint")
        self.hint_label.setWordWrap(True)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.hint_label)

        self.controls = QWidget()
        controls_layout = QVBoxLayout(self.controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(10)

        controls_layout.addWidget(self._section("方向"))
        self.pad = PtzPad()
        pad_row = QHBoxLayout()
        pad_row.addStretch(1)
        pad_row.addWidget(self.pad)
        pad_row.addStretch(1)
        controls_layout.addLayout(pad_row)

        lens_row = QHBoxLayout()
        lens_row.setSpacing(12)
        zoom_box = QVBoxLayout()
        zoom_box.setSpacing(5)
        zoom_box.addWidget(self._section("变倍"))
        zoom_buttons = QHBoxLayout()
        zoom_buttons.setSpacing(6)
        self.zoom_out_button = _HoldButton("minus", "", "按住缩小（-）")
        self.zoom_in_button = _HoldButton("plus", "", "按住放大（+）")
        for btn in (self.zoom_out_button, self.zoom_in_button):
            btn.setMinimumWidth(48)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            zoom_buttons.addWidget(btn)
        zoom_box.addLayout(zoom_buttons)
        focus_box = QVBoxLayout()
        focus_box.setSpacing(5)
        focus_box.addWidget(self._section("对焦"))
        focus_buttons = QHBoxLayout()
        focus_buttons.setSpacing(6)
        self.focus_near_button = _HoldButton("focus", "近", "按住向近处对焦")
        self.focus_far_button = _HoldButton("focus", "远", "按住向远处对焦")
        focus_buttons.addWidget(self.focus_near_button)
        focus_buttons.addWidget(self.focus_far_button)
        focus_box.addLayout(focus_buttons)
        lens_row.addLayout(zoom_box, 1)
        lens_row.addLayout(focus_box, 1)
        controls_layout.addLayout(lens_row)

        speed_header = QHBoxLayout()
        speed_header.addWidget(self._section("速度"))
        speed_header.addStretch(1)
        self.speed_value = QLabel("50%")
        self.speed_value.setObjectName("ptzSpeedValue")
        speed_header.addWidget(self.speed_value)
        controls_layout.addLayout(speed_header)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(1, 10)
        self.speed_slider.setValue(5)
        self.speed_slider.setPageStep(1)
        self.speed_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        controls_layout.addWidget(self.speed_slider)

        preset_header = QHBoxLayout()
        preset_header.addWidget(self._section("预置位"))
        preset_header.addStretch(1)
        self.preset_count = QLabel("")
        self.preset_count.setObjectName("monoMuted")
        self.refresh_presets_button = QToolButton()
        self.refresh_presets_button.setObjectName("inlineCopyBtn")
        self.refresh_presets_button.setIcon(make_vector_icon("refresh", theme.TEXT_2, 12))
        self.refresh_presets_button.setFixedSize(24, 24)
        self.refresh_presets_button.setToolTip("刷新预置位列表")
        self.refresh_presets_button.setCursor(Qt.CursorShape.PointingHandCursor)
        preset_header.addWidget(self.preset_count)
        preset_header.addWidget(self.refresh_presets_button)
        controls_layout.addLayout(preset_header)

        self.preset_list = QListWidget()
        self.preset_list.setObjectName("ptzPresetList")
        self.preset_list.setMinimumHeight(112)
        self.preset_list.setToolTip("双击转到预置位")
        controls_layout.addWidget(self.preset_list)

        preset_actions = QHBoxLayout()
        preset_actions.setSpacing(6)
        self.goto_preset_button = QPushButton("转到")
        self.goto_preset_button.setObjectName("compactBtn")
        self.goto_preset_button.setIcon(make_vector_icon("bookmark", theme.TEXT, 12))
        self.remove_preset_button = QPushButton("删除")
        self.remove_preset_button.setObjectName("compactBtn")
        self.remove_preset_button.setIcon(make_vector_icon("trash", theme.ERROR, 12))
        self.home_button = QPushButton("回原点")
        self.home_button.setObjectName("compactBtn")
        self.home_button.setIcon(make_vector_icon("home", theme.TEXT, 12))
        preset_actions.addWidget(self.goto_preset_button)
        preset_actions.addWidget(self.remove_preset_button)
        preset_actions.addStretch(1)
        preset_actions.addWidget(self.home_button)
        controls_layout.addLayout(preset_actions)

        save_row = QHBoxLayout()
        save_row.setSpacing(6)
        self.preset_name_edit = QLineEdit()
        self.preset_name_edit.setPlaceholderText("新预置位名称")
        self.preset_name_edit.setMaxLength(32)
        self.save_preset_button = QPushButton("保存当前位置")
        self.save_preset_button.setObjectName("miniPrimary")
        save_row.addWidget(self.preset_name_edit, 1)
        save_row.addWidget(self.save_preset_button)
        controls_layout.addLayout(save_row)

        layout.addWidget(self.controls)
        layout.addStretch(1)
        shortcuts = QLabel("方向键 转动 · + / - 变倍 · Home 回原点")
        shortcuts.setObjectName("hint")
        shortcuts.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(shortcuts)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # Wiring
        self.close_button.clicked.connect(self.close_requested)
        self.pad.direction_pressed.connect(lambda pan, tilt: self.start_move(pan, tilt, 0.0))
        self.pad.direction_released.connect(self.stop_motion)
        self.pad.home_clicked.connect(self.goto_home)
        self.zoom_in_button.pressed.connect(lambda: self.start_move(0.0, 0.0, 1.0))
        self.zoom_out_button.pressed.connect(lambda: self.start_move(0.0, 0.0, -1.0))
        self.zoom_in_button.released.connect(self.stop_motion)
        self.zoom_out_button.released.connect(self.stop_motion)
        self.focus_near_button.pressed.connect(lambda: self.start_focus(-1.0))
        self.focus_far_button.pressed.connect(lambda: self.start_focus(1.0))
        self.focus_near_button.released.connect(self.stop_focus)
        self.focus_far_button.released.connect(self.stop_focus)
        self.speed_slider.valueChanged.connect(
            lambda value: self.speed_value.setText(f"{value * 10}%")
        )
        self.refresh_presets_button.clicked.connect(self.refresh_presets)
        self.preset_list.itemDoubleClicked.connect(lambda _item: self.goto_selected_preset())
        self.preset_list.currentItemChanged.connect(lambda *_: self._update_preset_actions())
        self.goto_preset_button.clicked.connect(self.goto_selected_preset)
        self.remove_preset_button.clicked.connect(self.remove_selected_preset)
        self.home_button.clicked.connect(self.goto_home)
        self.save_preset_button.clicked.connect(self.save_preset)
        self.preset_name_edit.returnPressed.connect(self.save_preset)

        self.unbind("点击一个预览画面以绑定云台")

    @staticmethod
    def _section(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("ptzSection")
        return label

    # ----- binding -----
    @property
    def worker(self) -> object | None:
        return self._worker

    @property
    def profile_token(self) -> str:
        return self._profile_token

    def is_bound(self) -> bool:
        return self._worker is not None and bool(self._profile_token)

    def speed(self) -> float:
        return self.speed_slider.value() / 10.0

    def bind(
        self,
        *,
        title: str,
        worker: object,
        profile_token: str,
        source_token: str = "",
        supports_focus: bool = False,
    ) -> None:
        self.target_label.setText(title)
        self.target_label.setToolTip(title)
        if worker is self._worker and profile_token == self._profile_token:
            self._source_token = source_token
            self._supports_focus = supports_focus
            self._update_focus_enabled()
            return
        self._release_worker()
        self._worker = worker
        self._profile_token = profile_token
        self._source_token = source_token
        self._supports_focus = supports_focus
        worker.presets_ready.connect(self._on_presets)  # type: ignore[attr-defined]
        worker.command_failed.connect(self._on_failed)  # type: ignore[attr-defined]
        worker.command_ok.connect(self._on_ok)  # type: ignore[attr-defined]
        self.hint_label.hide()
        self.controls.setEnabled(True)
        self._update_focus_enabled()
        self._set_presets([])
        self.preset_count.setText("读取中…")
        worker.refresh_presets(profile_token)  # type: ignore[attr-defined]

    def unbind(self, message: str, title: str = "未绑定画面") -> None:
        self._release_worker()
        self.target_label.setText(title)
        self.target_label.setToolTip("")
        self.hint_label.setText(message)
        self.hint_label.show()
        self.controls.setEnabled(False)
        self._set_presets([])
        self.preset_count.setText("")

    def _release_worker(self) -> None:
        self.stop_motion()
        self.stop_focus()
        self.pad.cancel()
        self._held_keys.clear()
        worker = self._worker
        if worker is not None:
            for signal, slot in (
                ("presets_ready", self._on_presets),
                ("command_failed", self._on_failed),
                ("command_ok", self._on_ok),
            ):
                try:
                    getattr(worker, signal).disconnect(slot)
                except (RuntimeError, TypeError, AttributeError):
                    pass
        self._worker = None
        self._profile_token = ""
        self._source_token = ""

    def release_if(self, worker: object) -> None:
        """Unbind when ``worker`` is about to be shut down."""
        if worker is self._worker:
            self.unbind("云台连接已重置，请重新点击预览画面")

    def _update_focus_enabled(self) -> None:
        can_focus = self._supports_focus and bool(self._source_token)
        tip = "" if can_focus else "设备未提供 Imaging 服务，无法远程对焦"
        for btn in (self.focus_near_button, self.focus_far_button):
            btn.setEnabled(can_focus)
            if tip:
                btn.setToolTip(tip)

    # ----- commands -----
    def start_move(self, pan: float, tilt: float, zoom: float) -> None:
        if not self.is_bound():
            return
        speed = self.speed()
        self._moving = True
        self._worker.move(  # type: ignore[union-attr]
            self._profile_token, pan * speed, tilt * speed, zoom * speed
        )

    def stop_motion(self) -> None:
        if self._moving and self.is_bound():
            self._worker.stop(self._profile_token)  # type: ignore[union-attr]
        self._moving = False

    def start_focus(self, direction: float) -> None:
        if not self.is_bound() or not self._source_token or not self._supports_focus:
            return
        self._focusing = True
        self._worker.focus(self._source_token, direction * self.speed())  # type: ignore[union-attr]

    def stop_focus(self) -> None:
        if self._focusing and self._worker is not None and self._source_token:
            self._worker.focus_stop(self._source_token)  # type: ignore[union-attr]
        self._focusing = False

    def goto_home(self) -> None:
        if self.is_bound():
            self._worker.goto_home(self._profile_token)  # type: ignore[union-attr]

    def refresh_presets(self) -> None:
        if self.is_bound():
            self.preset_count.setText("读取中…")
            self._worker.refresh_presets(self._profile_token)  # type: ignore[union-attr]

    def _selected_preset(self) -> PtzPreset | None:
        item = self.preset_list.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def goto_selected_preset(self) -> None:
        preset = self._selected_preset()
        if preset is None:
            self.feedback.emit("请先在列表中选择一个预置位", "warning")
            return
        if self.is_bound():
            self._worker.goto_preset(self._profile_token, preset.token)  # type: ignore[union-attr]

    def remove_selected_preset(self) -> None:
        preset = self._selected_preset()
        if preset is None or not self.is_bound():
            return
        self._worker.remove_preset(self._profile_token, preset.token)  # type: ignore[union-attr]

    def save_preset(self) -> None:
        if not self.is_bound():
            return
        name = self.preset_name_edit.text().strip()
        if not name:
            name = f"预置位 {self.preset_list.count() + 1}"
        self._worker.set_preset(self._profile_token, name)  # type: ignore[union-attr]
        self.preset_name_edit.clear()

    # ----- keyboard (forwarded by the main window) -----
    def handle_key_press(self, key: int) -> bool:
        if not self.is_bound():
            return False
        if key in _KEY_VECTORS:
            self._held_keys.add(key)
            self._move_from_keys()
            return True
        if key in (int(Qt.Key.Key_Plus), int(Qt.Key.Key_Equal)):
            self._held_keys.add(key)
            self.start_move(0.0, 0.0, 1.0)
            return True
        if key in (int(Qt.Key.Key_Minus), int(Qt.Key.Key_Underscore)):
            self._held_keys.add(key)
            self.start_move(0.0, 0.0, -1.0)
            return True
        if key == int(Qt.Key.Key_Home):
            self.goto_home()
            return True
        return False

    def handle_key_release(self, key: int) -> bool:
        if key not in self._held_keys:
            return False
        self._held_keys.discard(key)
        if any(k in _KEY_VECTORS for k in self._held_keys):
            self._move_from_keys()
        else:
            self.stop_motion()
        return True

    def _move_from_keys(self) -> None:
        pan = sum(_KEY_VECTORS[k][0] for k in self._held_keys if k in _KEY_VECTORS)
        tilt = sum(_KEY_VECTORS[k][1] for k in self._held_keys if k in _KEY_VECTORS)
        if pan == 0 and tilt == 0:
            self.stop_motion()
            return
        self.start_move(max(-1.0, min(1.0, pan)), max(-1.0, min(1.0, tilt)), 0.0)

    # ----- worker feedback -----
    def _set_presets(self, presets: list[PtzPreset]) -> None:
        current = self._selected_preset()
        self.preset_list.clear()
        for preset in presets:
            item = QListWidgetItem(preset.display_name)
            item.setData(Qt.ItemDataRole.UserRole, preset)
            item.setToolTip(f"Token: {preset.token}")
            self.preset_list.addItem(item)
            if current is not None and preset.token == current.token:
                self.preset_list.setCurrentItem(item)
        self.preset_count.setText(f"{len(presets)} 个" if self.is_bound() else "")
        if self.is_bound() and not presets:
            placeholder = QListWidgetItem("暂无预置位 · 调整好角度后保存")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            placeholder.setForeground(QColor(theme.TEXT_MUTED))
            self.preset_list.addItem(placeholder)
        self._update_preset_actions()

    def _update_preset_actions(self) -> None:
        has = self._selected_preset() is not None
        self.goto_preset_button.setEnabled(has)
        self.remove_preset_button.setEnabled(has)

    def _on_presets(self, presets: list) -> None:
        self._set_presets(list(presets))

    def _on_failed(self, message: str) -> None:
        self._moving = False
        self._focusing = False
        if "预置位" in message and self.preset_count.text() == "读取中…":
            self.preset_count.setText("不可用")
        self.feedback.emit(message, "error")

    def _on_ok(self, message: str) -> None:
        self.feedback.emit(message, "success")

    def hideEvent(self, event: object) -> None:
        self.stop_motion()
        self.stop_focus()
        self._held_keys.clear()
        super().hideEvent(event)
