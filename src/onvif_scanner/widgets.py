from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .branding import paint_logo


@dataclass(slots=True)
class LogEntry:
    timestamp: str
    level: str  # "INFO" | "OK" | "WARN" | "ERR"
    category: str  # "discovery" | "preview" | "auth" | "system"
    message: str


class StyledComboBox(QComboBox):
    """QComboBox with a custom vector chevron and configurable popup width."""

    def __init__(self, parent: QWidget | None = None, *, dark: bool = False) -> None:
        super().__init__(parent)
        self._dark = dark
        self._popup_min_width = 0
        self.setProperty("darkCombo", dark)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_popup_min_width(self, width: int) -> None:
        self._popup_min_width = max(0, width)

    def showPopup(self) -> None:
        view = self.view()
        if view is not None:
            min_w = max(self.width(), self._popup_min_width)
            view.setMinimumWidth(min_w)
        super().showPopup()

    def paintEvent(self, event: object) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            color = QColor("#5b6673")
            color.setAlpha(150)
        elif self.underMouse():
            color = QColor("#e6edf3")
        else:
            color = QColor("#8b98a5")
        cx = self.width() - 14.0
        cy = self.height() / 2.0 + 0.5
        chevron = QPolygonF(
            [
                QPointF(cx - 4.2, cy - 2.2),
                QPointF(cx, cy + 2.2),
                QPointF(cx + 4.2, cy - 2.2),
            ]
        )
        pen = QPen(
            color,
            1.6,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(chevron)
        painter.end()


class StatusDot(QWidget):
    """Crisp status indicator with animated pulsing halo when working."""

    _COLORS = {
        "online": "#34d399",
        "working": "#38bdf8",
        "paused": "#fbbf24",
        "error": "#f87171",
        "idle": "#5b6673",
    }

    def __init__(self, state: str = "idle", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self._phase = 0.0
        self.setFixedSize(14, 14)
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._advance)
        self.set_state(state)

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        if state not in self._COLORS:
            state = "idle"
        self._state = state
        if state == "working":
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._phase = 0.0
        self.update()

    def _advance(self) -> None:
        if not self.isVisible():
            return
        self._phase = (self._phase + 0.08) % 1.0
        self.update()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QColor(self._COLORS[self._state])
        center = QPointF(self.width() / 2.0, self.height() / 2.0)

        if self._state == "working":
            halo_radius = 3.6 + 3.2 * self._phase
            halo_alpha = int(140 * (1.0 - self._phase))
            halo = QColor(base)
            halo.setAlpha(max(0, halo_alpha))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(center, halo_radius, halo_radius)
        elif self._state == "online":
            glow = QColor(base)
            glow.setAlpha(46)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(center, 5.8, 5.8)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(base)
        painter.drawEllipse(center, 3.6, 3.6)
        painter.end()


class ScanProgressBar(QWidget):
    """Thin animated ocean-blue progress indicator for WS-Discovery scans."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(4)
        self._progress = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutQuad)
        self._animation.valueChanged.connect(self._on_value)
        self.setVisible(False)

    def _on_value(self, value: object) -> None:
        self._progress = float(value)
        self.update()

    def start(self, duration_ms: int = 5000) -> None:
        self._animation.stop()
        self._progress = 0.04
        self._animation.setDuration(max(200, duration_ms))
        self._animation.setStartValue(0.04)
        self._animation.setEndValue(0.96)
        self.setVisible(True)
        self.update()
        self._animation.start()

    def finish(self) -> None:
        self._animation.stop()
        self._progress = 1.0
        self.update()
        QTimer.singleShot(220, self.stop)

    def stop(self) -> None:
        self._animation.stop()
        self._progress = 0.0
        self.setVisible(False)

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#18212b"))
        painter.drawRoundedRect(rect, 2, 2)

        fill_width = max(8.0, rect.width() * min(1.0, max(0.0, self._progress)))
        fill_rect = QRectF(0, 0, fill_width, rect.height())
        gradient = QLinearGradient(0, 0, fill_rect.right(), 0)
        gradient.setColorAt(0.0, QColor("#0ea5e9"))
        gradient.setColorAt(1.0, QColor("#2dd4bf"))
        painter.setBrush(gradient)
        painter.drawRoundedRect(fill_rect, 2, 2)
        painter.end()


class ToastBanner(QWidget):
    """Non-blocking animated floating pill notification."""

    _PALETTES = {
        "info": ("#17202a", "#38bdf8", "#e6edf3"),
        "success": ("#122421", "#34d399", "#e6edf3"),
        "warning": ("#2a2114", "#fbbf24", "#fdf6e3"),
        "error": ("#2a1517", "#f87171", "#fdecec"),
    }

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._message = ""
        self._kind = "info"
        self._opacity = 0.0
        self._slide_offset = -10.0

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(2200)
        self._hide_timer.timeout.connect(self._fade_out)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self._anim.finished.connect(self._on_anim_finished)
        self._fading_out = False
        self.hide()

    def _on_anim_value(self, value: object) -> None:
        progress = float(value)
        self._opacity = progress
        self._slide_offset = (1.0 - progress) * -12.0
        self.reposition()
        self.update()

    def _on_anim_finished(self) -> None:
        if self._fading_out:
            self.hide()

    def show_message(self, message: str, kind: str = "info", duration_ms: int = 2200) -> None:
        self._message = message.strip()
        if not self._message:
            return
        self._kind = kind if kind in self._PALETTES else "info"
        font = QFont(self.font())
        font.setPointSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        self.setFont(font)
        fm = self.fontMetrics()
        width = min(max(200, fm.horizontalAdvance(self._message) + 52), 540)
        self.setFixedSize(width, 38)
        self._fading_out = False
        self._hide_timer.setInterval(max(800, duration_ms))
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(self._opacity if self._opacity > 0.1 else 0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._hide_timer.start()

    def _fade_out(self) -> None:
        self._fading_out = True
        self._anim.stop()
        self._anim.setStartValue(self._opacity)
        self._anim.setEndValue(0.0)
        self._anim.start()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        x = (parent.width() - self.width()) // 2
        y = int(18 + self._slide_offset)
        self.move(x, y)

    def paintEvent(self, _event: object) -> None:
        if self._opacity <= 0.01:
            return
        bg_hex, dot_hex, fg_hex = self._PALETTES[self._kind]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._opacity)

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        # soft drop shadow, tinted hairline border in the tone colour
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 70))
        painter.drawRoundedRect(rect.translated(0, 2), rect.height() / 2.0, rect.height() / 2.0)
        border = QColor(dot_hex)
        border.setAlpha(90)
        painter.setPen(QPen(border, 1))
        painter.setBrush(QColor(bg_hex))
        painter.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(dot_hex))
        painter.drawEllipse(QPointF(20, rect.center().y()), 4.2, 4.2)

        painter.setPen(QColor(fg_hex))
        text_rect = QRectF(32, 0, self.width() - 46, self.height())
        elided = self.fontMetrics().elidedText(
            self._message, Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )
        painter.end()


class _BrandMark(QWidget):
    """Sidebar logo, painted from the shared vector brand mark."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(36, 36)

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        paint_logo(painter, QRectF(0, 0, self.width(), self.height()))
        painter.end()


class _NavButton(QPushButton):
    """Sidebar nav row with optional right-aligned numeric badge."""

    def __init__(
        self, text: str, icon_name: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("navButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(40)
        self._icon_name = icon_name
        if icon_name:
            self.setIconSize(QSize(17, 17))
            self._refresh_icon(False)

    def _refresh_icon(self, active: bool) -> None:
        if self._icon_name:
            self.setIcon(
                make_vector_icon(self._icon_name, "#2dd4bf" if active else "#8b98a5", 17)
            )
        self._badge_text = ""
        self._badge_tone = "neutral"

    def set_badge(self, text: str, tone: str = "neutral") -> None:
        self._badge_text = text
        self._badge_tone = tone
        self.update()

    def paintEvent(self, event: object) -> None:
        super().paintEvent(event)
        if not self._badge_text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setPointSize(10)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        fm = painter.fontMetrics()
        pill_w = max(20, fm.horizontalAdvance(self._badge_text) + 12)
        pill_h = 18
        rect = QRectF(
            self.width() - pill_w - 10,
            (self.height() - pill_h) / 2.0,
            pill_w,
            pill_h,
        )
        if self._badge_tone == "error":
            bg, fg = QColor("#3a1d21"), QColor("#fca5a5")
        elif self._badge_tone == "active":
            bg, fg = QColor("#113a35"), QColor("#5eead4")
        else:
            bg, fg = QColor("#1c2530"), QColor("#9aa7b4")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(rect, 9, 9)
        painter.setPen(fg)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._badge_text)
        painter.end()


class SidebarNav(QFrame):
    """Animated dark slate sidebar with sliding active indicator and live badges."""

    nav_changed = Signal(int)

    def __init__(self, version: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setFixedWidth(216)
        self._active_index = 0
        self._indicator_y = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_indicator_step)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        brand_row.addWidget(_BrandMark(self))
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        brand_title = QLabel("ONVIF Deck")
        brand_title.setObjectName("brand")
        brand_sub = QLabel("摄像头监看工作台")
        brand_sub.setObjectName("brandSub")
        brand_text.addWidget(brand_title)
        brand_text.addWidget(brand_sub)
        brand_row.addLayout(brand_text, 1)
        layout.addLayout(brand_row)

        layout.addSpacing(22)
        section = QLabel("工作区")
        section.setObjectName("sidebarSection")
        layout.addWidget(section)
        layout.addSpacing(2)

        self.buttons: list[_NavButton] = []
        items = (
            ("设备发现", "radar"),
            ("实时预览", "grid"),
            ("凭据管理", "key"),
            ("运行日志", "logs"),
        )
        for index, (label, icon_name) in enumerate(items):
            btn = _NavButton(label, icon_name, self)
            btn.setProperty("active", index == 0)
            btn.clicked.connect(
                lambda _checked=False, idx=index: self.nav_changed.emit(idx)
            )
            layout.addWidget(btn)
            self.buttons.append(btn)

        layout.addStretch(1)

        status_card = QFrame()
        status_card.setObjectName("sidebarStatusCard")
        card_layout = QVBoxLayout(status_card)
        card_layout.setContentsMargins(10, 9, 10, 9)
        card_layout.setSpacing(3)
        status_top = QLabel("ONVIF Media2 / Media1 · PTZ")
        status_top.setObjectName("sidebarStatusTitle")
        status_top.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_bottom = QLabel("FFmpeg 低延迟 · TCP/UDP 自适应")
        status_bottom.setObjectName("sidebarStatusSub")
        status_bottom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(status_top)
        card_layout.addWidget(status_bottom)
        layout.addWidget(status_card)

        self.version_label = QLabel(f"v{version}")
        self.version_label.setObjectName("sidebarVersion")
        self.version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.version_label)

    def _on_indicator_step(self, value: object) -> None:
        self._indicator_y = float(value)
        self.update()

    def set_badge(self, index: int, text: str, tone: str = "neutral") -> None:
        if 0 <= index < len(self.buttons):
            self.buttons[index].set_badge(text, tone)

    def set_active(self, index: int, *, animate: bool = True) -> None:
        if not (0 <= index < len(self.buttons)):
            return
        self._active_index = index
        for btn_idx, btn in enumerate(self.buttons):
            is_active = btn_idx == index
            btn.setProperty("active", is_active)
            btn._refresh_icon(is_active)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()

        target_y = float(self.buttons[index].y())
        if target_y <= 0.0:
            QTimer.singleShot(0, lambda idx=index: self._snap_indicator(idx))
            return
        if not animate:
            self._anim.stop()
            self._indicator_y = target_y
            self.update()
            return
        start_y = self._indicator_y if self._indicator_y > 0.0 else target_y
        self._anim.stop()
        self._anim.setStartValue(start_y)
        self._anim.setEndValue(target_y)
        self._anim.start()

    def _snap_indicator(self, index: int) -> None:
        if 0 <= index < len(self.buttons):
            self._indicator_y = float(self.buttons[index].y())
            self.update()

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        self._snap_indicator(self._active_index)

    def paintEvent(self, event: object) -> None:
        super().paintEvent(event)
        if not self.buttons:
            return
        active_btn = self.buttons[self._active_index]
        y = self._indicator_y if self._indicator_y > 0.0 else float(active_btn.y())
        if y <= 0.0:
            return
        h = float(active_btn.height())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        pill_rect = QRectF(3, y + 10, 3, max(12.0, h - 20))
        path.addRoundedRect(pill_rect, 1.5, 1.5)
        painter.fillPath(path, QColor("#2dd4bf"))
        painter.end()


class FilterChipGroup(QWidget):
    """Compact row of mutually exclusive filter chips."""

    filter_changed = Signal(str)

    def __init__(
        self, options: list[tuple[str, str]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for index, (value, label) in enumerate(options):
            btn = QPushButton(label)
            btn.setObjectName("filterChip")
            btn.setCheckable(True)
            btn.setChecked(index == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._group.addButton(btn)
            self._buttons[value] = btn
            btn.toggled.connect(
                lambda checked, val=value: checked and self.filter_changed.emit(val)
            )
            layout.addWidget(btn)

    def current_value(self) -> str:
        for val, btn in self._buttons.items():
            if btn.isChecked():
                return val
        return ""

    def set_value(self, value: str) -> None:
        btn = self._buttons.get(value)
        if btn and not btn.isChecked():
            btn.setChecked(True)


def make_size_hint(width: int, height: int) -> QSize:
    return QSize(width, height)


def make_vector_icon(name: str, color: str = "#e2e8f0", size: int = 16) -> QIcon:
    """Draw sharp, font-independent monochrome vector icons for tool buttons."""
    px = size * 2
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2.0, 2.0)

    c = QColor(color)
    pen = QPen(
        c, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin
    )
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == "refresh":
        painter.drawArc(QRectF(3.0, 3.0, 10.0, 10.0), 40 * 16, 290 * 16)
        head = QPolygonF(
            [QPointF(10.8, 2.5), QPointF(13.2, 5.2), QPointF(9.9, 5.6)]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawPolygon(head)
    elif name == "pause":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawRoundedRect(QRectF(4.2, 3.2, 2.6, 9.6), 0.9, 0.9)
        painter.drawRoundedRect(QRectF(9.2, 3.2, 2.6, 9.6), 0.9, 0.9)
    elif name == "play":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawPolygon(
            QPolygonF([QPointF(4.5, 3.0), QPointF(12.6, 8.0), QPointF(4.5, 13.0)])
        )
    elif name == "copy":
        painter.drawRoundedRect(QRectF(5.6, 2.8, 7.2, 8.4), 1.4, 1.4)
        painter.drawLine(QPointF(3.4, 5.4), QPointF(3.4, 12.2))
        painter.drawLine(QPointF(3.4, 12.2), QPointF(9.6, 12.2))
    elif name == "check":
        pen.setWidthF(1.9)
        painter.setPen(pen)
        painter.drawPolyline(
            QPolygonF([QPointF(3.2, 8.3), QPointF(6.5, 11.6), QPointF(12.8, 4.6)])
        )
    elif name == "camera":
        painter.drawRoundedRect(QRectF(2.4, 4.5, 11.2, 8.0), 1.8, 1.8)
        painter.drawLine(QPointF(5.8, 4.5), QPointF(6.8, 3.0))
        painter.drawLine(QPointF(6.8, 3.0), QPointF(9.2, 3.0))
        painter.drawLine(QPointF(9.2, 3.0), QPointF(10.2, 4.5))
        painter.drawEllipse(QRectF(6.0, 6.5, 4.0, 4.0))
    elif name == "maximize":
        painter.drawPolyline(
            QPolygonF([QPointF(2.8, 6.2), QPointF(2.8, 2.8), QPointF(6.2, 2.8)])
        )
        painter.drawPolyline(
            QPolygonF([QPointF(9.8, 2.8), QPointF(13.2, 2.8), QPointF(13.2, 6.2)])
        )
        painter.drawPolyline(
            QPolygonF([QPointF(13.2, 9.8), QPointF(13.2, 13.2), QPointF(9.8, 13.2)])
        )
        painter.drawPolyline(
            QPolygonF([QPointF(6.2, 13.2), QPointF(2.8, 13.2), QPointF(2.8, 9.8)])
        )
    elif name == "close":
        painter.drawLine(QPointF(4.0, 4.0), QPointF(12.0, 12.0))
        painter.drawLine(QPointF(12.0, 4.0), QPointF(4.0, 12.0))
    elif name == "radar":
        painter.drawEllipse(QRectF(2.0, 2.0, 12.0, 12.0))
        painter.drawEllipse(QRectF(5.0, 5.0, 6.0, 6.0))
        painter.drawLine(QPointF(8.0, 8.0), QPointF(12.6, 3.4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawEllipse(QPointF(8.0, 8.0), 1.3, 1.3)
    elif name == "grid":
        for gx, gy in ((2.5, 2.5), (8.8, 2.5), (2.5, 8.8), (8.8, 8.8)):
            painter.drawRoundedRect(QRectF(gx, gy, 4.7, 4.7), 1.2, 1.2)
    elif name == "key":
        painter.drawEllipse(QRectF(2.2, 5.2, 5.6, 5.6))
        painter.drawLine(QPointF(7.8, 8.0), QPointF(13.8, 8.0))
        painter.drawLine(QPointF(11.6, 8.0), QPointF(11.6, 10.6))
        painter.drawLine(QPointF(13.6, 8.0), QPointF(13.6, 10.0))
    elif name == "logs":
        painter.drawRoundedRect(QRectF(2.6, 2.2, 10.8, 11.6), 1.8, 1.8)
        for ly in (5.6, 8.0, 10.4):
            painter.drawLine(QPointF(5.2, ly), QPointF(10.8, ly))
    elif name == "joystick":
        painter.drawEllipse(QRectF(2.0, 2.0, 12.0, 12.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawEllipse(QPointF(8.0, 8.0), 2.2, 2.2)
        for tri in (
            ((8.0, 3.4), (6.6, 5.2), (9.4, 5.2)),
            ((8.0, 12.6), (6.6, 10.8), (9.4, 10.8)),
            ((3.4, 8.0), (5.2, 6.6), (5.2, 9.4)),
            ((12.6, 8.0), (10.8, 6.6), (10.8, 9.4)),
        ):
            painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in tri]))
    elif name in ("up", "down", "left", "right", "up-left", "up-right", "down-left", "down-right"):
        angles = {
            "up": 0, "up-right": 45, "right": 90, "down-right": 135,
            "down": 180, "down-left": 225, "left": 270, "up-left": 315,
        }
        painter.translate(8.0, 8.0)
        painter.rotate(angles[name])
        pen.setWidthF(1.9)
        painter.setPen(pen)
        painter.drawPolyline(
            QPolygonF([QPointF(-4.0, 2.0), QPointF(0.0, -2.2), QPointF(4.0, 2.0)])
        )
    elif name == "plus":
        painter.drawLine(QPointF(8.0, 3.0), QPointF(8.0, 13.0))
        painter.drawLine(QPointF(3.0, 8.0), QPointF(13.0, 8.0))
    elif name == "minus":
        painter.drawLine(QPointF(3.0, 8.0), QPointF(13.0, 8.0))
    elif name == "home":
        painter.drawPolyline(
            QPolygonF([QPointF(2.5, 8.0), QPointF(8.0, 2.8), QPointF(13.5, 8.0)])
        )
        painter.drawPolyline(
            QPolygonF(
                [QPointF(4.2, 6.8), QPointF(4.2, 13.2), QPointF(11.8, 13.2), QPointF(11.8, 6.8)]
            )
        )
    elif name == "bookmark":
        painter.drawPolygon(
            QPolygonF(
                [QPointF(4.2, 2.6), QPointF(11.8, 2.6), QPointF(11.8, 13.4),
                 QPointF(8.0, 10.6), QPointF(4.2, 13.4)]
            )
        )
    elif name == "trash":
        painter.drawLine(QPointF(2.8, 4.4), QPointF(13.2, 4.4))
        painter.drawLine(QPointF(6.4, 4.4), QPointF(6.8, 2.6))
        painter.drawLine(QPointF(6.8, 2.6), QPointF(9.2, 2.6))
        painter.drawLine(QPointF(9.2, 2.6), QPointF(9.6, 4.4))
        painter.drawPolyline(
            QPolygonF(
                [QPointF(4.2, 4.4), QPointF(5.0, 13.4), QPointF(11.0, 13.4), QPointF(11.8, 4.4)]
            )
        )
    elif name == "focus":
        for a, b, cx_, cy_ in ((2.6, 2.6, 1, 1), (13.4, 2.6, -1, 1), (2.6, 13.4, 1, -1), (13.4, 13.4, -1, -1)):
            painter.drawLine(QPointF(a, b), QPointF(a + 3.0 * cx_, b))
            painter.drawLine(QPointF(a, b), QPointF(a, b + 3.0 * cy_))
        painter.drawEllipse(QRectF(5.6, 5.6, 4.8, 4.8))
    elif name == "scan":
        painter.drawArc(QRectF(2.5, 2.5, 11.0, 11.0), 30 * 16, 300 * 16)
        painter.drawLine(QPointF(8.0, 8.0), QPointF(12.0, 4.6))
    elif name == "add":
        painter.drawRoundedRect(QRectF(2.5, 2.5, 11.0, 11.0), 2.4, 2.4)
        painter.drawLine(QPointF(8.0, 5.2), QPointF(8.0, 10.8))
        painter.drawLine(QPointF(5.2, 8.0), QPointF(10.8, 8.0))
    elif name == "stop":
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(c)
        painter.drawRoundedRect(QRectF(4.0, 4.0, 8.0, 8.0), 1.6, 1.6)

    painter.end()
    pixmap.setDevicePixelRatio(2.0)
    return QIcon(pixmap)

