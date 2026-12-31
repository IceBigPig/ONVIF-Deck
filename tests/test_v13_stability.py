from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from onvif_scanner import ui as ui_module
from onvif_scanner.credentials import DEFAULT_PROFILE, Credential, CredentialStore
from onvif_scanner.dashboard import VideoTile
from onvif_scanner.models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    StreamProfile,
)
from onvif_scanner.preview import _humanize_ffmpeg_error, _redact_userinfo
from onvif_scanner.ui import MainWindow


class _MemoryVault:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.values.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.values[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.values.pop((service, username), None)


class _Signal:
    def __init__(self) -> None:
        self.slots: list[object] = []

    def connect(self, slot: object) -> None:
        self.slots.append(slot)

    def disconnect(self) -> None:
        self.slots.clear()


class _FakeQueryThread:
    """Stands in for DeviceQueryThread so no ONVIF traffic is generated."""

    instances: list[_FakeQueryThread] = []

    def __init__(self, device: DiscoveredDevice, username: str, password: str, _parent: object) -> None:
        self.device = device
        self.username = username
        self.password = password
        self.query_complete = _Signal()
        self.query_error = _Signal()
        self.finished = _Signal()
        self.running = False
        self.stopped = False
        _FakeQueryThread.instances.append(self)

    def start(self) -> None:
        self.running = True

    def isRunning(self) -> bool:  # noqa: N802 - mirrors Qt API
        return self.running

    def stop(self) -> None:
        self.stopped = True

    def deleteLater(self) -> None:  # noqa: N802 - mirrors Qt API
        pass


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _window(tmp_path: Path, name: str) -> MainWindow:
    settings = QSettings(str(tmp_path / f"{name}.ini"), QSettings.Format.IniFormat)
    window = MainWindow(CredentialStore(settings, _MemoryVault()))
    window.session_credentials[DEFAULT_PROFILE] = Credential(username="admin", password="pw")
    return window


def _device(host: str) -> DiscoveredDevice:
    return DiscoveredDevice(
        endpoint=f"urn:uuid:cam-{host}",
        xaddrs=[f"http://{host}/onvif/device_service"],
        scopes=[f"onvif://www.onvif.org/name/Cam%20{host}"],
        remote_address=host,
    )


def _details(device: DiscoveredDevice) -> DeviceDetails:
    host = device.host
    return DeviceDetails(
        discovery=device,
        information=DeviceInformation("Acme", "IPC", "1.0", "S", "H"),
        streams=[
            StreamProfile("main", "Main", "src", width=1920, height=1080,
                          rtsp_uri=f"rtsp://{host}/main", stream_role="主码流"),
            StreamProfile("sub", "Sub", "src", width=640, height=360,
                          rtsp_uri=f"rtsp://{host}/sub", stream_role="子码流"),
        ],
        media_service_url=f"http://{host}/onvif/media",
        media_protocol="Media1",
    )


def test_device_queries_are_bounded_and_queued(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FakeQueryThread.instances.clear()
    monkeypatch.setattr(ui_module, "DeviceQueryThread", _FakeQueryThread)
    window = _window(tmp_path, "queue")
    hosts = [f"192.0.2.{50 + i}" for i in range(7)]
    keys = [window.add_discovered_device(_device(host)) for host in hosts]

    limit = MainWindow.MAX_CONCURRENT_QUERIES
    assert len(window._query_threads) == limit
    assert len(window._query_queue) == len(hosts) - limit
    # Re-requesting a queued device must not duplicate it.
    window.query_device(keys[-1])
    assert len(window._query_queue) == len(hosts) - limit

    first = window._query_threads[keys[0]]
    first.running = False
    window._cleanup_query(keys[0], first)  # type: ignore[arg-type]
    assert len(window._query_threads) == limit
    assert len(window._query_queue) == len(hosts) - limit - 1

    # Removing a device cancels its in-flight read and drops it from the queue.
    window.remove_device(keys[1])
    assert window._query_threads[keys[1]].stopped  # type: ignore[attr-defined]
    window.remove_device(keys[-1])
    assert all(key != keys[-1] for key, _ in window._query_queue)
    window._closing = True
    window._query_threads.clear()
    window.close()


def test_user_pause_survives_layout_changes(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[int] = []
    monkeypatch.setattr(VideoTile, "start", lambda self: started.append(self.index))
    window = _window(tmp_path, "pause")
    wall = window.video_wall
    a, b = _device("192.0.2.60"), _device("192.0.2.61")
    wall.add_device(a.endpoint, _details(a), "admin", "pw")
    wall.add_device(b.endpoint, _details(b), "admin", "pw")
    tile_a, tile_b = wall.tiles[0], wall.tiles[1]

    tile_a.toggle_pause()  # explicit user pause
    assert tile_a._paused and tile_a._user_paused

    wall.set_mode(1)  # hides tile_b -> automatic pause
    assert tile_b._paused and not tile_b._user_paused
    wall.set_mode(4)
    assert tile_a._paused, "user pause must not be undone by a layout change"
    assert not tile_b._paused, "automatic pause should be lifted when visible again"

    wall.toggle_focus(tile_b)
    wall.exit_focus()
    assert tile_a._paused
    window.close()


def test_remove_device_cleans_every_view(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(VideoTile, "start", lambda self: None)
    window = _window(tmp_path, "remove")
    window.query_device = lambda *_a, **_k: None  # type: ignore[method-assign]
    device = _device("192.0.2.70")
    key = window.add_discovered_device(device)
    window.details[key] = _details(device)
    window.add_device_to_wall(key)
    assert window.video_wall.assigned_count() == 1

    window.remove_device(key)
    assert key not in window.devices and key not in window.details
    assert window.video_wall.assigned_count() == 0
    assert key not in window.device_list.cards
    assert window.preview_device_combo.findData(key) < 0
    assert key not in window.credential_target_list.rows
    assert window.device_inspector.device_key == ""
    assert not window._service_index
    window.close()


def test_manual_devices_and_wall_layout_persist(
    qt_app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(VideoTile, "start", lambda self: None)
    settings_path = tmp_path / "persist.ini"

    def make() -> MainWindow:
        settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
        win = MainWindow(CredentialStore(settings, _MemoryVault()))
        win.query_device = lambda *_a, **_k: None  # type: ignore[method-assign]
        return win

    first = make()
    url = "http://192.0.2.80/onvif/device_service"
    first._remember_manual_device(url, "192.0.2.80", "Lobby")
    cam = _device("192.0.2.81")
    cam_key = first.add_discovered_device(cam)
    first.details[cam_key] = _details(cam)
    first.video_wall.add_device(
        cam_key, first.details[cam_key], "admin", "pw",
        preferred_token="main", target=first.video_wall.tiles[2],
    )
    first.close()  # closeEvent persists the wall layout

    second = make()
    assert second.restore_manual_devices() == 1
    assert url in second.devices
    assert second.devices[url].display_name == "Lobby"

    assert second.load_wall_layout() == 1  # camera not read yet -> pending
    cam_key2 = second.add_discovered_device(cam)
    second._on_query_complete(_details(cam))
    tile = second.video_wall.tiles[2]
    assert tile.device_key == cam_key2
    assert tile.current_stream() is not None
    assert tile.current_stream().token == "main"  # type: ignore[union-attr]
    assert not second._pending_wall_restore

    second.remove_device(url)
    second.close()
    third = make()
    assert third.restore_manual_devices() == 0
    third.close()


def test_log_view_appends_incrementally_and_counts_alerts(
    qt_app: QApplication, tmp_path: Path
) -> None:
    window = _window(tmp_path, "logs")
    window.clear_logs()
    for i in range(30):
        window.log(f"line-{i}", level="INFO", category="discovery")
    window.log("camera offline", level="WARN", category="preview")
    assert window._alert_count == 1
    assert window.log_edit.document().blockCount() == 31
    assert window.log_count.text() == "31 条"

    window.log_search_edit.setText("line-2")
    window._log_search_timer.timeout.emit()
    text = window.log_edit.toPlainText()
    assert "line-2" in text and "line-29" in text and "line-3\n" not in text
    assert window.log_count.text().endswith("/ 31 条")
    window.close()


def test_ffmpeg_errors_are_redacted_and_humanized() -> None:
    raw = "[rtsp @ 0x1] method DESCRIBE failed: 401 Unauthorized rtsp://admin:p%40ss@192.0.2.9/live"
    redacted = _redact_userinfo(raw)
    assert "p%40ss" not in redacted
    assert "rtsp://admin:***@192.0.2.9/live" in redacted
    assert "认证失败" in _humanize_ffmpeg_error(raw)
    assert "拒绝" in _humanize_ffmpeg_error("Connection refused")
    assert _humanize_ffmpeg_error("weird") == ""
