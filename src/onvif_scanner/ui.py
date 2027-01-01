from __future__ import annotations

import json
import os
from collections import deque
from collections.abc import Callable
from html import escape

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    Qt,
    QTime,
    QTimer,
)
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QStatusBar,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .credentials import (
    DEFAULT_PROFILE,
    Credential,
    CredentialStore,
    CredentialStoreError,
)
from .dashboard import (
    CredentialsPanel,
    CredentialTargetList,
    DeviceInspector,
    DeviceList,
    ManualDeviceDialog,
    VideoTile,
    VideoWall,
    copy_text,
    device_text,
)
from .models import DeviceDetails, DiscoveredDevice, StreamProfile
from .ptz_panel import PtzPanel
from .theme import APP_STYLE
from .widgets import (
    FilterChipGroup,
    LogEntry,
    ScanProgressBar,
    SidebarNav,
    StyledComboBox,
    ToastBanner,
    make_vector_icon,
)
from .workers import DeviceQueryThread, DiscoveryThread, PtzWorker


def _infer_log_level(message: str) -> str:
    if any(word in message for word in ("失败", "错误", "无法", "中断")):
        return "ERR"
    if any(word in message for word in ("超时", "警告", "未找到", "已满")):
        return "WARN"
    if any(word in message for word in ("成功", "已安全保存", "已恢复", "截图已保存")):
        return "OK"
    return "INFO"


def _infer_log_category(message: str) -> str:
    if any(word in message for word in ("预览", "RTSP", "画面", "布局", "截图", "重连")):
        return "preview"
    if any(word in message for word in ("凭据", "认证", "账号", "钥匙串")):
        return "auth"
    if any(word in message for word in ("发现", "扫描", "读取", "设备")):
        return "discovery"
    return "system"


class MainWindow(QMainWindow):
    def __init__(self, credential_store: CredentialStore | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"ONVIF Deck · 设备工作台 v{__version__}")
        self.resize(1580, 980)
        self.setMinimumSize(1180, 760)
        self.setStyleSheet(APP_STYLE)

        self.devices: dict[str, DiscoveredDevice] = {}
        self.details: dict[str, DeviceDetails] = {}
        self._service_index: dict[str, str] = {}  # normalized_service_key -> primary key
        self._scan_thread: DiscoveryThread | None = None
        self._query_threads: dict[str, DeviceQueryThread] = {}
        # Bounded concurrency: (key, explicit credential or None for resolved)
        self._query_queue: deque[tuple[str, Credential | None]] = deque()
        self._pending_preview: set[str] = set()
        # device_key -> (tile index, stream token), restored from the last session
        self._pending_wall_restore: dict[str, tuple[int, str]] = {}
        self._log_entries: deque[LogEntry] = deque(maxlen=2000)
        self._alert_count = 0
        self._log_rendered_count = 0
        self._log_filter_mode = "all"
        self._log_search_query = ""
        self._page_anim: QPropertyAnimation | None = None
        self._allow_animations = os.environ.get("QT_QPA_PLATFORM") != "offscreen"
        self._closing = False
        # device key -> PtzWorker (or a compatible fake injected by tests/demo)
        self._ptz_workers: dict[str, object] = {}
        self.ptz_worker_factory: Callable[[str, DeviceDetails, Credential], object] | None = None

        self.credential_store = credential_store or CredentialStore()
        self.session_credentials: dict[str, Credential] = {}
        default_credential = self.credential_store.load(DEFAULT_PROFILE)
        self.session_credentials[DEFAULT_PROFILE] = default_credential

        self._build_ui()
        self.log_edit.document().setMaximumBlockCount(self._log_entries.maxlen or 2000)
        self._log_search_timer = QTimer(self)
        self._log_search_timer.setSingleShot(True)
        self._log_search_timer.setInterval(160)
        self._log_search_timer.timeout.connect(self._render_logs)
        self._wire_events()
        self.credentials_panel.set_context(DEFAULT_PROFILE, None, False)
        self.credentials_panel.set_credential(default_credential)
        self._restore_window_state()
        self._ptz_filter_installed = False
        self._activate_nav(0, animate=False)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        root_layout = QHBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.sidebar = SidebarNav(__version__)
        root_layout.addWidget(self.sidebar)

        workspace = QWidget()
        workspace.setObjectName("workspace")
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)
        workspace_layout.addWidget(self._build_topbar())

        self.page_stack = QStackedWidget()
        self.page_stack.setObjectName("pageStack")
        self.page_stack.addWidget(self._build_discovery_page())
        self.page_stack.addWidget(self._build_preview_page())
        self.page_stack.addWidget(self._build_credentials_page())
        self.page_stack.addWidget(self._build_log_page())
        workspace_layout.addWidget(self.page_stack, 1)
        root_layout.addWidget(workspace, 1)

        self.setCentralWidget(root)
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("就绪 · 配置凭据后扫描局域网摄像头")
        self.toast = ToastBanner(self)

    def _build_topbar(self) -> QFrame:
        topbar = QFrame()
        topbar.setObjectName("topBar")
        topbar.setFixedHeight(74)
        layout = QHBoxLayout(topbar)
        layout.setContentsMargins(20, 10, 18, 10)
        layout.setSpacing(8)

        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        self.page_title = QLabel("设备发现")
        self.page_title.setObjectName("pageTitle")
        self.page_subtitle = QLabel("扫描局域网并识别设备、通道与码流")
        self.page_subtitle.setObjectName("pageSubtitle")
        title_box.addWidget(self.page_title)
        title_box.addWidget(self.page_subtitle)

        self.device_chip = QLabel("0 台设备")
        self.device_chip.setObjectName("summaryChip")
        self.stream_chip = QLabel("0 路码流")
        self.stream_chip.setObjectName("summaryChip")
        self.online_chip = QLabel("等待扫描")
        self.online_chip.setObjectName("onlineChip")

        self.auth_button = QPushButton("凭据设置")
        self.manual_button = QPushButton("手动添加")
        self.stop_all_button = QPushButton("停止全部预览")
        self.stop_all_button.setObjectName("danger")
        self.stop_all_button.setEnabled(False)
        self.stop_scan_button = QPushButton("停止扫描")
        self.stop_scan_button.setEnabled(False)
        self.scan_button = QPushButton("扫描设备")
        self.scan_button.setObjectName("primary")
        self.scan_button.setIcon(make_vector_icon("scan", "#04201c", 14))
        self.manual_button.setIcon(make_vector_icon("add", "#e6edf3", 14))
        self.auth_button.setIcon(make_vector_icon("key", "#e6edf3", 14))
        self.stop_all_button.setIcon(make_vector_icon("stop", "#f87171", 14))
        for button in (self.scan_button, self.manual_button, self.auth_button, self.stop_all_button):
            button.setIconSize(QSize(14, 14))
            button.setText(f" {button.text()}")

        layout.addLayout(title_box)
        layout.addSpacing(12)
        for chip in (self.device_chip, self.stream_chip, self.online_chip):
            chip.setFixedHeight(28)
            layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        layout.addWidget(self.auth_button)
        layout.addWidget(self.manual_button)
        layout.addWidget(self.stop_all_button)
        layout.addWidget(self.stop_scan_button)
        layout.addWidget(self.scan_button)
        return topbar

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)
        return page, layout

    def _build_discovery_page(self) -> QWidget:
        page, layout = self._page()
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(10)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索设备名称、IP、厂商、型号或编码 (Ctrl+F)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(260)
        self.search_edit.setMaximumWidth(460)

        self.device_filter_chips = FilterChipGroup(
            [
                ("all", "全部"),
                ("online", "在线"),
                ("attention", "待处理/异常"),
                ("multichannel", "多通道"),
            ]
        )
        bar.addWidget(self.search_edit, 1)
        bar.addWidget(self.device_filter_chips)
        bar.addStretch(1)
        hint = QLabel("双击卡片加入预览 · 支持拖入分屏")
        hint.setObjectName("hint")
        bar.addWidget(hint)
        layout.addWidget(toolbar)

        self.scan_progress = ScanProgressBar()
        layout.addWidget(self.scan_progress)

        body = QHBoxLayout()
        body.setSpacing(10)
        body.addWidget(self._build_device_pane())
        self.device_inspector = DeviceInspector()
        body.addWidget(self.device_inspector, 1)
        layout.addLayout(body, 1)
        return page

    def _build_device_pane(self) -> QFrame:
        pane = QFrame()
        pane.setObjectName("devicePane")
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(8)
        header = QHBoxLayout()
        self.device_title = QLabel("已发现设备 (0)")
        self.device_title.setObjectName("sectionTitle")
        refresh = QToolButton()
        refresh.setObjectName("inlineCopyBtn")
        refresh.setIcon(make_vector_icon("refresh", "#334155", 14))
        refresh.setIconSize(QSize(14, 14))
        refresh.setFixedSize(28, 28)
        refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh.setToolTip("重新扫描 (Ctrl+R)")
        header.addWidget(self.device_title)
        header.addStretch(1)
        header.addWidget(refresh)
        layout.addLayout(header)
        self.device_list = DeviceList()
        layout.addWidget(self.device_list, 1)
        hint = QLabel("点击卡片查看详情；双击或拖动至实时预览页")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        refresh.clicked.connect(self.start_scan)
        return pane

    def _build_preview_page(self) -> QWidget:
        page, layout = self._page()
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(8)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        for count, text in ((1, "单画面"), (4, "四分屏"), (9, "九分屏")):
            button = QPushButton(text)
            button.setObjectName("segmented")
            button.setCheckable(True)
            button.setChecked(count == 4)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mode_group.addButton(button, count)
            button.toggled.connect(
                lambda checked, count=count: checked and self.set_grid_mode(count)
            )
            bar.addWidget(button)

        bar.addSpacing(6)
        self.wall_status_chip = QLabel("0 / 4 画面运行中")
        self.wall_status_chip.setObjectName("summaryChip")
        bar.addWidget(self.wall_status_chip)

        self.fill_wall_button = QPushButton("一键填入设备")
        self.fill_wall_button.setToolTip("将尚未预览的已读取设备自动填入空闲画面")
        self.reconnect_failed_button = QPushButton("重连异常")
        self.reconnect_failed_button.setToolTip("重试所有连接失败或超时的预览位 (Ctrl+R)")
        self.reconnect_failed_button.setEnabled(False)
        bar.addWidget(self.fill_wall_button)
        bar.addWidget(self.reconnect_failed_button)
        bar.addStretch(1)

        self.preview_device_combo = StyledComboBox()
        self.preview_device_combo.setMinimumWidth(250)
        self.preview_device_combo.set_popup_min_width(310)
        self.preview_device_combo.addItem("选择要加入的设备", "")
        self.preview_add_button = QPushButton("加入空闲画面")
        self.preview_add_button.setObjectName("primary")
        self.preview_add_button.setIcon(make_vector_icon("add", "#04201c", 14))
        self.ptz_toggle_button = QPushButton("云台控制")
        self.ptz_toggle_button.setObjectName("toggleBtn")
        self.ptz_toggle_button.setCheckable(True)
        self.ptz_toggle_button.setIcon(make_vector_icon("joystick", "#fbbf24", 14))
        self.ptz_toggle_button.setToolTip("显示 / 隐藏云台控制面板")
        for button in (self.preview_add_button, self.ptz_toggle_button):
            button.setIconSize(QSize(14, 14))
            button.setText(f" {button.text()}")
        bar.addWidget(self.preview_device_combo)
        bar.addWidget(self.preview_add_button)
        bar.addSpacing(4)
        bar.addWidget(self.ptz_toggle_button)
        layout.addWidget(toolbar)

        body = QHBoxLayout()
        body.setSpacing(10)
        self.video_wall = VideoWall()
        self.ptz_panel = PtzPanel()
        body.addWidget(self.video_wall, 1)
        body.addWidget(self.ptz_panel)
        layout.addLayout(body, 1)
        show_ptz = self.credential_store.settings.value("preview/ptz_panel", True)
        show_ptz = str(show_ptz).lower() not in {"false", "0"}
        self.ptz_panel.setVisible(show_ptz)
        self.ptz_toggle_button.setChecked(show_ptz)
        return page

    def _build_credentials_page(self) -> QWidget:
        page, layout = self._page()
        body = QHBoxLayout()
        body.setSpacing(10)

        left_pane = QFrame()
        left_pane.setObjectName("credentialsListPane")
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(12, 14, 12, 12)
        left_layout.setSpacing(8)
        left_title = QLabel("凭据目标")
        left_title.setObjectName("sectionTitle")
        left_hint = QLabel("选择摄像头即可建立专用账号覆盖。")
        left_hint.setObjectName("hint")
        left_hint.setWordWrap(True)
        self.credential_target_list = CredentialTargetList()
        left_layout.addWidget(left_title)
        left_layout.addWidget(left_hint)
        left_layout.addWidget(self.credential_target_list, 1)

        self.credentials_panel = CredentialsPanel()
        body.addWidget(left_pane)
        body.addWidget(self.credentials_panel, 1)
        layout.addLayout(body, 1)
        return page

    def _build_log_page(self) -> QWidget:
        page, layout = self._page()
        toolbar = QFrame()
        toolbar.setObjectName("toolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(10)

        self.log_search_edit = QLineEdit()
        self.log_search_edit.setPlaceholderText("搜索日志内容、IP 或状态 (Ctrl+F)")
        self.log_search_edit.setClearButtonEnabled(True)
        self.log_search_edit.setMinimumWidth(240)
        self.log_search_edit.setMaximumWidth(400)

        self.log_filter_chips = FilterChipGroup(
            [
                ("all", "全部"),
                ("alert", "错误与警告"),
                ("discovery", "发现与认证"),
                ("preview", "实时预览"),
            ]
        )
        bar.addWidget(self.log_search_edit, 1)
        bar.addWidget(self.log_filter_chips)
        bar.addStretch(1)
        layout.addWidget(toolbar)

        card = QFrame()
        card.setObjectName("logPageCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("运行日志")
        title.setObjectName("sectionTitle")
        self.log_count = QLabel("0 条")
        self.log_count.setObjectName("badge")
        self.export_log_button = QPushButton("导出日志")
        self.copy_log_button = QPushButton("复制日志")
        self.clear_log_button = QPushButton("清空")
        header.addWidget(title)
        header.addWidget(self.log_count)
        header.addStretch(1)
        header.addWidget(self.export_log_button)
        header.addWidget(self.copy_log_button)
        header.addWidget(self.clear_log_button)
        card_layout.addLayout(header)

        self.log_edit = QTextEdit()
        self.log_edit.setObjectName("logEdit")
        self.log_edit.setReadOnly(True)
        self.log_edit.setPlaceholderText("扫描、认证、码流读取和预览事件会显示在这里")
        card_layout.addWidget(self.log_edit, 1)
        layout.addWidget(card, 1)
        return page

    def _wire_events(self) -> None:
        self.sidebar.nav_changed.connect(self._activate_nav)
        self.scan_button.clicked.connect(self.start_scan)
        self.stop_scan_button.clicked.connect(self.stop_scan)
        self.stop_all_button.clicked.connect(lambda: self.stop_all_previews())
        self.manual_button.clicked.connect(self.add_manual_device)
        self.auth_button.clicked.connect(lambda: self._activate_nav(2))

        self.search_edit.textChanged.connect(self.device_list.filter)
        self.device_filter_chips.filter_changed.connect(self.device_list.set_filter_mode)

        self.preview_add_button.clicked.connect(self._add_preview_combo_device)
        self.fill_wall_button.clicked.connect(self.fill_preview_wall)
        self.reconnect_failed_button.clicked.connect(self.reconnect_failed_tiles)

        self.log_search_edit.textChanged.connect(self._on_log_search_changed)
        self.log_filter_chips.filter_changed.connect(self._on_log_filter_changed)
        self.export_log_button.clicked.connect(self.export_logs)
        self.copy_log_button.clicked.connect(self._copy_logs)
        self.clear_log_button.clicked.connect(self.clear_logs)

        self.device_list.device_selected.connect(self.show_device_details)
        self.device_list.add_requested.connect(self.add_device_to_wall)
        self.device_list.copy_requested.connect(self.copy_device)
        self.device_list.read_requested.connect(self.query_device)
        self.device_list.remove_requested.connect(self.remove_device)
        self.device_list.itemDoubleClicked.connect(
            lambda _item: self.add_device_to_wall(self.device_list.selected_key())
        )
        self.device_inspector.refresh_requested.connect(self.query_device)
        self.device_inspector.copy_requested.connect(self.copy_device)
        self.device_inspector.add_requested.connect(self.add_device_to_wall)
        self.device_inspector.add_stream_requested.connect(self.add_stream_to_wall)
        self.device_inspector.scan_requested.connect(self.start_scan)
        self.device_inspector.manual_add_requested.connect(self.add_manual_device)
        self.device_inspector.feedback.connect(self.show_toast)

        self.video_wall.log_message.connect(
            lambda msg, level: self.log(msg, level=level, category="preview")
        )
        self.video_wall.device_dropped.connect(self._device_dropped)
        self.video_wall.wall_status_changed.connect(self._on_wall_status_changed)
        self.video_wall.feedback.connect(self.show_toast)
        self.video_wall.tile_activated.connect(self._bind_ptz_to_tile)
        self.video_wall.ptz_requested.connect(self._on_tile_ptz_requested)
        self.ptz_panel.close_requested.connect(lambda: self.set_ptz_panel_visible(False))
        self.ptz_panel.feedback.connect(self._on_ptz_feedback)
        self.ptz_toggle_button.toggled.connect(self.set_ptz_panel_visible)

        self.credential_target_list.target_selected.connect(
            self._on_credential_target_selected
        )
        self.credentials_panel.save_credentials_requested.connect(
            self.save_current_credentials
        )
        self.credentials_panel.test_connection_requested.connect(
            self.test_current_connection
        )
        self.credentials_panel.reset_credentials_requested.connect(
            self.reset_current_credentials
        )
        self.credentials_panel.username_edit.textChanged.connect(
            self._cache_current_credentials
        )
        self.credentials_panel.password_edit.textChanged.connect(
            self._cache_current_credentials
        )
        self.credentials_panel.remember_check.toggled.connect(
            self._cache_current_credentials
        )

        # Keyboard shortcuts
        QShortcut(QKeySequence.StandardKey.Copy, self).activated.connect(
            self.copy_selected_context
        )
        for index in range(4):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda idx=index: self._activate_nav(idx))
        QShortcut(QKeySequence("Ctrl+R"), self).activated.connect(self._shortcut_refresh)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self._shortcut_search)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self).activated.connect(
            self._shortcut_escape
        )

    # ---------- PTZ ----------
    def set_ptz_panel_visible(self, visible: bool) -> None:
        self.ptz_panel.setVisible(visible)
        if self.ptz_toggle_button.isChecked() != visible:
            self.ptz_toggle_button.blockSignals(True)
            self.ptz_toggle_button.setChecked(visible)
            self.ptz_toggle_button.blockSignals(False)
        self.credential_store.settings.setValue("preview/ptz_panel", visible)
        if visible:
            self._bind_ptz_to_tile(self.video_wall.active_tile)

    def _on_tile_ptz_requested(self, tile: VideoTile) -> None:
        self.set_ptz_panel_visible(True)
        self._bind_ptz_to_tile(tile)

    def _on_ptz_feedback(self, message: str, kind: str) -> None:
        self.show_toast(message, kind)
        level = {"error": "ERR", "success": "OK", "warning": "WARN"}.get(kind, "INFO")
        self.log(f"云台：{message}", level=level, category="preview")

    def _ptz_worker_for(self, key: str, details: DeviceDetails) -> object:
        worker = self._ptz_workers.get(key)
        if worker is None:
            credential = self.credentials_for_device(key)
            if self.ptz_worker_factory is not None:
                worker = self.ptz_worker_factory(key, details, credential)
            else:
                worker = PtzWorker(
                    details.discovery.device_service_url,
                    credential.username,
                    credential.password,
                    details.ptz_service_url,
                    details.imaging_service_url,
                    self,
                )
            self._ptz_workers[key] = worker
        return worker

    def _drop_ptz_worker(self, key: str | None = None) -> None:
        """Shut down PTZ workers (all of them when ``key`` is None)."""
        keys = list(self._ptz_workers) if key is None else [key]
        for worker_key in keys:
            worker = self._ptz_workers.pop(worker_key, None)
            if worker is None:
                continue
            self.ptz_panel.release_if(worker)
            shutdown = getattr(worker, "shutdown", None)
            if callable(shutdown):
                shutdown(0.8)

    def _bind_ptz_to_tile(self, tile: VideoTile | None) -> None:
        panel = self.ptz_panel
        if tile is None or tile.details is None:
            panel.unbind("点击一个预览画面以绑定云台；支持云台的画面会显示摇杆按钮")
            return
        details = tile.details
        name = tile.title_label.text()
        title = f"预览位 {tile.index + 1} · {name}"
        if not details.supports_ptz:
            panel.unbind("当前画面的设备未提供 PTZ 云台服务", title)
            return
        stream = tile.current_stream()
        if stream is None or not stream.has_ptz:
            stream = next((s for s in details.streams if s.has_ptz), None)
        if stream is None:
            panel.unbind("该设备的码流未关联 PTZ 配置", title)
            return
        if panel.isHidden():
            return
        panel.bind(
            title=title,
            worker=self._ptz_worker_for(tile.device_key, details),
            profile_token=stream.token,
            source_token=stream.source_token,
            supports_focus=details.supports_focus,
        )

    def eventFilter(self, watched: object, event: object) -> bool:
        etype = event.type()
        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and self._ptz_keys_enabled():
            if not event.isAutoRepeat() and isinstance(watched, QWidget) and watched.window() is self:
                if etype == QEvent.Type.KeyPress:
                    if self.ptz_panel.handle_key_press(event.key()):
                        return True
                elif self.ptz_panel.handle_key_release(event.key()):
                    return True
            elif event.isAutoRepeat() and event.key() in (
                Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down,
                Qt.Key.Key_Plus, Qt.Key.Key_Minus, Qt.Key.Key_Equal,
            ) and self.ptz_panel.is_bound():
                return True  # swallow repeats so the camera keeps one smooth move
        return super().eventFilter(watched, event)

    def _set_ptz_key_filter(self, enabled: bool) -> None:
        """Only watch app-wide key events while the preview page is shown."""
        app = QApplication.instance()
        if app is None or enabled == self._ptz_filter_installed:
            return
        if enabled:
            app.installEventFilter(self)
        else:
            app.removeEventFilter(self)
            self.ptz_panel.stop_motion()
        self._ptz_filter_installed = enabled

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.ptz_panel.stop_motion()
            self.ptz_panel.stop_focus()
        super().changeEvent(event)

    def _ptz_keys_enabled(self) -> bool:
        if self._closing or self.page_stack.currentIndex() != 1:
            return False
        if not self.ptz_panel.isVisible() or not self.ptz_panel.is_bound():
            return False
        focused = QApplication.focusWidget()
        return not isinstance(focused, (QLineEdit, QTextEdit, QComboBox, QAbstractSpinBox))

    def _shortcut_refresh(self) -> None:
        current = self.page_stack.currentIndex()
        if current == 0:
            self.start_scan()
        elif current == 1:
            self.reconnect_failed_tiles()

    def _shortcut_search(self) -> None:
        current = self.page_stack.currentIndex()
        if current == 0:
            self.search_edit.setFocus()
            self.search_edit.selectAll()
        elif current == 3:
            self.log_search_edit.setFocus()
            self.log_search_edit.selectAll()

    def _shortcut_escape(self) -> None:
        if self.page_stack.currentIndex() == 1:
            if self.video_wall.exit_focus():
                self.show_toast("已退出聚焦模式，恢复分屏布局", "info")

    def show_toast(self, message: str, kind: str = "info") -> None:
        self.toast.show_message(message, kind)
        self.statusBar().showMessage(message)

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()

    def _restore_window_state(self) -> None:
        geometry = self.credential_store.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        mode = int(self.credential_store.settings.value("preview/grid_mode", 4) or 4)
        button = self.mode_group.button(mode)
        if button:
            button.setChecked(True)

    def _activate_nav(self, index: int, *, animate: bool = True) -> None:
        titles = (
            ("设备发现", "扫描局域网并识别设备、通道与码流"),
            ("实时预览", "多路 RTSP 预览、自适应重连与独立码流控制"),
            ("凭据管理", "管理全局默认账号与设备专用凭据覆盖"),
            ("运行日志", "筛选、搜索并导出扫描、认证与预览事件"),
        )
        index = max(0, min(index, len(titles) - 1))
        previous = self.page_stack.currentIndex()
        self.page_stack.setCurrentIndex(index)
        self.page_title.setText(titles[index][0])
        self.page_subtitle.setText(titles[index][1])
        self.sidebar.set_active(index, animate=(animate and self._allow_animations))
        self._set_ptz_key_filter(index == 1)

        is_discovery = index == 0
        self.scan_button.setVisible(is_discovery)
        self.stop_scan_button.setVisible(is_discovery)
        self.manual_button.setVisible(is_discovery)
        self.stop_all_button.setVisible(index == 1)
        self.auth_button.setVisible(index != 2)

        if animate and self._allow_animations and previous != index:
            page = self.page_stack.widget(index)
            if page is not None:
                self._animate_page_fade(page)

        if index == 0:
            self.device_list.setFocus()
        elif index == 1:
            self.video_wall.setFocus()
        elif index == 2:
            self.credentials_panel.username_edit.setFocus()
        else:
            self.log_edit.setFocus()

    def _animate_page_fade(self, page: QWidget) -> None:
        if self._page_anim is not None:
            self._page_anim.stop()
            self._page_anim = None
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(130)
        anim.setStartValue(0.82)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _cleanup() -> None:
            page.setGraphicsEffect(None)
            self._page_anim = None

        anim.finished.connect(_cleanup)
        self._page_anim = anim
        anim.start()

    # ---------- Structured Logs ----------
    def log(
        self,
        message: str,
        *,
        level: str | None = None,
        category: str | None = None,
    ) -> None:
        entry = LogEntry(
            timestamp=QTime.currentTime().toString("HH:mm:ss"),
            level=(level or _infer_log_level(message)).upper(),
            category=category or _infer_log_category(message),
            message=message,
        )
        if len(self._log_entries) == self._log_entries.maxlen:
            dropped = self._log_entries[0]
            if dropped.level in ("WARN", "ERR"):
                self._alert_count = max(0, self._alert_count - 1)
        self._log_entries.append(entry)
        if entry.level in ("WARN", "ERR"):
            self._alert_count += 1
        self._append_log_entry(entry)
        self._update_sidebar_badges()

    def _log_view_at_bottom(self) -> bool:
        bar = self.log_edit.verticalScrollBar()
        return bar.value() >= bar.maximum() - 4

    def _append_log_entry(self, entry: LogEntry) -> None:
        """Append a single entry without re-rendering the whole document."""
        if self._entry_matches_log_filter(entry):
            stick = self._log_view_at_bottom()
            bar = self.log_edit.verticalScrollBar()
            previous = bar.value()
            self.log_edit.append(self._format_log_html(entry))
            self._log_rendered_count += 1
            if stick:
                bar.setValue(bar.maximum())
            else:
                bar.setValue(previous)
        self._update_log_count()

    def _update_log_count(self) -> None:
        total = len(self._log_entries)
        if self._log_filter_mode == "all" and not self._log_search_query:
            shown = total
        else:
            shown = min(
                self._log_rendered_count,
                total,
                self.log_edit.document().blockCount(),
            )
        if shown == total:
            self.log_count.setText(f"{total} 条")
        else:
            self.log_count.setText(f"{shown} / {total} 条")

    def _entry_matches_log_filter(self, entry: LogEntry) -> bool:
        if self._log_filter_mode == "alert" and entry.level not in ("WARN", "ERR"):
            return False
        if self._log_filter_mode == "discovery" and entry.category not in (
            "discovery",
            "auth",
        ):
            return False
        if self._log_filter_mode == "preview" and entry.category != "preview":
            return False
        if self._log_search_query:
            haystack = f"{entry.timestamp} {entry.level} {entry.message}".lower()
            if self._log_search_query not in haystack:
                return False
        return True

    @staticmethod
    def _format_log_html(entry: LogEntry) -> str:
        level_colors = {
            "INFO": ("#38bdf8", "INFO"),
            "OK": ("#34d399", " OK "),
            "WARN": ("#fbbf24", "WARN"),
            "ERR": ("#f87171", "ERR "),
        }
        color, tag = level_colors.get(entry.level, ("#94a3b8", entry.level[:4]))
        msg_color = "#fca5a5" if entry.level == "ERR" else "#fde68a" if entry.level == "WARN" else "#e2e8f0"
        return (
            f'<span style="color:#64748b;">{escape(entry.timestamp)}</span>  '
            f'<span style="color:{color};font-weight:700;">[{escape(tag)}]</span>  '
            f'<span style="color:{msg_color};">{escape(entry.message)}</span>'
        )

    def _render_logs(self) -> None:
        matched = [
            entry for entry in self._log_entries if self._entry_matches_log_filter(entry)
        ]
        self.log_edit.clear()
        if matched:
            self.log_edit.setHtml(
                "".join(f"<div>{self._format_log_html(entry)}</div>" for entry in matched)
            )
        self._log_rendered_count = len(matched)
        bar = self.log_edit.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._update_log_count()

    def _on_log_search_changed(self, text: str) -> None:
        self._log_search_query = text.strip().lower()
        # Debounce: re-rendering 2000 lines on every keystroke feels sluggish.
        self._log_search_timer.start()

    def _on_log_filter_changed(self, mode: str) -> None:
        self._log_filter_mode = mode or "all"
        self._log_search_timer.stop()
        self._render_logs()

    def _copy_logs(self) -> None:
        matched = [
            entry for entry in self._log_entries if self._entry_matches_log_filter(entry)
        ]
        text = "\n".join(
            f"{e.timestamp} [{e.level}] {e.message}" for e in matched
        )
        copy_text(text)
        self.show_toast(f"已复制 {len(matched)} 条日志", "success")

    def export_logs(self) -> None:
        if not self._log_entries:
            self.show_toast("当前没有可导出的日志", "warning")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出运行日志", "onvif-deck-runtime.log", "日志文件 (*.log *.txt)"
        )
        if not path:
            return
        text = "\n".join(
            f"{e.timestamp} [{e.level}] [{e.category}] {e.message}"
            for e in self._log_entries
        )
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text + "\n")
            self.show_toast(f"日志已导出：{path}", "success")
        except OSError as exc:
            self.show_toast(f"导出失败：{exc}", "error")

    def clear_logs(self) -> None:
        self._log_entries.clear()
        self._alert_count = 0
        self._log_rendered_count = 0
        self.log_edit.clear()
        self.log_count.setText("0 条")
        self._update_sidebar_badges()

    # ---------- Discovery & Deduplication ----------
    def _set_online_chip(self, text: str, state: str = "idle") -> None:
        self.online_chip.setText(text)
        self.online_chip.setProperty("state", state)
        self.online_chip.style().unpolish(self.online_chip)
        self.online_chip.style().polish(self.online_chip)

    def start_scan(self) -> None:
        if self._scan_thread and self._scan_thread.isRunning():
            return
        default = self.session_credentials.get(DEFAULT_PROFILE)
        if not default or not default.username:
            self._activate_nav(2)
            QMessageBox.information(
                self,
                "请先配置 ONVIF 账号",
                "首次扫描前请填写默认用户名和密码。输入后可直接扫描，保存后下次自动读取。",
            )
            return
        self.scan_button.setEnabled(False)
        self.stop_scan_button.setEnabled(True)
        self._set_online_chip("扫描中…", "working")
        self.scan_progress.start(5000)
        self.statusBar().showMessage("正在通过 WS-Discovery 扫描所有活动 IPv4 网卡…")
        self.log("开始扫描局域网设备（5 秒）", level="INFO", category="discovery")

        # Automatically retry previously failed/unread devices on re-scan.
        for key in list(self.devices):
            if key not in self.details:
                self.query_device(key)

        worker = DiscoveryThread(5.0, self)
        self._scan_thread = worker
        worker.device_found.connect(self.add_discovered_device)
        worker.scan_error.connect(self._on_scan_error)
        worker.scan_complete.connect(self._on_scan_complete)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def stop_scan(self) -> None:
        if self._scan_thread:
            self._scan_thread.stop()
            self.stop_scan_button.setEnabled(False)
            self.scan_progress.stop()
            self.statusBar().showMessage("正在停止扫描…")

    def _on_scan_error(self, message: str) -> None:
        self.scan_progress.stop()
        self.log(f"扫描失败：{message}", level="ERR", category="discovery")
        self._set_online_chip("扫描失败", "error")
        self.show_toast(f"扫描失败：{message}", "error")
        self._reset_scan_buttons()

    def _on_scan_complete(self, count: int) -> None:
        self.scan_progress.finish()
        self.log(
            f"扫描完成，本轮收到 {count} 个设备响应", level="OK", category="discovery"
        )
        self.statusBar().showMessage(f"扫描完成，共发现 {len(self.devices)} 个设备")
        self._reset_scan_buttons()
        self._update_summary()

    def _reset_scan_buttons(self) -> None:
        self.scan_button.setEnabled(True)
        self.stop_scan_button.setEnabled(False)
        self._scan_thread = None

    def _merge_discovered_device(
        self, existing_key: str, incoming: DiscoveredDevice
    ) -> None:
        existing = self.devices[existing_key]
        merged_xaddrs = list(dict.fromkeys([*existing.xaddrs, *incoming.xaddrs]))
        merged_scopes = list(dict.fromkeys([*existing.scopes, *incoming.scopes]))
        merged_types = list(dict.fromkeys([*existing.types, *incoming.types]))
        merged = DiscoveredDevice(
            endpoint=existing.endpoint,
            xaddrs=merged_xaddrs,
            scopes=merged_scopes,
            types=merged_types,
            remote_address=existing.remote_address or incoming.remote_address,
        )
        self.devices[existing_key] = merged
        card = self.device_list.cards.get(existing_key)
        if card:
            card.update_discovery(merged)
        label = f"{merged.display_name}  ·  {merged.host}"
        combo_idx = self.preview_device_combo.findData(existing_key)
        if combo_idx >= 0:
            self.preview_device_combo.setItemText(combo_idx, label)
        self.credential_target_list.upsert_device(
            existing_key,
            merged,
            has_custom=self.credential_store.has_custom_binding(existing_key),
        )
        if self.device_list.selected_key() == existing_key:
            self.show_device_details(existing_key)
        if existing_key not in self.details:
            self.query_device(existing_key)

    def add_discovered_device(self, device: DiscoveredDevice) -> str:
        raw_key = device.endpoint or device.device_service_url
        svc_key = device.service_key
        if raw_key in self.devices:
            self._merge_discovered_device(raw_key, device)
            return raw_key
        if svc_key and svc_key in self._service_index:
            canonical_key = self._service_index[svc_key]
            self._merge_discovered_device(canonical_key, device)
            self.log(
                f"已合并重复设备：{device.host}（复用现有记录）",
                level="INFO",
                category="discovery",
            )
            return canonical_key

        self.devices[raw_key] = device
        if svc_key:
            self._service_index[svc_key] = raw_key
        self.device_list.add_device(raw_key, device)
        label = f"{device.display_name}  ·  {device.host}"
        self.preview_device_combo.addItem(label, raw_key)
        self.credential_target_list.upsert_device(
            raw_key,
            device,
            has_custom=self.credential_store.has_custom_binding(raw_key),
        )
        self.log(
            f"发现设备：{device.host} → {device.device_service_url}",
            level="INFO",
            category="discovery",
        )
        self._update_summary()
        self.query_device(raw_key)
        return raw_key

    def add_manual_device(self) -> None:
        dialog = ManualDeviceDialog(self)
        if dialog.exec() != ManualDeviceDialog.DialogCode.Accepted:
            return
        url, host, alias, username, password = dialog.values()
        if not url or not host:
            return
        scopes = (
            [f"onvif://www.onvif.org/name/{alias.replace(' ', '%20')}"] if alias else []
        )
        device = DiscoveredDevice(
            endpoint=url, xaddrs=[url], scopes=scopes, remote_address=host
        )
        key = self.add_discovered_device(device)
        self._remember_manual_device(url, host, alias)
        if username:
            store_id = self.credential_store.device_profile_id(key)
            cred = Credential(
                profile_id=store_id,
                label="当前设备专用账号",
                username=username,
                password=password,
                remember=True,
            )
            self.session_credentials[store_id] = cred
            try:
                self.credential_store.save(cred)
                self.credential_store.bind_device(key, store_id)
            except CredentialStoreError as exc:
                self.log(f"专用凭据仅在本次会话生效：{exc}", level="WARN", category="auth")
            self.credential_target_list.set_device_custom(key, True)
            self.query_device(key)
        self.device_list.select_key(key)
        self.show_toast(f"已添加摄像头：{host}", "success")

    # ---------- Persistence (manual devices & last preview wall) ----------
    _MANUAL_DEVICES_KEY = "devices/manual"
    _LAST_WALL_KEY = "preview/last_wall"

    def _load_json_setting(self, key: str) -> list[dict[str, object]]:
        raw = self.credential_store.settings.value(key, "")
        if not raw:
            return []
        try:
            data = json.loads(str(raw))
        except (TypeError, ValueError):
            return []
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    def _save_json_setting(self, key: str, value: list[dict[str, object]]) -> None:
        self.credential_store.settings.setValue(key, json.dumps(value, ensure_ascii=False))
        self.credential_store.settings.sync()

    def _remember_manual_device(self, url: str, host: str, alias: str) -> None:
        entries = [
            entry
            for entry in self._load_json_setting(self._MANUAL_DEVICES_KEY)
            if entry.get("url") != url
        ]
        entries.append({"url": url, "host": host, "alias": alias})
        self._save_json_setting(self._MANUAL_DEVICES_KEY, entries[-64:])

    def _forget_manual_device(self, url: str) -> None:
        entries = self._load_json_setting(self._MANUAL_DEVICES_KEY)
        kept = [entry for entry in entries if entry.get("url") != url]
        if len(kept) != len(entries):
            self._save_json_setting(self._MANUAL_DEVICES_KEY, kept)

    def restore_manual_devices(self) -> int:
        restored = 0
        for entry in self._load_json_setting(self._MANUAL_DEVICES_KEY):
            url = str(entry.get("url") or "")
            host = str(entry.get("host") or "")
            if not url or not host:
                continue
            alias = str(entry.get("alias") or "")
            scopes = (
                [f"onvif://www.onvif.org/name/{alias.replace(' ', '%20')}"] if alias else []
            )
            self.add_discovered_device(
                DiscoveredDevice(endpoint=url, xaddrs=[url], scopes=scopes, remote_address=host)
            )
            restored += 1
        return restored

    def save_wall_layout(self) -> None:
        layout = self.video_wall.saved_layout()
        taken = {str(item["key"]) for item in layout}
        for key, (index, token) in self._pending_wall_restore.items():
            if key not in taken:  # keep tiles whose camera hasn't come back yet
                layout.append({"index": index, "key": key, "token": token})
        self._save_json_setting(self._LAST_WALL_KEY, layout[:9])

    def load_wall_layout(self) -> int:
        self._pending_wall_restore.clear()
        for entry in self._load_json_setting(self._LAST_WALL_KEY):
            key = str(entry.get("key") or "")
            if not key:
                continue
            try:
                index = int(entry.get("index", 0))  # type: ignore[arg-type]
            except (TypeError, ValueError):
                index = 0
            self._pending_wall_restore[key] = (index, str(entry.get("token") or ""))
        for key in list(self._pending_wall_restore):
            if key in self.details:
                self._restore_wall_device(key)
        return len(self._pending_wall_restore)

    def _restore_wall_device(self, key: str) -> None:
        pending = self._pending_wall_restore.pop(key, None)
        details = self.details.get(key)
        if pending is None or details is None:
            return
        if any(t.device_key == key and t.details for t in self.video_wall.tiles):
            return
        index, token = pending
        target = None
        if 0 <= index < self.video_wall.mode and self.video_wall.focused_tile is None:
            candidate = self.video_wall.tiles[index]
            if candidate.details is None:
                target = candidate
        credential = self.credentials_for_device(key)
        if self.video_wall.add_device(
            key,
            details,
            credential.username,
            credential.password,
            preferred_token=token,
            target=target,
        ):
            self.stop_all_button.setEnabled(True)
            self.log(
                f"已恢复上次预览：{details.discovery.host}", level="INFO", category="preview"
            )

    def start_background_services(self) -> None:
        """Startup work that touches the network; called by the app entry point
        (not by the constructor, so tests and demos stay offline)."""
        restored = self.restore_manual_devices()
        if restored:
            self.log(f"已恢复 {restored} 台手动添加的设备", level="INFO", category="discovery")
        if self.load_wall_layout():
            self.log("将在设备就绪后自动恢复上次的预览布局", level="INFO", category="preview")
        default = self.session_credentials.get(DEFAULT_PROFILE)
        if default and default.username:
            QTimer.singleShot(350, self.start_scan)

    # ---------- Device removal ----------
    def remove_device(self, key: str) -> None:
        device = self.devices.get(key)
        if device is None:
            return
        self._cancel_query(key)
        self._pending_preview.discard(key)
        self._pending_wall_restore.pop(key, None)
        self._drop_ptz_worker(key)
        self.video_wall.clear_device(key)
        self.devices.pop(key, None)
        self.details.pop(key, None)
        for svc_key in [k for k, v in self._service_index.items() if v == key]:
            self._service_index.pop(svc_key, None)
        self.device_list.remove_device(key)
        combo_idx = self.preview_device_combo.findData(key)
        if combo_idx >= 0:
            self.preview_device_combo.removeItem(combo_idx)
        self.credential_target_list.remove_device(key)
        self._forget_manual_device(key)
        if self.device_inspector.device_key == key or not self.device_list.selected_key():
            selected = self.device_list.selected_key()
            if selected:
                self.show_device_details(selected)
            else:
                self.device_inspector.clear_device()
        self.log(f"已从列表移除设备：{device.host}", level="INFO", category="discovery")
        self.show_toast(f"已移除 {device.host}，重新扫描可再次发现", "info")
        self._update_summary()

    MAX_CONCURRENT_QUERIES = 4

    def query_device(self, key: str, credential: Credential | None = None) -> None:
        """Queue an ONVIF read; at most MAX_CONCURRENT_QUERIES run at once."""
        if self._closing or not key or key not in self.devices:
            return
        running = self._query_threads.get(key)
        if running and running.isRunning():
            return
        for index, (queued_key, _cred) in enumerate(self._query_queue):
            if queued_key == key:
                if credential is not None:
                    self._query_queue[index] = (key, credential)
                return
        self._query_queue.append((key, credential))
        card = self.device_list.cards.get(key)
        if card:
            if len(self._query_threads) >= self.MAX_CONCURRENT_QUERIES:
                card.set_status("排队等待读取…", working=True)
            else:
                card.set_status("正在认证并读取…", working=True)
        self._pump_query_queue()

    def _pump_query_queue(self) -> None:
        deferred: list[tuple[str, Credential | None]] = []
        while (
            not self._closing
            and self._query_queue
            and len(self._query_threads) < self.MAX_CONCURRENT_QUERIES
        ):
            key, explicit = self._query_queue.popleft()
            device = self.devices.get(key)
            if device is None:
                continue
            if key in self._query_threads:
                # Previous worker is finishing; retry once it is cleaned up.
                deferred.append((key, explicit))
                continue
            credential = explicit or self.credentials_for_device(key)
            card = self.device_list.cards.get(key)
            if card:
                card.set_status(
                    "正在测试连接…" if explicit else "正在认证并读取…", working=True
                )
            worker = DeviceQueryThread(
                device, credential.username, credential.password, self
            )
            self._query_threads[key] = worker
            worker.query_complete.connect(self._on_query_complete)
            worker.query_error.connect(self._on_query_error)
            worker.finished.connect(lambda k=key, w=worker: self._cleanup_query(k, w))
            worker.start()
            self.log(f"读取设备：{device.host}", level="INFO", category="discovery")
        self._query_queue.extendleft(reversed(deferred))

    def _cleanup_query(self, key: str, worker: DeviceQueryThread | None = None) -> None:
        current = self._query_threads.get(key)
        if worker is None or current is worker:
            self._query_threads.pop(key, None)
        if worker is not None:
            worker.deleteLater()
        elif current is not None:
            current.deleteLater()
        self._pump_query_queue()

    def _cancel_query(self, key: str) -> None:
        self._query_queue = deque(
            item for item in self._query_queue if item[0] != key
        )
        worker = self._query_threads.get(key)
        if worker is not None:
            worker.stop()
            for signal in (worker.query_complete, worker.query_error):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass

    def _resolve_device_key(self, device: DiscoveredDevice) -> str | None:
        raw_key = device.endpoint or device.device_service_url
        if raw_key in self.devices:
            return raw_key
        key = self._service_index.get(device.service_key)
        return key if key in self.devices else None

    def _on_query_complete(self, details: DeviceDetails) -> None:
        key = self._resolve_device_key(details.discovery)
        if key is None:
            return  # device was removed while the read was in flight
        self.details[key] = details
        card = self.device_list.cards.get(key)
        if card:
            card.set_details(details)
        self.device_list.apply_filters()
        self.log(
            f"读取成功：{details.discovery.host}（{details.media_protocol}，{len(details.streams)} 路码流）",
            level="OK",
            category="discovery",
        )
        if self.device_list.selected_key() == key:
            self.show_device_details(key)
        self._update_summary()
        if key in self._pending_preview:
            self._pending_preview.discard(key)
            self.add_device_to_wall(key)
        elif key in self._pending_wall_restore:
            self._restore_wall_device(key)

    def _on_query_error(self, device: DiscoveredDevice, message: str) -> None:
        key = self._resolve_device_key(device)
        if key is None:
            return
        card = self.device_list.cards.get(key)
        if card:
            card.set_status("读取失败", error=True)
        self.device_list.apply_filters()
        self.log(
            f"读取失败：{device.host}：{message}", level="ERR", category="discovery"
        )
        self.statusBar().showMessage(f"读取失败：{message}")
        self._update_summary()
        is_auth = "认证" in message or "401" in message
        if key in self._pending_preview:
            self._pending_preview.discard(key)
            if is_auth:
                self.show_toast(
                    f"{device.host} 认证失败，无法加入预览。请在「凭据管理」中为它设置专用账号",
                    "error",
                )
            else:
                self.show_toast(f"{device.host} 读取失败，暂时无法加入预览", "error")
        elif is_auth and self.device_list.selected_key() == key:
            self.show_toast(
                f"{device.host} 认证失败：可在「凭据管理」为该设备单独设置账号", "warning"
            )

    def show_device_details(self, key: str) -> None:
        device = self.devices.get(key)
        if device:
            credential = self.credentials_for_device(key)
            self.device_inspector.set_credentials(
                credential.username, credential.password
            )
            self.device_inspector.set_device(key, device, self.details.get(key))

    # ---------- Preview Wall ----------
    def _add_preview_combo_device(self) -> None:
        self.add_device_to_wall(str(self.preview_device_combo.currentData() or ""))

    def add_device_to_wall(self, key: str) -> None:
        if not key:
            self.show_toast("请先选择一台摄像头设备", "warning")
            return
        details = self.details.get(key)
        if not details:
            self._pending_preview.add(key)
            self.query_device(key)
            self.show_toast("正在读取设备信息，完成后将自动加入预览…", "info")
            return
        credential = self.credentials_for_device(key)
        if not self.video_wall.add_device(
            key, details, credential.username, credential.password
        ):
            QMessageBox.information(
                self,
                "分屏已满",
                "当前分屏没有空位。请关闭一个画面或切换到更多分屏。",
            )
            return
        self.stop_all_button.setEnabled(True)
        self.log(
            f"加入预览：{details.discovery.host}", level="INFO", category="preview"
        )
        self._activate_nav(1)

    def add_stream_to_wall(self, stream: StreamProfile) -> None:
        key = self.device_inspector.device_key
        details = self.details.get(key)
        if not details:
            return
        credential = self.credentials_for_device(key)
        if not self.video_wall.add_device(
            key,
            details,
            credential.username,
            credential.password,
            preferred_token=stream.token,
        ):
            QMessageBox.information(self, "分屏已满", "请先释放一个预览画面。")
            return
        self.stop_all_button.setEnabled(True)
        self._activate_nav(1)

    def fill_preview_wall(self) -> None:
        added = self.video_wall.fill_available_devices(
            self.devices, self.details, self.credentials_for_device
        )
        if added > 0:
            self.stop_all_button.setEnabled(True)
            self.show_toast(f"已自动填入 {added} 台设备", "success")
            self.log(f"一键填入预览墙：{added} 台设备", level="OK", category="preview")
        else:
            self.show_toast("没有可填入的新设备，或当前分屏已满", "info")

    def reconnect_failed_tiles(self) -> None:
        count = self.video_wall.reconnect_failed()
        if count > 0:
            self.show_toast(f"正在重试 {count} 个异常画面…", "info")
        else:
            self.show_toast("当前没有异常预览画面", "info")

    def _device_dropped(self, key: str, tile: VideoTile) -> None:
        details = self.details.get(key)
        if not details:
            self._pending_preview.add(key)
            self.query_device(key)
            return
        credential = self.credentials_for_device(key)
        self.video_wall.add_device(
            key,
            details,
            credential.username,
            credential.password,
            target=tile,
        )
        self.stop_all_button.setEnabled(True)

    def set_grid_mode(self, count: int) -> None:
        self.video_wall.set_mode(count)
        self.credential_store.settings.setValue("preview/grid_mode", count)
        self.credential_store.settings.sync()
        self.log(f"切换为 {count} 画面布局", level="INFO", category="preview")

    def stop_all_previews(self, *, confirm: bool = True) -> None:
        assigned = self.video_wall.assigned_count()
        if confirm and assigned >= 2:
            answer = QMessageBox.question(
                self,
                "停止全部预览",
                f"将关闭当前 {assigned} 个预览画面，确定继续吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._pending_wall_restore.clear()
        self.video_wall.stop_all()
        self.stop_all_button.setEnabled(False)
        self.log("已停止全部预览", level="INFO", category="preview")
        self.show_toast("已停止全部预览画面", "info")

    def _on_wall_status_changed(
        self, active: int, failed: int, visible: int
    ) -> None:
        self.wall_status_chip.setText(f"{active} / {visible} 画面运行中")
        self.reconnect_failed_button.setEnabled(failed > 0)
        has_any = any(tile.details is not None for tile in self.video_wall.tiles)
        self.stop_all_button.setEnabled(has_any)
        self._update_sidebar_badges(active_streams=active)

    # ---------- Unified Two-Column Credentials ----------
    def _on_credential_target_selected(self, target_key: str) -> None:
        if target_key == DEFAULT_PROFILE or target_key not in self.devices:
            self.credentials_panel.set_context(DEFAULT_PROFILE, None, False)
            default = self.session_credentials.get(DEFAULT_PROFILE)
            if default is None:
                default = self.credential_store.load(DEFAULT_PROFILE)
                self.session_credentials[DEFAULT_PROFILE] = default
            self.credentials_panel.set_credential(default)
            return

        device = self.devices[target_key]
        has_custom = self.credential_store.has_custom_binding(target_key)
        self.credentials_panel.set_context(target_key, device, has_custom)
        store_id = self.credential_store.device_profile_id(target_key)
        if has_custom:
            cred = self.session_credentials.get(store_id)
            if cred is None:
                cred = self.credential_store.load(store_id)
                self.session_credentials[store_id] = cred
        else:
            default = self.session_credentials.get(DEFAULT_PROFILE) or self.credential_store.load(
                DEFAULT_PROFILE
            )
            cred = self.session_credentials.get(store_id) or Credential(
                profile_id=store_id,
                label="当前设备专用账号",
                username=default.username,
                password=default.password,
                remember=default.remember,
            )
        self.credentials_panel.set_credential(cred)

    def _ui_profile_to_store_id(self, ui_profile_id: str) -> str:
        if ui_profile_id.startswith("device:"):
            key = ui_profile_id.removeprefix("device:")
            return self.credential_store.device_profile_id(key)
        return DEFAULT_PROFILE

    def _cache_current_credentials(self, _value: object = None) -> None:
        ui_profile_id = self.credentials_panel.current_profile_id()
        store_id = self._ui_profile_to_store_id(ui_profile_id)
        if store_id == DEFAULT_PROFILE:
            self.session_credentials[store_id] = self.credentials_panel.current_credential(
                store_id
            )
        inspector_key = self.device_inspector.device_key
        if inspector_key:
            credential = self.credentials_for_device(inspector_key)
            self.device_inspector.set_credentials(
                credential.username, credential.password
            )

    def save_current_credentials(self) -> None:
        ui_profile_id = self.credentials_panel.current_profile_id()
        store_id = self._ui_profile_to_store_id(ui_profile_id)
        credential = self.credentials_panel.current_credential(store_id)
        try:
            self.credential_store.save(credential)
        except CredentialStoreError as exc:
            QMessageBox.warning(self, "凭据未保存", str(exc))
            return
        self.session_credentials[store_id] = credential
        key = self.credentials_panel.device_key
        self._drop_ptz_worker(key or None)
        self._bind_ptz_to_tile(self.video_wall.active_tile)
        if key:
            self.credential_store.bind_device(key, store_id)
            self.credential_target_list.set_device_custom(key, True)
            self.credentials_panel.set_context(key, self.devices.get(key), True)
            resolved = self.credentials_for_device(key)
            self.video_wall.update_credentials(
                key, resolved.username, resolved.password, restart_if_failed=True
            )
            if self.device_inspector.device_key == key:
                self.device_inspector.set_credentials(
                    resolved.username, resolved.password
                )
            self.log(
                f"已保存设备专用凭据：{self.devices[key].host}",
                level="OK",
                category="auth",
            )
            retried = self._requery_unread_devices([key])
            self.show_toast(
                "设备专用凭据已安全保存" + ("，正在重新读取设备" if retried else ""),
                "success",
            )
        else:
            for dev_key in self.devices:
                if not self.credential_store.has_custom_binding(dev_key):
                    self.video_wall.update_credentials(
                        dev_key,
                        credential.username,
                        credential.password,
                        restart_if_failed=True,
                    )
            inspector_key = self.device_inspector.device_key
            if inspector_key:
                resolved = self.credentials_for_device(inspector_key)
                self.device_inspector.set_credentials(
                    resolved.username, resolved.password
                )
            self.log("已安全保存全局默认凭据", level="OK", category="auth")
            retried = self._requery_unread_devices(
                key
                for key in self.devices
                if not self.credential_store.has_custom_binding(key)
            )
            suffix = f"，正在重新读取 {retried} 台未就绪设备" if retried else ""
            self.show_toast(f"全局默认凭据已保存到系统钥匙串{suffix}", "success")

    def _requery_unread_devices(self, keys: object) -> int:
        """Re-read devices that failed or were never read; returns the count."""
        count = 0
        for key in list(keys):  # type: ignore[call-overload]
            card = self.device_list.cards.get(key)
            failed = card is not None and card.has_error()
            if key not in self.details or failed:
                self.query_device(key)
                count += 1
        return count

    def reset_current_credentials(self) -> None:
        key = self.credentials_panel.device_key
        if not key:
            return
        store_id = self.credential_store.device_profile_id(key)
        self.credential_store.clear_device_credential(key)
        self.session_credentials.pop(store_id, None)
        self.credential_target_list.set_device_custom(key, False)
        self._drop_ptz_worker(key)
        self._bind_ptz_to_tile(self.video_wall.active_tile)
        self._on_credential_target_selected(key)
        resolved = self.credentials_for_device(key)
        self.video_wall.update_credentials(
            key, resolved.username, resolved.password, restart_if_failed=True
        )
        self._requery_unread_devices([key])
        if self.device_inspector.device_key == key:
            self.device_inspector.set_credentials(
                resolved.username, resolved.password
            )
        self.log(
            f"已恢复设备使用默认账号：{self.devices[key].host}",
            level="OK",
            category="auth",
        )
        self.show_toast("已恢复使用全局默认账号", "success")

    def credentials_for_device(self, key: str) -> Credential:
        store_id = self.credential_store.profile_for_device(key)
        credential = self.session_credentials.get(store_id)
        if credential is None:
            credential = self.credential_store.load(store_id)
            self.session_credentials[store_id] = credential
        if store_id == DEFAULT_PROFILE:
            return self.session_credentials.get(DEFAULT_PROFILE, credential)
        return credential

    def test_current_connection(self) -> None:
        key = self.credentials_panel.device_key
        if not key:
            self.show_toast("请先从左侧选择一台摄像头", "warning")
            return
        store_id = self.credential_store.device_profile_id(key)
        temp_cred = self.credentials_panel.current_credential(store_id)
        if not self.credential_store.has_custom_binding(key) and temp_cred.username:
            self.session_credentials[store_id] = temp_cred
        device = self.devices.get(key)
        if device is None:
            return
        running = self._query_threads.get(key)
        if running and running.isRunning():
            self.show_toast(f"{device.host} 正在读取中，请稍候再测试", "info")
            return
        self.query_device(key, credential=temp_cred)
        self.show_toast(f"正在使用当前输入凭据测试 {device.host}…", "info")

    # ---------- Copy & Summary ----------
    def copy_device(self, key: str) -> None:
        details = self.details.get(key)
        if details:
            credential = self.credentials_for_device(key)
            copy_text(
                device_text(details, credential.username, credential.password)
            )
            self.show_toast("设备及码流信息已复制（RTSP URL 含凭据）", "success")
            return
        device = self.devices.get(key)
        if device:
            copy_text(
                f"设备名称: {device.display_name}\n"
                f"IP 地址: {device.host}\n"
                f"设备服务: {device.device_service_url}"
            )
            self.show_toast("设备基础信息已复制", "success")

    def copy_selected_context(self) -> None:
        focused = self.focusWidget()
        if isinstance(focused, (QLineEdit, QTextEdit)):
            focused.copy()
            return
        key = self.device_list.selected_key()
        if key:
            self.copy_device(key)

    def _update_sidebar_badges(self, *, active_streams: int | None = None) -> None:
        device_count = len(self.devices)
        self.sidebar.set_badge(
            0, str(device_count) if device_count else "", "neutral"
        )
        if active_streams is None:
            active_streams = sum(
                1 for tile in self.video_wall.visible_tiles() if tile.is_active()
            )
        self.sidebar.set_badge(
            1, str(active_streams) if active_streams else "", "active"
        )
        alert_count = self._alert_count
        self.sidebar.set_badge(3, str(alert_count) if alert_count else "", "error")

    def _update_summary(self) -> None:
        device_count = len(self.devices)
        read_count = len(self.details)
        stream_count = sum(len(details.streams) for details in self.details.values())
        self.device_chip.setText(f"{device_count} 台设备")
        self.stream_chip.setText(f"{stream_count} 路码流")
        self.device_title.setText(f"已发现设备 ({device_count})")
        if self._scan_thread and self._scan_thread.isRunning():
            self._set_online_chip("扫描中…", "working")
        elif not device_count:
            self._set_online_chip("等待扫描", "idle")
        elif read_count == device_count:
            self._set_online_chip("全部已读取", "online")
        else:
            self._set_online_chip(f"{read_count}/{device_count} 已读取", "working")
        self._update_sidebar_badges()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self._query_queue.clear()
        self._set_ptz_key_filter(False)
        self.ptz_panel.unbind("正在关闭")
        self._drop_ptz_worker()
        self.credential_store.settings.setValue("window/geometry", self.saveGeometry())
        self.save_wall_layout()
        self.credential_store.settings.sync()
        if self._scan_thread and self._scan_thread.isRunning():
            self._scan_thread.stop()
            self._scan_thread.wait(1200)
        for worker in list(self._query_threads.values()):
            worker.stop()
            for signal_name in ("query_complete", "query_error"):
                sig = getattr(worker, signal_name, None)
                if sig is not None:
                    try:
                        sig.disconnect()
                    except RuntimeError:
                        pass
        for worker in list(self._query_threads.values()):
            if worker.isRunning():
                worker.wait(1800)
        self.video_wall.shutdown()
        event.accept()
