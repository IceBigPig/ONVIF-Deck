from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPointF, QSettings, Qt, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from onvif_scanner.credentials import CredentialStore
from onvif_scanner.models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    PtzPreset,
    StreamProfile,
)
from onvif_scanner.ptz_panel import PtzPad, PtzPanel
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


class FakePtzWorker(QObject):
    presets_ready = Signal(list)
    command_failed = Signal(str)
    command_ok = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[object, ...]] = []
        self.shut_down = False

    def move(self, profile: str, pan: float, tilt: float, zoom: float) -> None:
        self.calls.append(("move", profile, pan, tilt, zoom))

    def stop(self, profile: str) -> None:
        self.calls.append(("stop", profile))

    def focus(self, source: str, speed: float) -> None:
        self.calls.append(("focus", source, speed))

    def focus_stop(self, source: str) -> None:
        self.calls.append(("focus_stop", source))

    def refresh_presets(self, profile: str) -> None:
        self.calls.append(("refresh", profile))
        self.presets_ready.emit([PtzPreset("1", "Gate"), PtzPreset("2", "")])

    def goto_preset(self, profile: str, token: str) -> None:
        self.calls.append(("goto", profile, token))

    def set_preset(self, profile: str, name: str) -> None:
        self.calls.append(("set", profile, name))

    def remove_preset(self, profile: str, token: str) -> None:
        self.calls.append(("remove", profile, token))

    def goto_home(self, profile: str) -> None:
        self.calls.append(("home", profile))

    def shutdown(self, timeout: float = 1.5) -> None:
        self.shut_down = True


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _details(host: str, *, ptz: bool) -> tuple[str, DeviceDetails]:
    key = f"urn:uuid:{host}"
    device = DiscoveredDevice(
        endpoint=key,
        xaddrs=[f"http://{host}/onvif/device_service"],
        remote_address=host,
    )
    streams = [
        StreamProfile(
            token="main",
            profile_name="Main",
            source_token="vs0",
            rtsp_uri=f"rtsp://{host}/main",
            stream_role="主码流",
            ptz_config_token="ptzcfg" if ptz else "",
        ),
        StreamProfile(
            token="sub",
            profile_name="Sub",
            source_token="vs0",
            rtsp_uri=f"rtsp://{host}/sub",
            stream_role="子码流",
            ptz_config_token="ptzcfg" if ptz else "",
        ),
    ]
    details = DeviceDetails(
        discovery=device,
        information=DeviceInformation(manufacturer="Demo", model="PTZ" if ptz else "Fixed"),
        streams=streams,
        media_service_url=f"http://{host}/onvif/media",
        media_protocol="Media1",
        ptz_service_url=f"http://{host}/onvif/ptz" if ptz else "",
        imaging_service_url=f"http://{host}/onvif/imaging" if ptz else "",
    )
    return key, details


def test_pad_hit_test_maps_sectors_to_vectors(qt_app: QApplication) -> None:
    pad = PtzPad()
    centre = QPointF(pad.width() / 2, pad.height() / 2)
    assert pad.hit_test(centre) == -1
    assert pad.hit_test(QPointF(centre.x() + 70, centre.y())) == 0  # right
    assert PtzPad.vector_for(0) == (1.0, 0.0)
    up = pad.hit_test(QPointF(centre.x(), centre.y() - 70))
    assert PtzPad.vector_for(up) == (0.0, 1.0)
    down_left = pad.hit_test(QPointF(centre.x() - 50, centre.y() + 50))
    assert PtzPad.vector_for(down_left) == (-1.0, -1.0)
    assert pad.hit_test(QPointF(0, 0)) is None


def test_panel_press_release_sends_move_then_stop(qt_app: QApplication) -> None:
    panel = PtzPanel()
    worker = FakePtzWorker()
    assert not panel.controls.isEnabled()
    panel.bind(title="T", worker=worker, profile_token="main", source_token="vs0", supports_focus=True)
    assert panel.controls.isEnabled()
    assert worker.calls[0] == ("refresh", "main")
    assert panel.preset_list.count() == 2
    assert panel.preset_list.item(1).text() == "2"  # empty name falls back to token

    panel.speed_slider.setValue(10)
    panel.pad.direction_pressed.emit(-1.0, 0.0)
    panel.pad.direction_released.emit()
    assert worker.calls[-2] == ("move", "main", -1.0, 0.0, 0.0)
    assert worker.calls[-1] == ("stop", "main")

    panel.speed_slider.setValue(5)
    panel.zoom_in_button.pressed.emit()
    panel.zoom_in_button.released.emit()
    assert worker.calls[-2] == ("move", "main", 0.0, 0.0, 0.5)
    assert worker.calls[-1] == ("stop", "main")

    panel.focus_far_button.pressed.emit()
    panel.focus_far_button.released.emit()
    assert worker.calls[-2] == ("focus", "vs0", 0.5)
    assert worker.calls[-1] == ("focus_stop", "vs0")

    # Release without a prior press must not spam stop commands.
    count = len(worker.calls)
    panel.stop_motion()
    assert len(worker.calls) == count


def test_panel_presets_and_keyboard(qt_app: QApplication) -> None:
    panel = PtzPanel()
    worker = FakePtzWorker()
    panel.bind(title="T", worker=worker, profile_token="main")
    panel.preset_list.setCurrentRow(0)
    panel.goto_selected_preset()
    assert worker.calls[-1] == ("goto", "main", "1")
    panel.remove_selected_preset()
    assert worker.calls[-1] == ("remove", "main", "1")
    panel.preset_name_edit.setText("Dock")
    panel.save_preset()
    assert worker.calls[-1] == ("set", "main", "Dock")

    panel.speed_slider.setValue(10)
    assert panel.handle_key_press(int(Qt.Key.Key_Up))
    assert worker.calls[-1] == ("move", "main", 0.0, 1.0, 0.0)
    assert panel.handle_key_press(int(Qt.Key.Key_Left))
    assert worker.calls[-1] == ("move", "main", -1.0, 1.0, 0.0)
    assert panel.handle_key_release(int(Qt.Key.Key_Up))
    assert worker.calls[-1] == ("move", "main", -1.0, 0.0, 0.0)
    assert panel.handle_key_release(int(Qt.Key.Key_Left))
    assert worker.calls[-1] == ("stop", "main")
    assert not panel.handle_key_release(int(Qt.Key.Key_Left))

    # Focus is disabled without an Imaging service.
    assert not panel.focus_near_button.isEnabled()

    # Unbinding disconnects the worker: late presets no longer reach the list.
    panel.unbind("gone")
    worker.presets_ready.emit([PtzPreset("9", "Late")])
    assert panel.preset_list.count() == 0
    assert not panel.handle_key_press(int(Qt.Key.Key_Up))


def test_main_window_binds_panel_to_active_ptz_tile(qt_app: QApplication, tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "ptz.ini"), QSettings.Format.IniFormat)
    window = MainWindow(CredentialStore(settings, _MemoryVault()))
    created: dict[str, FakePtzWorker] = {}

    def factory(key: str, _details: DeviceDetails, _cred: object) -> FakePtzWorker:
        created[key] = FakePtzWorker()
        return created[key]

    window.ptz_worker_factory = factory
    ptz_key, ptz_details = _details("192.0.2.31", ptz=True)
    fixed_key, fixed_details = _details("192.0.2.32", ptz=False)
    for key, details in ((ptz_key, ptz_details), (fixed_key, fixed_details)):
        window.devices[key] = details.discovery
        window.details[key] = details
        window.device_list.add_device(key, details.discovery).set_details(details)

    image = QImage(64, 36, QImage.Format.Format_RGB32)
    image.fill(0)
    wall = window.video_wall
    wall.tiles[0].set_demo_frame(fixed_key, fixed_details, image)
    wall.tiles[1].set_demo_frame(ptz_key, ptz_details, image, preferred_token="sub")

    # First assigned tile becomes active automatically; it has no PTZ.
    assert wall.active_tile is wall.tiles[0]
    assert not window.ptz_panel.is_bound()
    assert not wall.tiles[0].ptz_button.isVisibleTo(wall.tiles[0])
    assert wall.tiles[1].ptz_button.isVisibleTo(wall.tiles[1])
    assert window.device_list.cards[ptz_key].ptz_badge.isVisibleTo(window.device_list.cards[ptz_key])

    wall.tiles[1].ptz_requested.emit(wall.tiles[1])
    assert wall.active_tile is wall.tiles[1]
    assert wall.tiles[1].property("active") is True
    assert window.ptz_panel.is_bound()
    assert window.ptz_panel.profile_token == "sub"
    assert window.ptz_panel.worker is created[ptz_key]

    # Switching to the fixed camera unbinds but keeps the worker cached.
    wall.set_active_tile(wall.tiles[0])
    assert not window.ptz_panel.is_bound()
    wall.set_active_tile(wall.tiles[1])
    assert window.ptz_panel.worker is created[ptz_key]

    window.remove_device(ptz_key)
    assert created[ptz_key].shut_down
    assert not window.ptz_panel.is_bound()
    window.close()
