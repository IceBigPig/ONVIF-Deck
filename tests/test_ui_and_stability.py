from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
import requests

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from onvif_scanner.client import (
    MEDIA2_NS,
    MEDIA_NS,
    OnvifClient,
    OnvifError,
)
from onvif_scanner.credentials import (
    DEFAULT_PROFILE,
    Credential,
    CredentialStore,
)
from onvif_scanner.models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    StreamProfile,
    normalized_service_key,
)
from onvif_scanner.preview import _should_fallback_to_udp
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


@pytest.fixture(scope="module")
def qt_app() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def _make_dual_lens_details(host: str = "192.0.2.20") -> DeviceDetails:
    device = DiscoveredDevice(
        endpoint=f"urn:uuid:dual-{host}",
        xaddrs=[f"http://{host}/onvif/device_service"],
        scopes=[f"onvif://www.onvif.org/name/Dual%20Cam%20{host}"],
        remote_address=host,
    )
    streams = [
        StreamProfile(
            "ch1-main", "Wide Main", "sensor-wide", width=3840, height=2160,
            frame_rate=25, encoding="H265", rtsp_uri=f"rtsp://{host}/ch1/main",
            channel_label="通道 1 · 广角", stream_role="主码流",
        ),
        StreamProfile(
            "ch1-sub", "Wide Sub", "sensor-wide", width=640, height=360,
            frame_rate=15, encoding="H264", rtsp_uri=f"rtsp://{host}/ch1/sub",
            channel_label="通道 1 · 广角", stream_role="子码流",
        ),
        StreamProfile(
            "ch2-main", "Tele Main", "sensor-tele", width=1920, height=1080,
            frame_rate=25, encoding="H265", rtsp_uri=f"rtsp://{host}/ch2/main",
            channel_label="通道 2 · 长焦", stream_role="主码流",
        ),
        StreamProfile(
            "ch2-sub", "Tele Sub", "sensor-tele", width=640, height=360,
            frame_rate=15, encoding="H264", rtsp_uri=f"rtsp://{host}/ch2/sub",
            channel_label="通道 2 · 长焦", stream_role="子码流",
        ),
    ]
    return DeviceDetails(
        discovery=device,
        information=DeviceInformation("VisionCraft", "VC-Dual", "1.0", "S1", "H1"),
        streams=streams,
        media_service_url=f"http://{host}/onvif/media2",
        media_protocol="Media2",
    )


def _fake_response(
    status_code: int, body: bytes, headers: dict[str, str] | None = None
) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body
    response.headers.update(headers or {})
    return response


def test_normalized_service_key_deduplicates_ports_and_case() -> None:
    assert normalized_service_key("http://192.0.2.10/onvif/device_service") == (
        normalized_service_key("HTTP://192.0.2.10:80/ONVIF/device_service/")
    )
    assert normalized_service_key("https://192.0.2.10:443/onvif/device_service") == (
        normalized_service_key("https://192.0.2.10/onvif/device_service")
    )


def test_ws_security_generates_fresh_nonce_on_401_digest_retry() -> None:
    client = OnvifClient("http://192.0.2.15/onvif/device_service", "admin", "pw")
    envelopes: list[bytes] = []
    calls = 0

    def fake_session_post(
        _url: str, data: bytes, **_kwargs: object
    ) -> requests.Response:
        nonlocal calls
        calls += 1
        envelopes.append(data)
        if calls == 1:
            return _fake_response(
                401,
                b"",
                {"WWW-Authenticate": 'Digest realm="cam", nonce="abc"'},
            )
        return _fake_response(
            200,
            b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body/></s:Envelope>',
        )

    client.session.post = fake_session_post  # type: ignore[method-assign]
    client._post(
        client.device_service_url, "urn:test", "<tds:GetDeviceInformation/>"
    )
    assert len(envelopes) == 2
    root1 = ET.fromstring(envelopes[0])
    root2 = ET.fromstring(envelopes[1])
    nonce1 = next(el.text for el in root1.iter() if el.tag.endswith("Nonce"))
    nonce2 = next(el.text for el in root2.iter() if el.tag.endswith("Nonce"))
    assert nonce1 != nonce2
    assert client._http_auth_mode == "digest"
    client.close()


def test_http_date_clock_skew_fallback_retries_once() -> None:
    client = OnvifClient("http://192.0.2.16/onvif/device_service", "admin", "pw")
    future_time = datetime.now(timezone.utc) + timedelta(minutes=15)
    date_header = format_datetime(future_time, usegmt=True)
    calls = 0

    def fake_session_post(
        _url: str, data: bytes, **_kwargs: object
    ) -> requests.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return _fake_response(401, b"", {"Date": date_header})
        return _fake_response(
            200,
            b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body/></s:Envelope>',
        )

    client.session.post = fake_session_post  # type: ignore[method-assign]
    client._post(
        client.device_service_url, "urn:test", "<tds:GetDeviceInformation/>"
    )
    assert calls == 2
    assert client.clock_offset.total_seconds() > 600
    client.close()


def test_media2_falls_back_to_media1_when_all_uris_fail() -> None:
    client = OnvifClient("http://192.0.2.17/onvif/device_service")
    client.media_namespace = MEDIA2_NS
    client.media_service_url = "http://192.0.2.17/onvif/media2"
    client.media1_fallback_url = "http://192.0.2.17/onvif/media1"

    client.synchronize_clock = lambda: None  # type: ignore[method-assign]
    client.get_device_information = lambda: DeviceInformation("Cam", "M1")  # type: ignore[method-assign]
    client.get_media_service_url = lambda: client.media_service_url  # type: ignore[method-assign]

    def fake_get_profiles(media_url: str | None = None) -> list[StreamProfile]:
        return [StreamProfile("p1", "Main", "src1", width=1920, height=1080)]

    def fake_get_stream_uri(
        _token: str, media_url: str | None = None
    ) -> str:
        if media_url and "media2" in media_url:
            raise OnvifError("Media2 URI unavailable")
        return "rtsp://192.0.2.17/media1/stream"

    client.get_profiles = fake_get_profiles  # type: ignore[method-assign]
    client.get_stream_uri = fake_get_stream_uri  # type: ignore[method-assign]

    details = client.read_details(
        DiscoveredDevice("urn:1", ["http://192.0.2.17/onvif/device_service"])
    )
    assert details.media_protocol == "Media1"
    assert client.media_namespace == MEDIA_NS
    assert details.streams[0].rtsp_uri == "rtsp://192.0.2.17/media1/stream"
    client.close()


def test_udp_fallback_detection() -> None:
    assert _should_fallback_to_udp("method DESCRIBE failed: 461 Unsupported transport")
    assert not _should_fallback_to_udp("401 Unauthorized")


def test_credential_store_clear_device_override(tmp_path: Path) -> None:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    vault = _MemoryVault()
    store = CredentialStore(settings, vault)
    store.save(Credential(username="admin", password="default-password"))
    key = "urn:uuid:cam-clear-test"
    slot = store.device_profile_id(key)
    store.save(Credential(profile_id=slot, username="special", password="secret"))
    store.bind_device(key, slot)
    assert store.has_custom_binding(key)
    assert store.resolve(key).username == "special"

    store.clear_device_credential(key)
    assert not store.has_custom_binding(key)
    assert store.resolve(key).username == "admin"
    assert store.resolve(key).password == "default-password"
    assert (
        "ONVIF Camera Scanner",
        slot,
    ) not in vault.values


def test_channel_preserving_select_role_on_multilens_camera(
    qt_app: QApplication, tmp_path: Path
) -> None:
    settings = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(CredentialStore(settings, _MemoryVault()))
    details = _make_dual_lens_details()
    img = QImage(320, 180, QImage.Format.Format_RGB32)
    img.fill(0xFF102030)

    tile = window.video_wall.tiles[0]
    tile.set_demo_frame("cam-1", details, img, preferred_token="ch2-sub")
    assert tile.current_stream() is not None
    assert tile.current_stream().token == "ch2-sub"  # type: ignore[union-attr]

    changed = tile.select_role("主码流")
    assert changed is True
    assert tile.current_stream().token == "ch2-main"  # type: ignore[union-attr]

    changed_back = tile.select_role("子码流")
    assert changed_back is True
    assert tile.current_stream().token == "ch2-sub"  # type: ignore[union-attr]
    window.close()


def test_deduplication_wall_fill_swap_and_logs(
    qt_app: QApplication, tmp_path: Path
) -> None:
    settings = QSettings(str(tmp_path / "workflow.ini"), QSettings.Format.IniFormat)
    window = MainWindow(CredentialStore(settings, _MemoryVault()))
    window.session_credentials[DEFAULT_PROFILE] = Credential(
        username="admin", password="pw"
    )
    # Prevent real network queries during unit test
    window.query_device = lambda _key: None  # type: ignore[method-assign]

    manual = DiscoveredDevice(
        endpoint="http://192.0.2.30/onvif/device_service",
        xaddrs=["http://192.0.2.30/onvif/device_service"],
        remote_address="192.0.2.30",
    )
    discovered = DiscoveredDevice(
        endpoint="urn:uuid:real-30",
        xaddrs=["HTTP://192.0.2.30:80/onvif/device_service"],
        scopes=["onvif://www.onvif.org/name/Gate%20Cam"],
        remote_address="192.0.2.30",
    )
    key1 = window.add_discovered_device(manual)
    key2 = window.add_discovered_device(discovered)
    assert key1 == key2
    assert len(window.devices) == 1
    assert window.devices[key1].display_name == "Gate Cam"

    # Populate two devices and test swap + exit focus
    d1 = _make_dual_lens_details("192.0.2.30")
    d2 = _make_dual_lens_details("192.0.2.31")
    window.devices["cam-b"] = d2.discovery
    window.details[key1] = d1
    window.details["cam-b"] = d2

    img = QImage(160, 90, QImage.Format.Format_RGB32)
    img.fill(0xFF203040)
    window.video_wall.tiles[0].set_demo_frame(key1, d1, img, preferred_token="ch2-sub")
    window.video_wall.tiles[1].set_demo_frame("cam-b", d2, img, preferred_token="ch1-sub")

    window.video_wall.swap_tiles(0, 1)
    assert window.video_wall.tiles[0].device_key == "cam-b"
    assert window.video_wall.tiles[1].device_key == key1

    window.video_wall.toggle_focus(window.video_wall.tiles[1])
    assert window.video_wall.focused_tile is window.video_wall.tiles[1]
    assert window.video_wall.tiles[1].current_stream().token == "ch2-main"  # type: ignore[union-attr]
    assert window.video_wall.exit_focus() is True
    assert window.video_wall.focused_tile is None

    # Test structured log filtering and bounded deque
    window.clear_logs()
    for i in range(2050):
        window.log(f"event-{i}", level="INFO", category="discovery")
    window.log("fatal stream error", level="ERR", category="preview")
    assert len(window._log_entries) == 2000
    window.log_filter_chips.set_value("alert")
    assert "fatal stream error" in window.log_edit.toPlainText()
    assert "event-2049" not in window.log_edit.toPlainText()
    window.close()


def test_demo_script_captures_all_four_pages(qt_app: QApplication, tmp_path: Path) -> None:
    import sys

    scripts_dir = str(Path(__file__).resolve().parent.parent / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import demo  # type: ignore[import-not-found]

    settings = QSettings(str(tmp_path / "demo.ini"), QSettings.Format.IniFormat)
    window = MainWindow(CredentialStore(settings, demo.MemoryVault()))
    window._allow_animations = False
    window.resize(1580, 980)
    demo.populate_window(window)
    window.show()
    out_dir = tmp_path / "shots"
    out_dir.mkdir()
    for name, idx in (("discovery", 0), ("preview", 1), ("credentials", 2), ("logs", 3)):
        window._activate_nav(idx, animate=False)
        qt_app.processEvents()
        path = out_dir / f"{name}.png"
        assert window.grab().save(str(path), "PNG")
        assert path.stat().st_size > 10_000
    window.close()
