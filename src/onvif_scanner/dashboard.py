from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (
    QEvent,
    QMimeData,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDrag,
    QFont,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .credentials import DEFAULT_PROFILE, Credential
from .models import DeviceDetails, DiscoveredDevice, StreamProfile
from .preview import PreviewThread, safe_display_uri, uri_with_credentials
from .widgets import StatusDot, StyledComboBox, make_vector_icon

DEVICE_MIME = "application/x-onvif-device-key"
TILE_MIME = "application/x-onvif-tile-index"
_RECONNECT_BACKOFF_SECONDS = (2, 4, 8)


def copy_text(value: str) -> None:
    QApplication.clipboard().setText(value)


def stream_text(
    stream: StreamProfile, username: str = "", password: str = ""
) -> str:
    return "\n".join(
        (
            f"通道: {stream.channel_label}",
            f"码流: {stream.stream_role}",
            f"Profile: {stream.profile_name} ({stream.token})",
            f"编码: {stream.encoding or '-'}",
            f"分辨率: {stream.resolution}",
            f"帧率: {stream.frame_rate:g} FPS" if stream.frame_rate else "帧率: -",
            f"码率: {stream.bitrate_kbps} kbps" if stream.bitrate_kbps else "码率: -",
            f"RTSP: {uri_with_credentials(stream.rtsp_uri, username, password)}"
            if stream.rtsp_uri
            else f"RTSP: {stream.error or '-'}",
        )
    )


def device_text(
    details: DeviceDetails, username: str = "", password: str = ""
) -> str:
    info = details.information
    lines = [
        f"设备名称: {details.discovery.display_name}",
        f"IP 地址: {details.discovery.host}",
        f"厂商 / 型号: {info.title or '-'}",
        f"固件版本: {info.firmware_version or '-'}",
        f"序列号: {info.serial_number or '-'}",
        f"硬件标识: {info.hardware_id or '-'}",
        f"ONVIF 协议: {details.media_protocol}",
        f"设备服务: {details.discovery.device_service_url}",
        f"媒体服务: {details.media_service_url or '-'}",
    ]
    for index, stream in enumerate(details.streams, start=1):
        lines.extend(
            ("", f"[码流 {index}]", stream_text(stream, username, password))
        )
    return "\n".join(lines)


def _short_stream_label(stream: StreamProfile) -> str:
    channel = (stream.channel_label or stream.profile_name or "通道").replace(
        "通道 ", "CH"
    )
    channel = channel.replace(" · ", " ")
    role = stream.stream_role or ""
    if role:
        return f"{channel} · {role}"
    return channel


def _full_stream_label(stream: StreamProfile) -> str:
    parts = [
        stream.channel_label or stream.profile_name,
        stream.stream_role,
        stream.encoding,
        stream.resolution if stream.width and stream.height else "",
    ]
    return " · ".join(part for part in parts if part) or stream.token


class _FullTextPopupDelegate(QStyledItemDelegate):
    """Display rich tooltip text inside combo popup menus while keeping closed box compact."""

    def displayText(self, value: object, locale: object) -> str:
        return str(value)

    def initStyleOption(self, option: object, index: object) -> None:
        super().initStyleOption(option, index)
        popup_text = index.data(Qt.ItemDataRole.UserRole + 1)
        if popup_text:
            option.text = str(popup_text)


class PreviewSurface(QWidget):
    """Custom-painted video surface with zero per-frame QPixmap.scaled allocation."""

    retry_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("videoSurface")
        self.setMinimumSize(160, 96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._image: QImage | None = None
        self._message = "拖入摄像头或点击右上角加入"
        self._connecting = False
        self._error = False
        self._drop_target = False
        self._spinner_angle = 0

        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(50)
        self._spinner_timer.timeout.connect(self._tick_spinner)

        self.retry_button = QPushButton("重试连接", self)
        self.retry_button.setObjectName("tileRetryButton")
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setFixedSize(96, 30)
        self.retry_button.hide()
        self.retry_button.clicked.connect(self.retry_requested)

    def _tick_spinner(self) -> None:
        if not self.isVisible():
            return
        self._spinner_angle = (self._spinner_angle + 24) % 360
        self.update()

    def _position_retry(self) -> None:
        cx = (self.width() - self.retry_button.width()) // 2
        cy = min(self.height() - 40, self.height() // 2 + 26)
        self.retry_button.move(max(8, cx), max(8, cy))

    def show_image(self, image: QImage) -> None:
        self._image = image
        self._connecting = False
        self._error = False
        self._spinner_timer.stop()
        self.retry_button.hide()
        self.update()

    def set_connecting(self, message: str) -> None:
        self._image = None
        self._message = message
        self._connecting = True
        self._error = False
        self.retry_button.hide()
        if not self._spinner_timer.isActive():
            self._spinner_timer.start()
        self.update()

    def set_error(self, message: str, *, allow_retry: bool = True) -> None:
        self._image = None
        self._message = message
        self._connecting = False
        self._error = True
        self._spinner_timer.stop()
        self.retry_button.setVisible(allow_retry)
        if allow_retry:
            self._position_retry()
            self.retry_button.raise_()
        self.update()

    def set_placeholder(self, message: str) -> None:
        self._image = None
        self._message = message
        self._connecting = False
        self._error = False
        self._spinner_timer.stop()
        self.retry_button.hide()
        self.update()

    def set_drop_target(self, active: bool) -> None:
        if self._drop_target != active:
            self._drop_target = active
            self.update()

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        if self.retry_button.isVisible():
            self._position_retry()

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        rect = self.rect()
        painter.fillRect(rect, QColor("#060a10"))

        if self._image is not None and not self._image.isNull():
            img_w = self._image.width()
            img_h = self._image.height()
            if img_w > 0 and img_h > 0:
                scale = min(rect.width() / img_w, rect.height() / img_h)
                draw_w = img_w * scale
                draw_h = img_h * scale
                target = QRectF(
                    (rect.width() - draw_w) / 2.0,
                    (rect.height() - draw_h) / 2.0,
                    draw_w,
                    draw_h,
                )
                painter.drawImage(target, self._image)
        elif self._connecting:
            cx = rect.width() / 2.0
            cy = rect.height() / 2.0 - 16.0
            arc_rect = QRectF(cx - 17, cy - 17, 34, 34)
            painter.setPen(QPen(QColor(148, 163, 184, 55), 3.0))
            painter.drawEllipse(arc_rect)
            pen = QPen(QColor("#38bdf8"), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawArc(arc_rect, (90 - self._spinner_angle) * 16, -110 * 16)

            painter.setPen(QColor("#cbd5e1"))
            text_rect = QRectF(16, cy + 28, max(20, rect.width() - 32), 46)
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._message,
            )
        elif self._error:
            cy = rect.height() / 2.0 - 22.0
            painter.setPen(QColor("#f87171"))
            icon_font = QFont(self.font())
            icon_font.setPointSize(16)
            icon_font.setWeight(QFont.Weight.Bold)
            painter.setFont(icon_font)
            painter.drawText(
                QRectF(16, cy - 26, max(20, rect.width() - 32), 26),
                Qt.AlignmentFlag.AlignCenter,
                "!",
            )
            painter.setFont(self.font())
            painter.setPen(QColor("#fca5a5"))
            text_rect = QRectF(18, cy + 2, max(20, rect.width() - 36), 44)
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._message,
            )
        else:
            pad_x = min(22, max(10, rect.width() // 10))
            pad_y = min(20, max(10, rect.height() // 8))
            inner = QRectF(
                pad_x,
                pad_y,
                max(20, rect.width() - pad_x * 2),
                max(20, rect.height() - pad_y * 2),
            )
            dash_pen = QPen(QColor("#1e293b"), 1.2, Qt.PenStyle.DashLine)
            painter.setPen(dash_pen)
            painter.setBrush(QColor(15, 23, 42, 90))
            painter.drawRoundedRect(inner, 8, 8)

            plus_font = QFont(self.font())
            plus_font.setPointSize(20)
            painter.setFont(plus_font)
            painter.setPen(QColor("#475569"))
            painter.drawText(
                QRectF(inner.left(), inner.center().y() - 28, inner.width(), 28),
                Qt.AlignmentFlag.AlignCenter,
                "＋",
            )
            painter.setFont(self.font())
            painter.setPen(QColor("#64748b"))
            painter.drawText(
                QRectF(inner.left() + 8, inner.center().y() + 4, inner.width() - 16, 36),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                self._message,
            )

        if self._drop_target:
            painter.setPen(QPen(QColor("#38bdf8"), 2.5))
            painter.setBrush(QColor(56, 189, 248, 28))
            painter.drawRect(rect.adjusted(1, 1, -2, -2))
        painter.end()


class DeviceCard(QFrame):
    clicked = Signal(str)
    add_requested = Signal(str)
    copy_requested = Signal(str)
    read_requested = Signal(str)

    def __init__(self, key: str, device: DiscoveredDevice) -> None:
        super().__init__()
        self.key = key
        self.device = device
        self.details: DeviceDetails | None = None
        self._has_error = False
        self._is_loading = False
        self.setObjectName("deviceCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 10, 10)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.status_dot = StatusDot("idle")
        self.name_label = QLabel(device.display_name)
        self.name_label.setObjectName("deviceName")
        self.name_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.stream_badge = QLabel("待读取")
        self.stream_badge.setObjectName("badge")
        self.ptz_badge = QLabel("云台")
        self.ptz_badge.setObjectName("ptzBadge")
        self.ptz_badge.setToolTip("设备支持 PTZ 云台控制")
        self.ptz_badge.hide()
        top.addWidget(self.status_dot)
        top.addWidget(self.name_label, 1)
        top.addWidget(self.ptz_badge)
        top.addWidget(self.stream_badge)
        layout.addLayout(top)

        middle = QHBoxLayout()
        self.ip_label = QLabel(device.host)
        self.ip_label.setObjectName("monoMuted")
        self.ip_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.model_label = QLabel("ONVIF 设备")
        self.model_label.setObjectName("muted")
        self.model_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.model_label.setMaximumWidth(148)
        self.model_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        middle.addWidget(self.ip_label)
        middle.addWidget(self.model_label, 1)
        layout.addLayout(middle)

        actions = QHBoxLayout()
        actions.setSpacing(5)
        self.status_label = QLabel("已发现，待读取")
        self.status_label.setObjectName("cardStatus")
        self.status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.read_button = QToolButton()
        self.read_button.setObjectName("inlineCopyBtn")
        self.read_button.setIcon(make_vector_icon("refresh", "#9aa7b4", 14))
        self.read_button.setIconSize(QSize(14, 14))
        self.read_button.setFixedSize(28, 26)
        self.read_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.read_button.setToolTip("读取设备信息")
        self.copy_button = QToolButton()
        self.copy_button.setObjectName("cardCopyBtn")
        self.copy_button.setText("复制")
        self.copy_button.setFixedHeight(26)
        self.copy_button.setMinimumWidth(44)
        self.copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_button.setToolTip("复制设备信息（RTSP 含凭据）")
        self.add_button = QPushButton("预览")
        self.add_button.setFixedSize(52, 26)
        self.add_button.setToolTip("加入实时预览")
        self.add_button.setObjectName("miniPrimary")
        actions.addWidget(self.status_label, 1)
        actions.addWidget(self.read_button)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.add_button)
        layout.addLayout(actions)

        self.add_button.clicked.connect(lambda: self.add_requested.emit(self.key))
        self.copy_button.clicked.connect(lambda: self.copy_requested.emit(self.key))
        self.read_button.clicked.connect(lambda: self.read_requested.emit(self.key))

    def channel_count(self) -> int:
        if not self.details:
            return 0
        return len(
            {
                stream.source_token or stream.source_config_name or "__unknown__"
                for stream in self.details.streams
            }
        )

    def has_error(self) -> bool:
        return self._has_error

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_status(
        self, message: str, *, error: bool = False, working: bool = False
    ) -> None:
        self._has_error = error
        self._is_loading = working
        self.status_label.setText(message)
        self.status_label.setProperty("error", error)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        if error:
            self.status_dot.set_state("error")
        elif working:
            self.status_dot.set_state("working")
        elif self.details is not None:
            self.status_dot.set_state("online")
        else:
            self.status_dot.set_state("idle")

    def update_discovery(self, device: DiscoveredDevice) -> None:
        self.device = device
        self.ip_label.setText(device.host)
        if self.details is None:
            self.name_label.setText(device.display_name)

    def set_details(self, details: DeviceDetails) -> None:
        self.details = details
        info = details.information
        self.name_label.setText(details.discovery.display_name or info.title)
        self.model_label.setText(info.title or "ONVIF 设备")
        self.model_label.setToolTip(info.title or "ONVIF 设备")
        channels = self.channel_count()
        self.stream_badge.setText(f"{channels} 通道 · {len(details.streams)} 码流")
        self.ptz_badge.setVisible(details.supports_ptz)
        self.set_status(f"在线 · {details.media_protocol}", error=False, working=False)

    def mousePressEvent(self, event: object) -> None:
        self.clicked.emit(self.key)
        super().mousePressEvent(event)


class DeviceList(QListWidget):
    device_selected = Signal(str)
    add_requested = Signal(str)
    copy_requested = Signal(str)
    read_requested = Signal(str)
    remove_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("deviceList")
        self.setSpacing(6)
        self.setDragEnabled(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.cards: dict[str, DeviceCard] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self._query = ""
        self._filter_mode = "all"
        self.itemSelectionChanged.connect(self._selection_changed)
        self.customContextMenuRequested.connect(self._context_menu)

    def add_device(self, key: str, device: DiscoveredDevice) -> DeviceCard:
        if key in self.cards:
            return self.cards[key]
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setSizeHint(QSize(260, 114))
        card = DeviceCard(key, device)
        card.clicked.connect(self.select_key)
        card.add_requested.connect(self.add_requested)
        card.copy_requested.connect(self.copy_requested)
        card.read_requested.connect(self.read_requested)
        self.addItem(item)
        self.setItemWidget(item, card)
        self.cards[key] = card
        self.items[key] = item
        self._apply_filter_to_item(key, item)
        if self.count() == 1:
            self.setCurrentItem(item)
        return card

    def select_key(self, key: str) -> None:
        item = self.items.get(key)
        if item:
            self.setCurrentItem(item)

    def remove_device(self, key: str) -> None:
        item = self.items.pop(key, None)
        card = self.cards.pop(key, None)
        if item is None:
            return
        row = self.row(item)
        self.blockSignals(True)
        self.takeItem(row)
        self.blockSignals(False)
        if card is not None:
            card.deleteLater()
        if self.count():
            self.setCurrentRow(min(row, self.count() - 1))
        else:
            self._selection_changed()

    def selected_key(self) -> str:
        item = self.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def filter(self, query: str) -> None:
        self._query = query.strip().lower()
        self.apply_filters()

    def set_filter_mode(self, mode: str) -> None:
        self._filter_mode = mode or "all"
        self.apply_filters()

    def apply_filters(self) -> None:
        for key, item in self.items.items():
            self._apply_filter_to_item(key, item)

    def _apply_filter_to_item(self, key: str, item: QListWidgetItem) -> None:
        card = self.cards[key]
        encodings = ""
        if card.details:
            encodings = " ".join(s.encoding for s in card.details.streams if s.encoding)
        haystack = (
            f"{card.device.host} {card.name_label.text()} {card.model_label.text()} "
            f"{encodings}"
        ).lower()
        text_match = not self._query or self._query in haystack
        if self._filter_mode == "online":
            mode_match = card.details is not None and not card.has_error()
        elif self._filter_mode == "attention":
            mode_match = card.has_error() or card.details is None
        elif self._filter_mode == "multichannel":
            mode_match = card.channel_count() >= 2
        else:
            mode_match = True
        item.setHidden(not (text_match and mode_match))

    def _selection_changed(self) -> None:
        selected = self.selected_key()
        for key, card in self.cards.items():
            card.set_selected(key == selected)
        if selected:
            self.device_selected.emit(selected)

    def startDrag(self, supported_actions: Qt.DropAction) -> None:
        key = self.selected_key()
        if not key:
            return
        mime = QMimeData()
        mime.setData(DEVICE_MIME, key.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def _context_menu(self, position: object) -> None:
        item = self.itemAt(position)
        if not item:
            return
        self.setCurrentItem(item)
        key = self.selected_key()
        menu = QMenu(self)
        add_action = QAction("加入预览", menu)
        read_action = QAction("重新读取", menu)
        copy_action = QAction("复制设备信息", menu)
        copy_ip_action = QAction("复制 IP 地址", menu)
        remove_action = QAction("从列表移除", menu)
        add_action.triggered.connect(lambda: self.add_requested.emit(key))
        read_action.triggered.connect(lambda: self.read_requested.emit(key))
        copy_action.triggered.connect(lambda: self.copy_requested.emit(key))
        card = self.cards.get(key)
        host = card.device.host if card else ""
        copy_ip_action.setEnabled(bool(host))
        copy_ip_action.triggered.connect(lambda: copy_text(host))
        remove_action.triggered.connect(lambda: self.remove_requested.emit(key))
        menu.addAction(add_action)
        menu.addAction(read_action)
        menu.addSeparator()
        menu.addAction(copy_action)
        menu.addAction(copy_ip_action)
        menu.addSeparator()
        menu.addAction(remove_action)
        menu.exec(self.viewport().mapToGlobal(position))


class CopyField(QFrame):
    copied = Signal(str)

    def __init__(self, label: str, *, mono: bool = False) -> None:
        super().__init__()
        self._label = label
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(8)
        name = QLabel(label)
        name.setObjectName("fieldName")
        name.setFixedWidth(78)
        self.value_label = QLabel("-")
        self.value_label.setObjectName("monoFieldValue" if mono else "fieldValue")
        self.value_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.value_label.setWordWrap(True)
        self.copy_button = QToolButton()
        self.copy_button.setObjectName("inlineCopyBtn")
        self.copy_button.setIcon(make_vector_icon("copy", "#9aa7b4", 14))
        self.copy_button.setIconSize(QSize(14, 14))
        self.copy_button.setFixedSize(26, 26)
        self.copy_button.setToolTip(f"复制{label}")
        self.copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_button.clicked.connect(self._on_copy)
        layout.addWidget(name)
        layout.addWidget(self.value_label, 1)
        layout.addWidget(self.copy_button)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.setInterval(1200)
        self._reset_timer.timeout.connect(self._reset_icon)

    def _on_copy(self) -> None:
        value = self.value_label.text()
        if not value or value == "-":
            return
        copy_text(value)
        self.copy_button.setIcon(make_vector_icon("check", "#34d399", 14))
        self.copy_button.setProperty("copied", True)
        self.copy_button.style().unpolish(self.copy_button)
        self.copy_button.style().polish(self.copy_button)
        self._reset_timer.start()
        self.copied.emit(f"已复制{self._label}")

    def _reset_icon(self) -> None:
        self.copy_button.setIcon(make_vector_icon("copy", "#9aa7b4", 14))
        self.copy_button.setProperty("copied", False)
        self.copy_button.style().unpolish(self.copy_button)
        self.copy_button.style().polish(self.copy_button)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value or "-")


class SecureUriField(QLineEdit):
    """Show a redacted RTSP URI while copying its credential-bearing form."""

    copied = Signal()

    def __init__(
        self,
        uri: str = "",
        username: str = "",
        password: str = "",
        fallback: str = "未获取 RTSP URI",
    ) -> None:
        super().__init__()
        self.raw_uri = uri
        self.username = username
        self.password = password
        self.fallback = fallback
        self.setObjectName("streamUri")
        self.setReadOnly(True)
        self._refresh_display()

    def _refresh_display(self) -> None:
        value = safe_display_uri(self.raw_uri) if self.raw_uri else self.fallback
        self.setText(value)
        self.setToolTip(
            "界面已隐藏密码；复制时自动加入当前设备凭据"
            if self.raw_uri
            else value
        )

    def set_credentials(self, username: str, password: str) -> None:
        self.username = username
        self.password = password

    def copy(self) -> None:
        if self.raw_uri:
            copy_text(uri_with_credentials(self.raw_uri, self.username, self.password))
            self.copied.emit()
            return
        super().copy()

    def keyPressEvent(self, event: object) -> None:
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: object) -> None:
        menu = QMenu(self)
        copy_action = menu.addAction("复制 URL（含凭据）")
        copy_action.setEnabled(bool(self.raw_uri))
        copy_action.triggered.connect(self.copy)
        menu.addAction("全选", self.selectAll)
        menu.exec(event.globalPos())


def _flash_button_copied(button: QPushButton, original_text: str) -> None:
    button.setText("✓ 已复制")
    button.setProperty("copied", True)
    button.style().unpolish(button)
    button.style().polish(button)

    def _restore() -> None:
        button.setText(original_text)
        button.setProperty("copied", False)
        button.style().unpolish(button)
        button.style().polish(button)

    QTimer.singleShot(1200, button, _restore)


class DeviceInspector(QFrame):
    """Wide device detail view used by the discovery page."""

    refresh_requested = Signal(str)
    copy_requested = Signal(str)
    add_requested = Signal(str)
    add_stream_requested = Signal(object)
    scan_requested = Signal()
    manual_add_requested = Signal()
    feedback = Signal(str, str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("deviceInspector")
        self.device_key = ""
        self.details: DeviceDetails | None = None
        self.username = ""
        self.password = ""
        self.uri_fields: list[SecureUriField] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title_label = QLabel("选择一台设备")
        self.title_label.setObjectName("inspectorTitle")
        self.protocol_badge = QLabel("")
        self.protocol_badge.setObjectName("protocolBadge")
        self.protocol_badge.hide()
        self.channel_badge = QLabel("")
        self.channel_badge.setObjectName("badge")
        self.channel_badge.hide()
        self.ptz_badge = QLabel("PTZ 云台")
        self.ptz_badge.setObjectName("ptzBadge")
        self.ptz_badge.setToolTip("支持云台控制：加入预览后可在右侧面板操作方向、变倍与预置位")
        self.ptz_badge.hide()
        title_row.addWidget(self.title_label)
        title_row.addWidget(self.protocol_badge)
        title_row.addWidget(self.channel_badge)
        title_row.addWidget(self.ptz_badge)
        title_row.addStretch(1)
        self.subtitle_label = QLabel("从左侧设备列表查看完整 ONVIF 与码流信息")
        self.subtitle_label.setObjectName("muted")
        title_box.addLayout(title_row)
        title_box.addWidget(self.subtitle_label)

        self.copy_button = QPushButton("复制全部")
        self.refresh_button = QPushButton("重新读取")
        self.preview_button = QPushButton("加入预览")
        self.preview_button.setObjectName("primary")
        header.addLayout(title_box, 1)
        header.addWidget(self.copy_button)
        header.addWidget(self.refresh_button)
        header.addWidget(self.preview_button)
        outer.addLayout(header)

        self.empty_state = QFrame()
        self.empty_state.setObjectName("emptyState")
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(32, 32, 32, 32)
        empty_layout.setSpacing(10)
        empty_layout.addStretch(1)
        empty_icon = QLabel("◎")
        empty_icon.setObjectName("emptyIcon")
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_title = QLabel("尚未选择设备")
        empty_title.setObjectName("emptyTitle")
        empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint = QLabel(
            "扫描局域网中的 ONVIF 摄像头，或手动输入 IP / Device Service URL 开始检查码流与多路预览"
        )
        empty_hint.setObjectName("hint")
        empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_hint.setWordWrap(True)
        empty_hint.setMaximumWidth(460)
        empty_actions = QHBoxLayout()
        empty_actions.setSpacing(10)
        empty_actions.addStretch(1)
        self.empty_scan_btn = QPushButton("立即扫描局域网")
        self.empty_scan_btn.setObjectName("primary")
        self.empty_manual_btn = QPushButton("手动添加摄像头")
        empty_actions.addWidget(self.empty_scan_btn)
        empty_actions.addWidget(self.empty_manual_btn)
        empty_actions.addStretch(1)

        empty_layout.addWidget(empty_icon)
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_hint, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addSpacing(8)
        empty_layout.addLayout(empty_actions)
        empty_layout.addStretch(1)
        outer.addWidget(self.empty_state, 1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("inspectorScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("scrollBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 4, 0)
        body_layout.setSpacing(12)

        overview = QFrame()
        overview.setObjectName("contentCard")
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(16, 13, 16, 14)
        overview_layout.setSpacing(8)
        overview_layout.addWidget(self._heading("设备信息", "可划选文本或点击字段右侧图标复制"))
        field_grid = QGridLayout()
        field_grid.setContentsMargins(0, 0, 0, 0)
        field_grid.setHorizontalSpacing(18)
        field_grid.setVerticalSpacing(2)
        self.fields = {
            "name": CopyField("设备名称"),
            "ip": CopyField("IP 地址", mono=True),
            "model": CopyField("厂商 / 型号"),
            "firmware": CopyField("固件版本", mono=True),
            "serial": CopyField("序列号", mono=True),
            "service": CopyField("服务地址", mono=True),
        }
        for index, field in enumerate(self.fields.values()):
            field.copied.connect(lambda msg: self.feedback.emit(msg, "success"))
            field_grid.addWidget(field, index // 2, index % 2)
        overview_layout.addLayout(field_grid)
        body_layout.addWidget(overview)

        streams = QFrame()
        streams.setObjectName("contentCard")
        self.stream_layout = QVBoxLayout(streams)
        self.stream_layout.setContentsMargins(16, 13, 16, 14)
        self.stream_layout.setSpacing(9)
        self.stream_layout.addWidget(
            self._heading("通道与码流", "界面已脱敏；复制 RTSP 将自动嵌入 URL 编码凭据")
        )
        body_layout.addWidget(streams)
        body_layout.addStretch(1)
        self.scroll.setWidget(body)
        self.scroll.setVisible(False)
        outer.addWidget(self.scroll, 1)

        self.copy_button.clicked.connect(
            lambda: self.copy_requested.emit(self.device_key)
        )
        self.refresh_button.clicked.connect(
            lambda: self.refresh_requested.emit(self.device_key)
        )
        self.preview_button.clicked.connect(
            lambda: self.add_requested.emit(self.device_key)
        )
        self.empty_scan_btn.clicked.connect(self.scan_requested)
        self.empty_manual_btn.clicked.connect(self.manual_add_requested)
        self._set_actions_enabled(False)

    @staticmethod
    def _heading(title: str, hint: str) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 2)
        label = QLabel(title)
        label.setObjectName("cardHeading")
        helper = QLabel(hint)
        helper.setObjectName("hint")
        layout.addWidget(label)
        layout.addStretch(1)
        layout.addWidget(helper)
        return widget

    def _set_actions_enabled(self, enabled: bool) -> None:
        self.copy_button.setEnabled(enabled)
        self.refresh_button.setEnabled(enabled)
        self.preview_button.setEnabled(enabled)

    def set_credentials(self, username: str, password: str) -> None:
        self.username = username
        self.password = password
        for field in self.uri_fields:
            field.set_credentials(username, password)

    def set_device(
        self,
        key: str,
        device: DiscoveredDevice,
        details: DeviceDetails | None,
    ) -> None:
        self.device_key = key
        self.details = details
        info = details.information if details else None
        self.title_label.setText(device.display_name)
        self.subtitle_label.setText(
            f"{device.host}  ·  {info.title if info else '设备信息待读取'}"
        )
        if details:
            channels = len(
                {
                    s.source_token or s.source_config_name or "__unknown__"
                    for s in details.streams
                }
            )
            self.protocol_badge.setText(details.media_protocol)
            self.protocol_badge.show()
            self.channel_badge.setText(f"{channels} 通道 · {len(details.streams)} 码流")
            self.channel_badge.show()
            self.ptz_badge.setVisible(details.supports_ptz)
        else:
            self.protocol_badge.hide()
            self.channel_badge.hide()
            self.ptz_badge.hide()

        self.fields["name"].set_value(device.display_name)
        self.fields["ip"].set_value(device.host)
        self.fields["model"].set_value(info.title if info else "待读取")
        self.fields["firmware"].set_value(info.firmware_version if info else "-")
        self.fields["serial"].set_value(info.serial_number if info else "-")
        self.fields["service"].set_value(device.device_service_url)
        self._populate_streams(details.streams if details else [])
        self.empty_state.setVisible(False)
        self.scroll.setVisible(True)
        self._set_actions_enabled(True)

    def clear_device(self) -> None:
        """Return to the empty state (e.g. after the shown device is removed)."""
        self.device_key = ""
        self.details = None
        self.title_label.setText("选择一台设备")
        self.subtitle_label.setText("从左侧设备列表查看完整 ONVIF 与码流信息")
        self.protocol_badge.hide()
        self.channel_badge.hide()
        self.ptz_badge.hide()
        self._populate_streams([])
        self.scroll.setVisible(False)
        self.empty_state.setVisible(True)
        self._set_actions_enabled(False)

    def _populate_streams(self, streams: list[StreamProfile]) -> None:
        self.uri_fields.clear()
        while self.stream_layout.count() > 1:
            item = self.stream_layout.takeAt(1)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        if not streams:
            empty = QLabel("正在等待设备返回 Profile 与 RTSP 信息…")
            empty.setObjectName("hint")
            empty.setWordWrap(True)
            self.stream_layout.addWidget(empty)
            return
        for stream in streams:
            row = QFrame()
            row.setObjectName("wideStreamRow")
            row_layout = QVBoxLayout(row)
            row_layout.setContentsMargins(13, 10, 12, 10)
            row_layout.setSpacing(8)
            top = QHBoxLayout()
            top.setSpacing(8)
            role_text = stream.stream_role or "码流"
            role = QLabel(role_text)
            if role_text == "主码流":
                role.setObjectName("roleBadgeMain")
            elif role_text == "子码流":
                role.setObjectName("roleBadgeSub")
            else:
                role.setObjectName("roleBadgeAux")
            channel = QLabel(stream.channel_label or stream.profile_name)
            channel.setObjectName("streamName")
            top.addWidget(role)
            top.addWidget(channel)

            for chip_text in (
                stream.encoding or "",
                stream.resolution if stream.width and stream.height else "",
                f"{stream.frame_rate:g} FPS" if stream.frame_rate else "",
                f"{stream.bitrate_kbps} kbps" if stream.bitrate_kbps else "",
            ):
                if chip_text:
                    chip = QLabel(chip_text)
                    chip.setObjectName("metricChip")
                    top.addWidget(chip)

            top.addStretch(1)
            copy_rtsp_btn = QPushButton("复制 RTSP")
            copy_rtsp_btn.setObjectName("compactBtn")
            copy_rtsp_btn.setEnabled(bool(stream.rtsp_uri))
            copy_rtsp_btn.setToolTip("复制包含 URL 编码凭据的 RTSP 地址")
            copy_detail_btn = QPushButton("复制详情")
            copy_detail_btn.setObjectName("compactBtn")
            copy_detail_btn.setToolTip("复制完整码流参数与 RTSP 地址")
            preview_button = QPushButton("预览此码流")
            preview_button.setObjectName("miniPrimary")
            preview_button.setEnabled(bool(stream.rtsp_uri))

            def _copy_rtsp(
                _checked: bool = False,
                s: StreamProfile = stream,
                btn: QPushButton = copy_rtsp_btn,
            ) -> None:
                if not s.rtsp_uri:
                    return
                copy_text(uri_with_credentials(s.rtsp_uri, self.username, self.password))
                _flash_button_copied(btn, "复制 RTSP")
                self.feedback.emit("RTSP 地址已复制（含凭据）", "success")

            def _copy_detail(
                _checked: bool = False,
                s: StreamProfile = stream,
                btn: QPushButton = copy_detail_btn,
            ) -> None:
                copy_text(stream_text(s, self.username, self.password))
                _flash_button_copied(btn, "复制详情")
                self.feedback.emit("码流详情已复制（RTSP 含凭据）", "success")

            copy_rtsp_btn.clicked.connect(_copy_rtsp)
            copy_detail_btn.clicked.connect(_copy_detail)
            preview_button.clicked.connect(
                lambda _checked=False, s=stream: self.add_stream_requested.emit(s)
            )
            top.addWidget(copy_rtsp_btn)
            top.addWidget(copy_detail_btn)
            top.addWidget(preview_button)
            row_layout.addLayout(top)

            uri = SecureUriField(
                stream.rtsp_uri,
                self.username,
                self.password,
                stream.error or "未获取 RTSP URI",
            )
            uri.copied.connect(
                lambda: self.feedback.emit("RTSP 地址已复制（含凭据）", "success")
            )
            self.uri_fields.append(uri)
            row_layout.addWidget(uri)
            self.stream_layout.addWidget(row)


class ManualDeviceDialog(QDialog):
    """Styled modal dialog for manual camera onboarding with optional credentials."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("手动添加 ONVIF 摄像头")
        self.setModal(True)
        self.setMinimumWidth(470)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)

        title = QLabel("手动添加摄像头")
        title.setObjectName("formTitle")
        desc = QLabel("输入局域网 IP、IP:端口，或完整的 ONVIF Device Service URL。")
        desc.setObjectName("muted")
        desc.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(desc)

        addr_label = QLabel("设备地址")
        addr_label.setObjectName("fieldLabelStrong")
        self.address_edit = QLineEdit("192.168.1.100")
        self.address_edit.setPlaceholderText("例如：192.168.1.100 或 192.168.1.100:8080")
        self.address_edit.setClearButtonEnabled(True)
        self.preview_label = QLabel("")
        self.preview_label.setObjectName("urlPreviewHint")
        self.preview_label.setWordWrap(True)
        layout.addWidget(addr_label)
        layout.addWidget(self.address_edit)
        layout.addWidget(self.preview_label)

        alias_label = QLabel("备注名称（可选）")
        alias_label.setObjectName("fieldLabelStrong")
        self.alias_edit = QLineEdit()
        self.alias_edit.setPlaceholderText("例如：大门口广角")
        layout.addWidget(alias_label)
        layout.addWidget(self.alias_edit)

        auth_card = QFrame()
        auth_card.setObjectName("tipCard")
        auth_layout = QVBoxLayout(auth_card)
        auth_layout.setContentsMargins(12, 10, 12, 10)
        auth_layout.setSpacing(7)
        auth_title = QLabel("专用 ONVIF 凭据（可选，留空则使用全局默认账号）")
        auth_title.setObjectName("hint")
        auth_row = QHBoxLayout()
        auth_row.setSpacing(8)
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("用户名")
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("密码")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        auth_row.addWidget(self.username_edit, 1)
        auth_row.addWidget(self.password_edit, 1)
        auth_layout.addWidget(auth_title)
        auth_layout.addLayout(auth_row)
        layout.addWidget(auth_card)

        self.error_label = QLabel("")
        self.error_label.setObjectName("dialogError")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("取消")
        self.submit_btn = QPushButton("添加并读取")
        self.submit_btn.setObjectName("primary")
        self.submit_btn.setDefault(True)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(self.submit_btn)
        layout.addLayout(buttons)

        cancel_btn.clicked.connect(self.reject)
        self.submit_btn.clicked.connect(self._validate_and_accept)
        self.address_edit.textChanged.connect(self._update_preview)
        self._update_preview(self.address_edit.text())

    def normalized_url(self) -> tuple[str, str]:
        raw = self.address_edit.text().strip()
        if not raw:
            return "", ""
        url = raw if "://" in raw else f"http://{raw}"
        try:
            parsed = urlsplit(url)
        except ValueError:
            return "", ""
        if not parsed.hostname:
            return "", ""
        if parsed.path in ("", "/"):
            url = url.rstrip("/") + "/onvif/device_service"
        return url, parsed.hostname

    def _update_preview(self, _text: str) -> None:
        url, _host = self.normalized_url()
        self.error_label.hide()
        if url:
            self.preview_label.setText(f"将连接：{url}")
            self.submit_btn.setEnabled(True)
        else:
            self.preview_label.setText("请输入有效的 IP 地址或完整 URL")
            self.submit_btn.setEnabled(False)

    def _validate_and_accept(self) -> None:
        url, _host = self.normalized_url()
        if not url:
            self.error_label.setText("无法识别该 IP 或 URL，请检查输入格式。")
            self.error_label.show()
            return
        self.accept()

    def values(self) -> tuple[str, str, str, str, str]:
        url, host = self.normalized_url()
        return (
            url,
            host,
            self.alias_edit.text().strip(),
            self.username_edit.text().strip(),
            self.password_edit.text(),
        )


class _CredentialTargetRow(QFrame):
    def __init__(
        self, title: str, subtitle: str, badge: str, *, custom: bool = False
    ) -> None:
        super().__init__()
        self.setObjectName("credTargetRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(8)
        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("deviceName")
        self.sub_label = QLabel(subtitle)
        self.sub_label.setObjectName("monoMuted")
        text_box.addWidget(self.title_label)
        text_box.addWidget(self.sub_label)
        layout.addLayout(text_box, 1)
        self.badge_label = QLabel(badge)
        self.badge_label.setObjectName("credBadgeCustom" if custom else "badge")
        layout.addWidget(self.badge_label)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", selected)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_badge(self, text: str, custom: bool) -> None:
        self.badge_label.setText(text)
        self.badge_label.setObjectName("credBadgeCustom" if custom else "badge")
        self.badge_label.style().unpolish(self.badge_label)
        self.badge_label.style().polish(self.badge_label)


class CredentialTargetList(QListWidget):
    """Left-column target selector for the unified two-column credentials workspace."""

    target_selected = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("deviceList")
        self.setSpacing(5)
        self.rows: dict[str, _CredentialTargetRow] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self.itemSelectionChanged.connect(self._on_selection_changed)
        self._add_row(DEFAULT_PROFILE, "全局默认账号", "应用于未单独配置的摄像头", "默认", custom=False)
        self.select_target(DEFAULT_PROFILE)

    def _add_row(
        self, key: str, title: str, subtitle: str, badge: str, *, custom: bool
    ) -> None:
        if key in self.items:
            row = self.rows[key]
            row.title_label.setText(title)
            row.sub_label.setText(subtitle)
            row.set_badge(badge, custom)
            return
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setSizeHint(QSize(260, 58))
        row = _CredentialTargetRow(title, subtitle, badge, custom=custom)
        self.addItem(item)
        self.setItemWidget(item, row)
        self.rows[key] = row
        self.items[key] = item

    def upsert_device(
        self, key: str, device: DiscoveredDevice, *, has_custom: bool
    ) -> None:
        self._add_row(
            key,
            device.display_name,
            device.host,
            "专用凭据" if has_custom else "继承默认",
            custom=has_custom,
        )

    def remove_device(self, key: str) -> None:
        if key == DEFAULT_PROFILE:
            return
        item = self.items.pop(key, None)
        row = self.rows.pop(key, None)
        if item is None:
            return
        was_selected = self.currentItem() is item
        self.blockSignals(True)
        self.takeItem(self.row(item))
        self.blockSignals(False)
        if row is not None:
            row.deleteLater()
        if was_selected:
            self.select_target(DEFAULT_PROFILE)
            self._on_selection_changed()

    def set_device_custom(self, key: str, has_custom: bool) -> None:
        row = self.rows.get(key)
        if row:
            row.set_badge("专用凭据" if has_custom else "继承默认", has_custom)

    def selected_target(self) -> str:
        item = self.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or DEFAULT_PROFILE) if item else DEFAULT_PROFILE

    def select_target(self, key: str) -> None:
        item = self.items.get(key) or self.items.get(DEFAULT_PROFILE)
        if item:
            self.setCurrentItem(item)

    def _on_selection_changed(self) -> None:
        selected = self.selected_target()
        for key, row in self.rows.items():
            row.set_selected(key == selected)
        self.target_selected.emit(selected)


class CredentialsPanel(QFrame):
    """Unified right-column credential editor without conflicting duplicate dropdowns."""

    save_credentials_requested = Signal()
    test_connection_requested = Signal()
    reset_credentials_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("credentialsPanel")
        self.device_key = ""
        self._profile_id = DEFAULT_PROFILE

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 22)
        outer.setSpacing(14)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        self.title_label = QLabel("全局默认账号")
        self.title_label.setObjectName("formTitle")
        self.context_label = QLabel("用于首次扫描及所有未配置专用凭据的摄像头")
        self.context_label.setObjectName("muted")
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.context_label)
        self.policy_badge = QLabel("全局默认")
        self.policy_badge.setObjectName("roleBadgeMain")
        header.addLayout(title_box, 1)
        header.addWidget(self.policy_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header)

        card = QFrame()
        card.setObjectName("contentCard")
        form = QVBoxLayout(card)
        form.setContentsMargins(20, 18, 20, 20)
        form.setSpacing(10)

        form.addWidget(QLabel("ONVIF 用户名"))
        self.username_edit = QLineEdit()
        self.username_edit.setPlaceholderText("例如：admin 或专用 onvif 用户")
        self.username_edit.setClearButtonEnabled(True)
        form.addWidget(self.username_edit)

        form.addWidget(QLabel("ONVIF 密码"))
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("ONVIF 密码")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form.addWidget(self.password_edit)

        options = QHBoxLayout()
        self.remember_check = QCheckBox("记住密码（写入系统钥匙串）")
        self.remember_check.setChecked(True)
        self.show_password_button = QCheckBox("显示密码")
        options.addWidget(self.remember_check)
        options.addWidget(self.show_password_button)
        options.addStretch(1)
        form.addLayout(options)

        security = QLabel(
            "密码仅写入操作系统凭据库（Keychain / 凭据管理器 / Secret Service），普通配置文件只保存用户名和设备绑定关系。"
        )
        security.setObjectName("securityHint")
        security.setWordWrap(True)
        form.addWidget(security)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.save_credentials_button = QPushButton("保存凭据")
        self.save_credentials_button.setObjectName("primary")
        self.test_connection_button = QPushButton("测试设备连接")
        self.test_connection_button.setEnabled(False)
        self.reset_default_button = QPushButton("恢复使用默认账号")
        self.reset_default_button.setObjectName("danger")
        self.reset_default_button.setEnabled(False)
        actions.addWidget(self.save_credentials_button)
        actions.addWidget(self.test_connection_button)
        actions.addWidget(self.reset_default_button)
        actions.addStretch(1)
        form.addLayout(actions)
        outer.addWidget(card)

        help_card = QFrame()
        help_card.setObjectName("tipCard")
        help_layout = QVBoxLayout(help_card)
        help_layout.setContentsMargins(16, 12, 16, 12)
        help_layout.setSpacing(4)
        help_title = QLabel("使用说明")
        help_title.setObjectName("cardHeading")
        help_text = QLabel(
            "• 左侧选择任意摄像头即可为其配置专用账号，覆盖全局默认账号\n"
            "• 保存设备专用凭据后，若该设备在预览墙中处于失败/超时状态，将自动使用新凭据重连\n"
            "• 部分厂商的网页登录账号与 ONVIF 账号独立，若认证失败请在摄像头后台启用 ONVIF 用户"
        )
        help_text.setObjectName("hint")
        help_text.setWordWrap(True)
        help_layout.addWidget(help_title)
        help_layout.addWidget(help_text)
        outer.addWidget(help_card)
        outer.addStretch(1)

        self.show_password_button.toggled.connect(self._toggle_password)
        self.save_credentials_button.clicked.connect(self.save_credentials_requested)
        self.test_connection_button.clicked.connect(self.test_connection_requested)
        self.reset_default_button.clicked.connect(self.reset_credentials_requested)

    def set_context(
        self,
        key: str,
        device: DiscoveredDevice | None,
        has_custom_override: bool,
    ) -> None:
        self.device_key = key if key and key != DEFAULT_PROFILE else ""
        if self.device_key and device is not None:
            self._profile_id = f"device:{self.device_key}"
            self.title_label.setText(device.display_name)
            self.context_label.setText(
                f"{device.host}  ·  {device.device_service_url}"
            )
            if has_custom_override:
                self.policy_badge.setText("专用覆盖")
                self.policy_badge.setObjectName("credBadgeCustom")
            else:
                self.policy_badge.setText("继承默认")
                self.policy_badge.setObjectName("badge")
            self.test_connection_button.setEnabled(True)
            self.reset_default_button.setEnabled(has_custom_override)
            self.save_credentials_button.setText("保存为专用凭据")
        else:
            self._profile_id = DEFAULT_PROFILE
            self.title_label.setText("全局默认账号")
            self.context_label.setText("用于首次扫描及所有未配置专用凭据的摄像头")
            self.policy_badge.setText("全局默认")
            self.policy_badge.setObjectName("roleBadgeMain")
            self.test_connection_button.setEnabled(False)
            self.reset_default_button.setEnabled(False)
            self.save_credentials_button.setText("保存默认凭据")
        self.policy_badge.style().unpolish(self.policy_badge)
        self.policy_badge.style().polish(self.policy_badge)

    def set_credential(self, credential: Credential) -> None:
        for widget in (self.username_edit, self.password_edit, self.remember_check):
            widget.blockSignals(True)
        self.username_edit.setText(credential.username)
        self.password_edit.setText(credential.password)
        self.remember_check.setChecked(credential.remember)
        for widget in (self.username_edit, self.password_edit, self.remember_check):
            widget.blockSignals(False)

    def current_profile_id(self) -> str:
        return self._profile_id

    def current_credential(self, profile_id: str) -> Credential:
        label = (
            "默认摄像头账号"
            if profile_id == DEFAULT_PROFILE
            else "当前设备专用账号"
        )
        return Credential(
            profile_id=profile_id,
            label=label,
            username=self.username_edit.text().strip(),
            password=self.password_edit.text(),
            remember=self.remember_check.isChecked(),
        )

    def _toggle_password(self, visible: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(mode)


class _DraggableTileHeader(QFrame):
    """Header strip enabling drag-to-swap between VideoTiles."""

    def __init__(self, tile: VideoTile) -> None:
        super().__init__(tile)
        self._tile = tile
        self._drag_start = None
        self.setObjectName("videoHeader")

    def mousePressEvent(self, event: object) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._tile.details is not None
        ):
            self._drag_start = event.position().toPoint()
        else:
            self._drag_start = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: object) -> None:
        if (
            self._drag_start is None
            or not (event.buttons() & Qt.MouseButton.LeftButton)
            or self._tile.details is None
        ):
            return
        distance = (event.position().toPoint() - self._drag_start).manhattanLength()
        if distance < QApplication.startDragDistance():
            return
        self._drag_start = None
        mime = QMimeData()
        mime.setData(TILE_MIME, str(self._tile.index).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, event: object) -> None:
        self._drag_start = None
        super().mouseReleaseEvent(event)


class VideoTile(QFrame):
    log_message = Signal(str, str)  # message, level
    remove_requested = Signal(object)
    maximize_requested = Signal(object)
    device_dropped = Signal(str, object)
    tile_swap_requested = Signal(int, int)
    state_changed = Signal()
    feedback = Signal(str, str)
    activated = Signal(object)  # user clicked/pressed inside the tile
    ptz_requested = Signal(object)

    def __init__(self, index: int) -> None:
        super().__init__()
        self.index = index
        self.setObjectName("videoTile")
        self.setAcceptDrops(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.details: DeviceDetails | None = None
        self.device_key = ""
        self.username = ""
        self.password = ""
        self._worker: PreviewThread | None = None
        self._workers: set[PreviewThread] = set()
        self._latest_image: QImage | None = None
        self._demo_mode = False
        self._paused = False
        self._user_paused = False
        self._failed = False
        self._compact = False
        self._max_width = 768
        self._max_fps = 15.0
        self._reconnect_attempts = 0
        self._live_width = 0
        self._live_height = 0
        self._live_fps = 0.0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.header = _DraggableTileHeader(self)
        self.header.setFixedHeight(40)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(9, 5, 6, 5)
        header_layout.setSpacing(5)

        self.status_dot = StatusDot("idle")
        self.title_label = QLabel(f"预览位 {index + 1}")
        self.title_label.setObjectName("videoTitle")
        self.title_label.setMinimumWidth(48)

        self.stream_combo = StyledComboBox(dark=True)
        self.stream_combo.setObjectName("streamCombo")
        self.stream_combo.setMinimumWidth(156)
        self.stream_combo.setMaximumWidth(214)
        self.stream_combo.set_popup_min_width(300)
        self.stream_combo.setItemDelegate(_FullTextPopupDelegate(self.stream_combo))

        self.pause_button = self._tile_tool_btn("pause", "暂停 / 继续预览")
        self.reconnect_button = self._tile_tool_btn("refresh", "重新连接")
        self.copy_button = self._tile_tool_btn("copy", "复制 RTSP 地址（含凭据）")
        self.snapshot_button = self._tile_tool_btn("camera", "保存当前画面")
        self.ptz_button = self._tile_tool_btn("joystick", "云台控制 (PTZ)")
        self.ptz_button.hide()
        self.maximize_button = self._tile_tool_btn("maximize", "聚焦 / 恢复分屏")
        self.close_button = self._tile_tool_btn("close", "关闭此预览")

        header_layout.addWidget(self.status_dot)
        header_layout.addWidget(self.title_label, 1)
        header_layout.addWidget(self.stream_combo)
        header_layout.addWidget(self.pause_button)
        header_layout.addWidget(self.reconnect_button)
        header_layout.addWidget(self.copy_button)
        header_layout.addWidget(self.snapshot_button)
        header_layout.addWidget(self.ptz_button)
        header_layout.addWidget(self.maximize_button)
        header_layout.addWidget(self.close_button)
        outer.addWidget(self.header)

        self.surface = PreviewSurface()
        outer.addWidget(self.surface, 1)

        footer = QFrame()
        footer.setObjectName("videoFooter")
        footer.setFixedHeight(26)
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(10, 3, 10, 3)
        footer_layout.setSpacing(6)
        self.meta_label = QLabel("空闲")
        self.meta_label.setObjectName("videoMeta")
        self.meta_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.codec_chip = QLabel("")
        self.codec_chip.setObjectName("tileCodecChip")
        self.codec_chip.hide()
        self.state_label = QLabel("未连接")
        self.state_label.setObjectName("videoState")
        footer_layout.addWidget(self.meta_label)
        footer_layout.addWidget(self.codec_chip)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.state_label)
        outer.addWidget(footer)

        self.timeout_timer = QTimer(self)
        self.timeout_timer.setSingleShot(True)
        self.timeout_timer.setInterval(10000)
        self.timeout_timer.timeout.connect(self._on_connect_timeout)

        self.stall_timer = QTimer(self)
        self.stall_timer.setSingleShot(True)
        self.stall_timer.setInterval(8000)
        self.stall_timer.timeout.connect(self._on_stall_timeout)

        self.reconnect_timer = QTimer(self)
        self.reconnect_timer.setSingleShot(True)
        self.reconnect_timer.timeout.connect(self._perform_reconnect)

        self.stream_combo.currentIndexChanged.connect(self._stream_changed)
        self.pause_button.clicked.connect(self.toggle_pause)
        self.reconnect_button.clicked.connect(self.retry_now)
        self.copy_button.clicked.connect(self.copy_uri)
        self.snapshot_button.clicked.connect(self.save_snapshot)
        self.maximize_button.clicked.connect(lambda: self.maximize_requested.emit(self))
        self.close_button.clicked.connect(lambda: self.remove_requested.emit(self))
        self.ptz_button.clicked.connect(lambda: self.ptz_requested.emit(self))
        self.surface.retry_requested.connect(self.retry_now)
        self.surface.installEventFilter(self)
        self.header.installEventFilter(self)
        self.customContextMenuRequested.connect(self._context_menu)
        self._set_controls_enabled(False)

    @staticmethod
    def _tile_tool_btn(icon_name: str, tooltip: str) -> QToolButton:
        btn = QToolButton()
        btn.setObjectName("tileToolBtn")
        btn.setIcon(make_vector_icon(icon_name, "#e2e8f0", 14))
        btn.setIconSize(QSize(13, 13))
        btn.setToolTip(tooltip)
        btn.setFixedSize(26, 26)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self.header.setFixedHeight(34 if compact else 40)
        self.stream_combo.setMinimumWidth(96 if compact else 156)
        self.stream_combo.setMaximumWidth(152 if compact else 214)
        btn_size = 22 if compact else 26
        for btn in (
            self.pause_button,
            self.reconnect_button,
            self.ptz_button,
            self.maximize_button,
            self.close_button,
        ):
            btn.setFixedSize(btn_size, btn_size)
        self._apply_header_density()

    def _apply_header_density(self) -> None:
        """Drop low-priority header controls when the tile gets narrow, so the
        remaining ones never overlap (e.g. nine-way wall beside the PTZ dock)."""
        width = self.width()
        roomy = not self._compact and width >= 520
        self.copy_button.setVisible(roomy)
        self.snapshot_button.setVisible(roomy)
        self.reconnect_button.setVisible(width >= 340)
        self.stream_combo.setVisible(width >= 270)

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        self._apply_header_density()

    def eventFilter(self, watched: object, event: object) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress:
            self.activated.emit(self)
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event: object) -> None:
        self.activated.emit(self)
        super().mousePressEvent(event)

    def set_active(self, active: bool) -> None:
        if bool(self.property("active")) == active:
            return
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def supports_ptz(self) -> bool:
        return bool(self.details and self.details.supports_ptz)

    def set_decode_budget(self, max_width: int, max_fps: float) -> None:
        self._max_width = max_width
        self._max_fps = max_fps

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.stream_combo.setEnabled(enabled)
        self.pause_button.setEnabled(enabled)
        self.reconnect_button.setEnabled(enabled)
        self.copy_button.setEnabled(enabled)
        self.snapshot_button.setEnabled(enabled)
        self.maximize_button.setEnabled(enabled)
        self.close_button.setEnabled(enabled)
        self.ptz_button.setVisible(enabled and self.supports_ptz())

    def _populate_combo(
        self, details: DeviceDetails, prefer_substream: bool, preferred_token: str
    ) -> None:
        self.stream_combo.blockSignals(True)
        self.stream_combo.clear()
        for idx, stream in enumerate(details.streams):
            short_label = _short_stream_label(stream)
            full_label = _full_stream_label(stream)
            self.stream_combo.addItem(short_label, stream.token)
            self.stream_combo.setItemData(
                idx, full_label, Qt.ItemDataRole.UserRole + 1
            )
            self.stream_combo.setItemData(idx, full_label, Qt.ItemDataRole.ToolTipRole)
        chosen = 0
        if preferred_token:
            found = self.stream_combo.findData(preferred_token)
            chosen = max(found, 0)
        elif prefer_substream:
            for idx, stream in enumerate(details.streams):
                if stream.stream_role == "子码流":
                    chosen = idx
                    break
        self.stream_combo.setCurrentIndex(chosen)
        self.stream_combo.blockSignals(False)

    def assign(
        self,
        device_key: str,
        details: DeviceDetails,
        username: str,
        password: str,
        *,
        prefer_substream: bool,
        preferred_token: str = "",
    ) -> None:
        self.stop()
        self.device_key = device_key
        self.details = details
        self.username = username
        self.password = password
        self._demo_mode = False
        self._paused = False
        self._user_paused = False
        self._failed = False
        self._reconnect_attempts = 0
        self.pause_button.setIcon(make_vector_icon("pause", "#e2e8f0", 14))
        self.title_label.setText(
            details.discovery.display_name
            or details.information.title
            or details.discovery.host
        )
        self.title_label.setToolTip(self.title_label.text())
        self._populate_combo(details, prefer_substream, preferred_token)
        self._set_controls_enabled(True)
        self.start()
        self.state_changed.emit()

    def set_demo_frame(
        self,
        key: str,
        details: DeviceDetails,
        image: QImage,
        *,
        preferred_token: str = "",
        state_text: str = "演示画面",
    ) -> None:
        """Populate a tile with a privacy-safe synthetic image for demos and screenshots."""
        self.stop()
        self.device_key = key
        self.details = details
        self.username = "demo-operator"
        self.password = "demo-password"
        self._demo_mode = True
        self._paused = False
        self._user_paused = False
        self._failed = False
        self._latest_image = image
        self.title_label.setText(details.discovery.display_name)
        self.title_label.setToolTip(details.discovery.display_name)
        self._populate_combo(details, prefer_substream=True, preferred_token=preferred_token)
        self._set_controls_enabled(True)
        self.surface.show_image(image)
        self.status_dot.set_state("online")
        stream = self.current_stream()
        if stream:
            self._update_meta(stream, live_fps=stream.frame_rate)
        self.state_label.setText(state_text)
        self.state_changed.emit()

    def current_stream(self) -> StreamProfile | None:
        if not self.details:
            return None
        token = str(self.stream_combo.currentData() or "")
        return next(
            (stream for stream in self.details.streams if stream.token == token), None
        )

    def select_role(self, role: str) -> bool:
        """Select a stream matching role, preserving the active sensor/channel first."""
        if not self.details:
            return False
        current = self.current_stream()
        stream: StreamProfile | None = None
        if current is not None:
            if current.source_token:
                stream = next(
                    (
                        candidate
                        for candidate in self.details.streams
                        if candidate.source_token == current.source_token
                        and candidate.stream_role == role
                    ),
                    None,
                )
            elif current.channel_label:
                stream = next(
                    (
                        candidate
                        for candidate in self.details.streams
                        if candidate.channel_label == current.channel_label
                        and candidate.stream_role == role
                    ),
                    None,
                )
            if stream is None and len(
                {
                    s.source_token or s.channel_label
                    for s in self.details.streams
                }
            ) > 1:
                # Never jump across lenses/sensors on a multi-channel camera.
                return False
        if stream is None:
            stream = next(
                (
                    candidate
                    for candidate in self.details.streams
                    if candidate.stream_role == role
                ),
                None,
            )
        if stream is None:
            return False
        index = self.stream_combo.findData(stream.token)
        if index < 0 or index == self.stream_combo.currentIndex():
            return False
        if self._demo_mode:
            self.stream_combo.blockSignals(True)
            self.stream_combo.setCurrentIndex(index)
            self.stream_combo.blockSignals(False)
            self._update_meta(stream, live_fps=stream.frame_rate)
            return True
        self.stream_combo.setCurrentIndex(index)
        return True

    def _update_meta(
        self,
        stream: StreamProfile,
        *,
        live_w: int = 0,
        live_h: int = 0,
        live_fps: float = 0.0,
    ) -> None:
        res_text = f"{live_w}×{live_h}" if live_w and live_h else stream.resolution
        fps_val = live_fps if live_fps > 0.1 else stream.frame_rate
        if fps_val:
            self.meta_label.setText(f"{res_text} · {fps_val:.1f} FPS" if live_fps > 0.1 else f"{res_text} · {fps_val:g} FPS")
        else:
            self.meta_label.setText(res_text)
        if stream.encoding:
            self.codec_chip.setText(stream.encoding)
            self.codec_chip.show()
        else:
            self.codec_chip.hide()

    def start(self) -> None:
        if self._demo_mode:
            return
        stream = self.current_stream()
        if not stream or not stream.rtsp_uri or self._paused:
            return
        self.stop()
        self._failed = False
        self._live_width = 0
        self._live_height = 0
        self._live_fps = 0.0
        self.status_dot.set_state("working")
        self.surface.set_connecting("正在连接视频流…")
        self.state_label.setText("连接中")
        self._update_meta(stream)
        worker = PreviewThread(
            stream.rtsp_uri,
            self.username,
            self.password,
            self,
            max_width=self._max_width,
            max_fps=self._max_fps,
        )
        self._worker = worker
        self._workers.add(worker)
        worker.frame_ready.connect(lambda image, w=worker: self._on_frame(w, image))
        worker.stats_ready.connect(
            lambda width, height, fps, w=worker: self._on_stats(w, width, height, fps)
        )
        worker.preview_state.connect(lambda state, w=worker: self._on_state(w, state))
        worker.preview_error.connect(
            lambda message, w=worker: self._on_error(w, message)
        )
        worker.finished.connect(lambda w=worker: self._on_finished(w))
        worker.start()
        self.timeout_timer.start()
        if self.details:
            self.log_message.emit(
                f"预览连接：{self.details.discovery.host} / {stream.stream_role}",
                "INFO",
            )
        self.state_changed.emit()

    def stop(self) -> None:
        self.timeout_timer.stop()
        self.stall_timer.stop()
        self.reconnect_timer.stop()
        worker = self._worker
        self._worker = None
        if worker:
            worker.stop()

    def toggle_pause(self) -> None:
        if not self.details:
            return
        if self._paused:
            self.resume()
        else:
            self.pause(user=True)

    def pause(self, *, user: bool = True) -> None:
        """Pause decoding. ``user=False`` marks an automatic pause (hidden tile)
        that layout changes may undo; a user pause is always preserved."""
        if user:
            self._user_paused = True
        self._paused = True
        self.stop()
        self.pause_button.setIcon(make_vector_icon("play", "#e2e8f0", 14))
        if self.details:
            self.status_dot.set_state("paused")
            self.state_label.setText("已暂停")
        self.state_changed.emit()

    def resume(self) -> None:
        self._paused = False
        self._user_paused = False
        self.pause_button.setIcon(make_vector_icon("pause", "#e2e8f0", 14))
        if self.details:
            if self._demo_mode:
                self.status_dot.set_state("online")
                self.state_label.setText("演示画面")
            else:
                self.start()
        self.state_changed.emit()

    def retry_now(self) -> None:
        if not self.details or self._demo_mode:
            return
        self._paused = False
        self._user_paused = False
        self.pause_button.setIcon(make_vector_icon("pause", "#e2e8f0", 14))
        self._reconnect_attempts = 0
        self.start()

    def is_active(self) -> bool:
        return self.details is not None and not self._paused and not self._failed

    def is_failed(self) -> bool:
        return self.details is not None and self._failed

    def clear(self) -> None:
        self.stop()
        self.details = None
        self.device_key = ""
        self.username = ""
        self.password = ""
        self._latest_image = None
        self._demo_mode = False
        self._paused = False
        self._user_paused = False
        self._failed = False
        self._reconnect_attempts = 0
        self.pause_button.setIcon(make_vector_icon("pause", "#e2e8f0", 14))
        self.title_label.setText(f"预览位 {self.index + 1}")
        self.title_label.setToolTip("")
        self.stream_combo.blockSignals(True)
        self.stream_combo.clear()
        self.stream_combo.blockSignals(False)
        self.surface.set_placeholder("拖入摄像头或点击右上角加入")
        self.meta_label.setText("空闲")
        self.codec_chip.hide()
        self.state_label.setText("未连接")
        self.status_dot.set_state("idle")
        self._set_controls_enabled(False)
        self.state_changed.emit()

    def update_credentials(
        self, username: str, password: str, *, restart_if_failed: bool = False
    ) -> None:
        self.username = username
        self.password = password
        if restart_if_failed and self._failed and not self._paused and not self._demo_mode:
            self._reconnect_attempts = 0
            self.start()

    def copy_uri(self) -> None:
        stream = self.current_stream()
        if stream and stream.rtsp_uri:
            copy_text(
                uri_with_credentials(stream.rtsp_uri, self.username, self.password)
            )
            self.state_label.setText("已复制（含凭据）")
            self.feedback.emit("RTSP 地址已复制（含凭据）", "success")

    def save_snapshot(self) -> None:
        if self._latest_image is None:
            return
        image = self._latest_image.copy()  # freeze the frame at click time
        host = self.details.discovery.host if self.details else "camera"
        safe_host = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in host)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        settings = QSettings()
        last_dir = str(settings.value("preview/snapshot_dir", "") or "")
        if not last_dir or not Path(last_dir).is_dir():
            last_dir = str(Path.home())
        default_path = str(Path(last_dir) / f"snapshot-{safe_host}-{stamp}.jpg")
        path, _ = QFileDialog.getSaveFileName(
            self, "保存当前画面", default_path, "JPEG 图片 (*.jpg);;PNG 图片 (*.png)"
        )
        if path:
            settings.setValue("preview/snapshot_dir", str(Path(path).parent))
            if image.save(path):
                self.state_label.setText("截图已保存")
                self.feedback.emit(f"截图已保存：{path}", "success")
            else:
                self.feedback.emit("截图保存失败，请检查目标目录权限", "error")

    def _schedule_reconnect(self, reason: str) -> None:
        if (
            self._paused
            or self._demo_mode
            or not self.details
            or self._reconnect_attempts >= len(_RECONNECT_BACKOFF_SECONDS)
        ):
            self._failed = True
            self.status_dot.set_state("error")
            self.surface.set_error(reason, allow_retry=True)
            self.state_label.setText("连接失败")
            self.state_changed.emit()
            return
        delay_sec = _RECONNECT_BACKOFF_SECONDS[self._reconnect_attempts]
        self._reconnect_attempts += 1
        self._failed = True
        self.status_dot.set_state("working")
        self.surface.set_connecting(
            f"{reason}\n{delay_sec} 秒后自动重连（{self._reconnect_attempts}/{len(_RECONNECT_BACKOFF_SECONDS)}）…"
        )
        self.state_label.setText(f"{delay_sec}s 后重连")
        self.reconnect_timer.start(delay_sec * 1000)
        self.state_changed.emit()

    def _perform_reconnect(self) -> None:
        if not self._paused and not self._demo_mode and self.details:
            self.start()

    def _stream_changed(self) -> None:
        if self.details and not self._paused and not self._demo_mode:
            self._reconnect_attempts = 0
            self.start()
        elif self.details and self._demo_mode:
            stream = self.current_stream()
            if stream:
                self._update_meta(stream, live_fps=stream.frame_rate)

    def _on_frame(self, worker: PreviewThread, image: QImage) -> None:
        if self._worker is not worker:
            return
        self.timeout_timer.stop()
        self.stall_timer.start()
        was_failed = self._failed
        self._failed = False
        self._reconnect_attempts = 0
        self._latest_image = image
        self.status_dot.set_state("online")
        self.surface.show_image(image)
        if was_failed:
            self.state_changed.emit()

    def _on_stats(
        self, worker: PreviewThread, width: int, height: int, fps: float
    ) -> None:
        if self._worker is not worker:
            return
        self._live_width = width
        self._live_height = height
        self._live_fps = fps
        stream = self.current_stream()
        if stream:
            self._update_meta(stream, live_w=width, live_h=height, live_fps=fps)

    def _on_state(self, worker: PreviewThread, state: str) -> None:
        if self._worker is worker:
            self.state_label.setText(state.replace("预览中 · ", ""))

    def _on_error(self, worker: PreviewThread, message: str) -> None:
        if self._worker is not worker:
            return
        self.timeout_timer.stop()
        self.stall_timer.stop()
        self._worker = None
        self.log_message.emit(message, "ERR")
        if "认证失败" in message:
            # Retrying a wrong password can trigger the camera's account lockout.
            self._reconnect_attempts = len(_RECONNECT_BACKOFF_SECONDS)
            self._schedule_reconnect(f"{message}\n请在「凭据管理」中更新账号后重试")
            return
        self._schedule_reconnect(message)

    def _on_finished(self, worker: PreviewThread) -> None:
        if self._worker is worker:
            self._worker = None
            self.timeout_timer.stop()
            self.stall_timer.stop()
        self._workers.discard(worker)
        worker.deleteLater()

    def _on_connect_timeout(self) -> None:
        worker = self._worker
        if not worker:
            return
        self._worker = None
        worker.stop()
        self.log_message.emit("RTSP 连接超时（10 秒），已终止解码进程", "WARN")
        self._schedule_reconnect("连接超时（超过 10 秒）")

    def _on_stall_timeout(self) -> None:
        worker = self._worker
        if not worker:
            return
        self._worker = None
        worker.stop()
        self.log_message.emit("RTSP 视频流中断（超过 8 秒无新画面），尝试重连", "WARN")
        self._schedule_reconnect("画面中断（无新帧超过 8 秒）")

    def _context_menu(self, position: object) -> None:
        if not self.details:
            return
        menu = QMenu(self)
        pause_action = QAction("继续预览" if self._paused else "暂停预览", menu)
        retry_action = QAction("重新连接", menu)
        copy_action = QAction("复制 RTSP 地址（含凭据）", menu)
        snap_action = QAction("保存当前画面", menu)
        snap_action.setEnabled(self._latest_image is not None)
        focus_action = QAction("聚焦 / 恢复分屏", menu)
        remove_action = QAction("关闭此预览", menu)
        pause_action.triggered.connect(self.toggle_pause)
        retry_action.triggered.connect(self.retry_now)
        copy_action.triggered.connect(self.copy_uri)
        snap_action.triggered.connect(self.save_snapshot)
        focus_action.triggered.connect(lambda: self.maximize_requested.emit(self))
        remove_action.triggered.connect(lambda: self.remove_requested.emit(self))
        menu.addAction(pause_action)
        menu.addAction(retry_action)
        menu.addSeparator()
        menu.addAction(copy_action)
        menu.addAction(snap_action)
        menu.addAction(focus_action)
        menu.addSeparator()
        menu.addAction(remove_action)
        menu.exec(self.mapToGlobal(position))

    def begin_shutdown(self) -> list[PreviewThread]:
        """Signal every decoder of this tile to stop without blocking."""
        self.timeout_timer.stop()
        self.stall_timer.stop()
        self.reconnect_timer.stop()
        workers = list(self._workers)
        self._worker = None
        for worker in workers:
            worker.stop()
        self._workers.clear()
        return workers

    def shutdown(self) -> None:
        _wait_for_workers(self.begin_shutdown(), 3.5)

    def dragEnterEvent(self, event: object) -> None:
        mime = event.mimeData()
        if mime.hasFormat(DEVICE_MIME) or mime.hasFormat(TILE_MIME):
            self.surface.set_drop_target(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event: object) -> None:
        self.surface.set_drop_target(False)

    def dropEvent(self, event: object) -> None:
        self.surface.set_drop_target(False)
        mime = event.mimeData()
        if mime.hasFormat(TILE_MIME):
            try:
                source_index = int(bytes(mime.data(TILE_MIME)).decode("utf-8"))
            except ValueError:
                return
            if source_index != self.index:
                self.tile_swap_requested.emit(source_index, self.index)
            event.acceptProposedAction()
            return
        if mime.hasFormat(DEVICE_MIME):
            key = bytes(mime.data(DEVICE_MIME)).decode("utf-8")
            self.device_dropped.emit(key, self)
            event.acceptProposedAction()

    def mouseDoubleClickEvent(self, event: object) -> None:
        if self.details:
            self.maximize_requested.emit(self)
        super().mouseDoubleClickEvent(event)

    def snapshot_assignment(self) -> dict[str, object] | None:
        if not self.details:
            return None
        stream = self.current_stream()
        return {
            "device_key": self.device_key,
            "details": self.details,
            "username": self.username,
            "password": self.password,
            "token": stream.token if stream else "",
            "paused": self._user_paused,
            "demo_mode": self._demo_mode,
            "latest_image": self._latest_image,
            "state_text": self.state_label.text(),
        }

    def restore_assignment(
        self, snapshot: dict[str, object] | None, *, prefer_substream: bool
    ) -> None:
        if snapshot is None:
            self.clear()
            return
        details: DeviceDetails = snapshot["details"]  # type: ignore[assignment]
        key = str(snapshot["device_key"])
        token = str(snapshot["token"])
        if snapshot.get("demo_mode") and snapshot.get("latest_image") is not None:
            self.set_demo_frame(
                key,
                details,
                snapshot["latest_image"],  # type: ignore[arg-type]
                preferred_token=token,
                state_text=str(snapshot.get("state_text", "演示画面")),
            )
            return
        self.assign(
            key,
            details,
            str(snapshot["username"]),
            str(snapshot["password"]),
            prefer_substream=prefer_substream,
            preferred_token=token,
        )
        if snapshot.get("paused"):
            self.pause(user=True)


def _wait_for_workers(workers: list[PreviewThread], timeout: float) -> None:
    deadline = time.monotonic() + max(0.0, timeout)
    for worker in workers:
        remaining_ms = int((deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            break
        if worker.isRunning():
            worker.wait(remaining_ms)


class VideoWall(QFrame):
    log_message = Signal(str, str)
    device_dropped = Signal(str, object)
    wall_status_changed = Signal(int, int, int)  # active, failed, visible
    feedback = Signal(str, str)
    tile_activated = Signal(object)  # VideoTile | None; re-emitted when it changes
    ptz_requested = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("videoWall")
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(10, 10, 10, 10)
        self.grid.setSpacing(8)
        self.tiles = [VideoTile(index) for index in range(9)]
        self.mode = 4
        self.focused_tile: VideoTile | None = None
        self.active_tile: VideoTile | None = None
        for tile in self.tiles:
            tile.log_message.connect(self.log_message)
            tile.remove_requested.connect(self._remove_tile)
            tile.maximize_requested.connect(self.toggle_focus)
            tile.device_dropped.connect(self.device_dropped)
            tile.tile_swap_requested.connect(self.swap_tiles)
            tile.state_changed.connect(self._emit_status)
            tile.feedback.connect(self.feedback)
            tile.activated.connect(self.set_active_tile)
            tile.ptz_requested.connect(self._on_tile_ptz_requested)
            tile.state_changed.connect(lambda t=tile: self._tile_changed(t))
            tile.stream_combo.currentIndexChanged.connect(
                lambda _i, t=tile: self._tile_changed(t)
            )
        self.set_mode(4)

    def set_active_tile(self, tile: VideoTile | None) -> None:
        if tile is not None and tile not in self.visible_tiles():
            tile = None
        previous = self.active_tile
        self.active_tile = tile
        for candidate in self.tiles:
            candidate.set_active(candidate is tile and tile.details is not None)
        if previous is not tile:
            self.tile_activated.emit(tile)

    def _tile_changed(self, tile: VideoTile) -> None:
        if self.active_tile is None and tile.details is not None and tile in self.visible_tiles():
            self.set_active_tile(tile)
            return
        if tile is self.active_tile:
            tile.set_active(tile.details is not None)
            self.tile_activated.emit(tile)

    def _on_tile_ptz_requested(self, tile: VideoTile) -> None:
        self.set_active_tile(tile)
        self.ptz_requested.emit(tile)

    def visible_tiles(self) -> list[VideoTile]:
        if self.focused_tile:
            return [self.focused_tile]
        return self.tiles[: self.mode]

    def _emit_status(self) -> None:
        visible = self.visible_tiles()
        active = sum(1 for tile in visible if tile.is_active())
        failed = sum(1 for tile in visible if tile.is_failed())
        self.wall_status_changed.emit(active, failed, len(visible))

    def _clear_grid_stretches(self) -> None:
        while self.grid.count():
            self.grid.takeAt(0)
        for idx in range(3):
            self.grid.setRowStretch(idx, 0)
            self.grid.setColumnStretch(idx, 0)

    def set_mode(self, count: int) -> None:
        if count not in {1, 4, 9}:
            raise ValueError("分屏数量只能是 1、4 或 9")
        self.focused_tile = None
        self.mode = count
        self._clear_grid_stretches()
        columns = 1 if count == 1 else 2 if count == 4 else 3
        rows = (count + columns - 1) // columns
        max_width, max_fps = (1280, 25.0) if count == 1 else (768, 15.0)
        for index, tile in enumerate(self.tiles):
            visible = index < count
            tile.setVisible(visible)
            tile.set_compact(count == 9)
            tile.set_decode_budget(max_width, max_fps)
            if visible:
                self.grid.addWidget(tile, index // columns, index % columns)
                changed = tile.select_role("主码流" if count == 1 else "子码流")
                if tile.details and not tile._demo_mode:
                    if tile._paused:
                        if not tile._user_paused:
                            tile.resume()
                    elif not changed and tile._worker is None and not tile._failed:
                        tile.start()
            else:
                if tile.details and not tile._demo_mode and not tile._paused:
                    tile.pause(user=False)
        for r in range(rows):
            self.grid.setRowStretch(r, 1)
        for c in range(columns):
            self.grid.setColumnStretch(c, 1)
        if self.active_tile is not None and self.active_tile not in self.visible_tiles():
            self.set_active_tile(None)
        self._emit_status()

    def add_device(
        self,
        key: str,
        details: DeviceDetails,
        username: str,
        password: str,
        preferred_token: str = "",
        target: VideoTile | None = None,
    ) -> bool:
        tile = target or next(
            (candidate for candidate in self.visible_tiles() if not candidate.details),
            None,
        )
        if tile is None:
            return False
        tile.assign(
            key,
            details,
            username,
            password,
            prefer_substream=(self.mode > 1 and self.focused_tile is None),
            preferred_token=preferred_token,
        )
        self._emit_status()
        return True

    def fill_available_devices(
        self,
        devices: dict[str, DiscoveredDevice],
        details_map: dict[str, DeviceDetails],
        credential_resolver: object,
    ) -> int:
        active_keys = {t.device_key for t in self.visible_tiles() if t.details}
        added = 0
        for key in devices:
            if key in active_keys:
                continue
            details = details_map.get(key)
            if not details:
                continue
            cred = credential_resolver(key)
            if not self.add_device(key, details, cred.username, cred.password):
                break
            active_keys.add(key)
            added += 1
        return added

    def reconnect_failed(self) -> int:
        count = 0
        for tile in self.visible_tiles():
            if tile.is_failed():
                tile.retry_now()
                count += 1
        return count

    def swap_tiles(self, source_index: int, target_index: int) -> None:
        if not (0 <= source_index < len(self.tiles) and 0 <= target_index < len(self.tiles)):
            return
        if source_index == target_index:
            return
        src_tile = self.tiles[source_index]
        dst_tile = self.tiles[target_index]
        src_snap = src_tile.snapshot_assignment()
        dst_snap = dst_tile.snapshot_assignment()
        prefer_sub = self.mode > 1 and self.focused_tile is None
        src_tile.restore_assignment(dst_snap, prefer_substream=prefer_sub)
        dst_tile.restore_assignment(src_snap, prefer_substream=prefer_sub)
        self._emit_status()
        self.feedback.emit("已调整预览画面位置", "info")

    def update_credentials(
        self, key: str, username: str, password: str, *, restart_if_failed: bool = True
    ) -> None:
        for tile in self.tiles:
            if tile.device_key == key:
                tile.update_credentials(
                    username, password, restart_if_failed=restart_if_failed
                )

    def toggle_focus(self, tile: VideoTile) -> None:
        if self.focused_tile is tile:
            self.set_mode(self.mode)
            return
        self.focused_tile = tile
        self._clear_grid_stretches()
        for candidate in self.tiles:
            candidate.setVisible(candidate is tile)
            if (
                candidate is not tile
                and candidate.details
                and not candidate._demo_mode
                and not candidate._paused
            ):
                candidate.pause(user=False)
        tile.setVisible(True)
        tile.set_compact(False)
        tile.set_decode_budget(1280, 25.0)
        changed = tile.select_role("主码流")
        if tile.details and not tile._demo_mode:
            if tile._paused:
                tile.resume()
            elif not changed and tile._worker is None and not tile._failed:
                tile.start()
        self.grid.addWidget(tile, 0, 0)
        self.grid.setRowStretch(0, 1)
        self.grid.setColumnStretch(0, 1)
        self.set_active_tile(tile)
        self._emit_status()

    def exit_focus(self) -> bool:
        if self.focused_tile is None:
            return False
        self.set_mode(self.mode)
        return True

    def stop_all(self) -> None:
        for tile in self.tiles:
            tile.clear()
        self._emit_status()

    def assigned_count(self) -> int:
        return sum(1 for tile in self.tiles if tile.details is not None)

    def clear_device(self, key: str) -> int:
        """Release every tile showing ``key``; returns how many were cleared."""
        cleared = 0
        for tile in self.tiles:
            if tile.details is not None and tile.device_key == key:
                if self.focused_tile is tile:
                    self.focused_tile = None
                    self.set_mode(self.mode)
                tile.clear()
                cleared += 1
        if cleared:
            self._emit_status()
        return cleared

    def saved_layout(self) -> list[dict[str, object]]:
        """Serializable tile assignments (live streams only, no demo frames)."""
        layout: list[dict[str, object]] = []
        for tile in self.tiles:
            if tile.details is None or tile._demo_mode or not tile.device_key:
                continue
            stream = tile.current_stream()
            layout.append(
                {
                    "index": tile.index,
                    "key": tile.device_key,
                    "token": stream.token if stream else "",
                }
            )
        return layout

    def shutdown(self, timeout: float = 4.0) -> None:
        """Stop all decoders in parallel, then wait under one shared deadline.

        Stopping tile-by-tile used to wait up to 3.5 s per tile, so closing a
        busy nine-way wall could hang for half a minute.
        """
        workers: list[PreviewThread] = []
        for tile in self.tiles:
            workers.extend(tile.begin_shutdown())
        _wait_for_workers(workers, timeout)

    def _remove_tile(self, tile: VideoTile) -> None:
        tile.clear()
        self._emit_status()
