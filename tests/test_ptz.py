from __future__ import annotations

import os
import threading
import time
from xml.etree import ElementTree as ET

import pytest
import requests

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from onvif_scanner.client import (
    DEVICE_NS,
    MEDIA2_NS,
    MEDIA_NS,
    PTZ_NS,
    OnvifClient,
    OnvifError,
)
from onvif_scanner.models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    PtzPreset,
    StreamProfile,
)
from onvif_scanner.ptz import PtzController
from onvif_scanner.workers import PtzWorker

SOAP = "http://www.w3.org/2003/05/soap-envelope"
TT = "http://www.onvif.org/ver10/schema"
DEVICE_URL = "http://192.0.2.30/onvif/device_service"
PTZ_URL = "http://192.0.2.30/onvif/ptz"
IMAGING_URL = "http://192.0.2.30/onvif/imaging"


def _fake_response(
    status_code: int, body: bytes, headers: dict[str, str] | None = None
) -> requests.Response:
    response = requests.Response()
    response.status_code = status_code
    response._content = body
    response.headers.update(headers or {})
    return response


def _envelope(body: str) -> bytes:
    return (
        f'<s:Envelope xmlns:s="{SOAP}" xmlns:tt="{TT}" '
        f'xmlns:tptz="{PTZ_NS}" xmlns:trt="{MEDIA_NS}" xmlns:tr2="{MEDIA2_NS}" '
        f'xmlns:tds="{DEVICE_NS}"><s:Body>{body}</s:Body></s:Envelope>'
    ).encode()


class _Recorder:
    """Captures SOAP requests and answers with canned bodies per action suffix."""

    def __init__(self, replies: dict[str, str] | None = None) -> None:
        self.replies = replies or {}
        self.calls: list[tuple[str, str, ET.Element]] = []

    def __call__(self, url: str, data: bytes, **kwargs: object) -> requests.Response:
        headers = kwargs.get("headers") or {}
        action = str(headers.get("SOAPAction", "")).strip('"')  # type: ignore[union-attr]
        self.calls.append((url, action, ET.fromstring(data)))
        operation = action.rsplit("/", 1)[-1]
        return _fake_response(200, _envelope(self.replies.get(operation, "")))

    def body(self, index: int = -1) -> ET.Element:
        root = self.calls[index][2]
        body = next(el for el in root.iter() if el.tag == f"{{{SOAP}}}Body")
        return list(body)[0]


def _controller(recorder: _Recorder, **kwargs: str) -> PtzController:
    controller = PtzController(
        DEVICE_URL,
        "",
        "",
        kwargs.get("ptz", PTZ_URL),
        kwargs.get("imaging", IMAGING_URL),
    )
    controller.client.session.post = recorder  # type: ignore[method-assign]
    return controller


def _q(name: str, ns: str = PTZ_NS) -> str:
    return f"{{{ns}}}{name}"


def test_continuous_move_clamps_and_omits_zero_vectors() -> None:
    recorder = _Recorder()
    with _controller(recorder) as controller:
        controller.continuous_move("prof1", 2.5, -0.25, 0.0)
        url, action, _ = recorder.calls[-1]
        assert url == PTZ_URL
        assert action == f"{PTZ_NS}/ContinuousMove"
        move = recorder.body()
        assert move.tag == _q("ContinuousMove")
        assert move.findtext(_q("ProfileToken")) == "prof1"
        velocity = move.find(_q("Velocity"))
        assert velocity is not None
        pan_tilt = velocity.find(f"{{{TT}}}PanTilt")
        assert pan_tilt is not None
        assert float(pan_tilt.attrib["x"]) == 1.0
        assert float(pan_tilt.attrib["y"]) == -0.25
        assert velocity.find(f"{{{TT}}}Zoom") is None
        assert move.find(_q("Timeout")) is None

        controller.continuous_move("prof1", 0, 0, -3, timeout_s=1.5)
        move = recorder.body()
        velocity = move.find(_q("Velocity"))
        assert velocity is not None
        assert velocity.find(f"{{{TT}}}PanTilt") is None
        zoom = velocity.find(f"{{{TT}}}Zoom")
        assert zoom is not None and float(zoom.attrib["x"]) == -1.0
        assert move.findtext(_q("Timeout")) == "PT1.5S"

        controller.continuous_move("prof1", 0, 0, 0)
        velocity = recorder.body().find(_q("Velocity"))
        assert velocity is not None and len(list(velocity)) == 1


def test_stop_and_preset_requests() -> None:
    recorder = _Recorder(
        {
            "GetPresets": (
                "<tptz:GetPresetsResponse>"
                '<tptz:Preset token="1"><tt:Name>门口</tt:Name></tptz:Preset>'
                '<tptz:Preset token="2"><tt:Name></tt:Name></tptz:Preset>'
                '<tptz:Preset token="2"><tt:Name>dup</tt:Name></tptz:Preset>'
                "</tptz:GetPresetsResponse>"
            ),
            "SetPreset": (
                "<tptz:SetPresetResponse><tptz:PresetToken>7</tptz:PresetToken>"
                "</tptz:SetPresetResponse>"
            ),
        }
    )
    with _controller(recorder) as controller:
        controller.stop("prof1", zoom=False)
        stop = recorder.body()
        assert stop.tag == _q("Stop")
        assert stop.findtext(_q("PanTilt")) == "true"
        assert stop.findtext(_q("Zoom")) == "false"

        presets = controller.get_presets("prof1")
        assert presets == [PtzPreset("1", "门口"), PtzPreset("2", "")]
        assert presets[1].display_name == "2"

        assert controller.set_preset("prof1", "车库") == "7"
        assert recorder.body().findtext(_q("PresetName")) == "车库"

        controller.goto_preset("prof1", "1", speed=5)
        goto = recorder.body()
        assert goto.findtext(_q("PresetToken")) == "1"
        speed = goto.find(_q("Speed"))
        assert speed is not None
        pan_tilt = speed.find(f"{{{TT}}}PanTilt")
        assert pan_tilt is not None and float(pan_tilt.attrib["x"]) == 1.0

        controller.remove_preset("prof1", "1")
        assert recorder.calls[-1][1] == f"{PTZ_NS}/RemovePreset"
        controller.goto_home("prof1")
        assert recorder.calls[-1][1] == f"{PTZ_NS}/GotoHomePosition"
        controller.set_home("prof1")
        assert recorder.calls[-1][1] == f"{PTZ_NS}/SetHomePosition"


def test_focus_requests_and_missing_imaging_service() -> None:
    imaging_ns = "http://www.onvif.org/ver20/imaging/wsdl"
    recorder = _Recorder()
    with _controller(recorder) as controller:
        controller.focus_move("vs0", -4)
        url, action, _ = recorder.calls[-1]
        assert (url, action) == (IMAGING_URL, f"{imaging_ns}/Move")
        move = recorder.body()
        assert move.findtext(_q("VideoSourceToken", imaging_ns)) == "vs0"
        speed = move.find(f"{_q('Focus', imaging_ns)}/{{{TT}}}Continuous/{{{TT}}}Speed")
        assert speed is not None and float(speed.text or "") == -1.0
        controller.focus_stop("vs0")
        assert recorder.calls[-1][1] == f"{imaging_ns}/Stop"

    recorder = _Recorder()
    with _controller(recorder, imaging="", ptz="") as controller:
        try:
            controller.focus_move("vs0", 0.5)
        except OnvifError as exc:
            assert "对焦" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected OnvifError")
        try:
            controller.stop("prof1")
        except OnvifError as exc:
            assert "PTZ" in str(exc)
        else:  # pragma: no cover
            raise AssertionError("expected OnvifError")
    assert recorder.calls == []


MEDIA1_PROFILES = """
<trt:GetProfilesResponse>
 <trt:Profiles token="main" fixed="true">
  <tt:Name>Main</tt:Name>
  <tt:VideoSourceConfiguration token="vsc"><tt:Name>VS</tt:Name>
   <tt:SourceToken>vs0</tt:SourceToken></tt:VideoSourceConfiguration>
  <tt:VideoEncoderConfiguration token="enc"><tt:Name>E</tt:Name>
   <tt:Encoding>H264</tt:Encoding>
   <tt:Resolution><tt:Width>1920</tt:Width><tt:Height>1080</tt:Height></tt:Resolution>
  </tt:VideoEncoderConfiguration>
  <tt:PTZConfiguration token="ptzcfg1"><tt:Name>PTZ</tt:Name></tt:PTZConfiguration>
 </trt:Profiles>
 <trt:Profiles token="sub">
  <tt:Name>Sub</tt:Name>
  <tt:VideoSourceConfiguration token="vsc"><tt:SourceToken>vs0</tt:SourceToken>
  </tt:VideoSourceConfiguration>
  <tt:VideoEncoderConfiguration token="enc2"><tt:Encoding>H264</tt:Encoding>
  </tt:VideoEncoderConfiguration>
 </trt:Profiles>
</trt:GetProfilesResponse>
"""

MEDIA2_PROFILES = """
<tr2:GetProfilesResponse>
 <tr2:Profiles token="p2" fixed="true">
  <tr2:Name>Main2</tr2:Name>
  <tr2:Configurations>
   <tr2:VideoSource token="vsc"><tt:SourceToken>vs1</tt:SourceToken></tr2:VideoSource>
   <tr2:VideoEncoder token="enc" Encoding="H265"><tt:Encoding>H265</tt:Encoding>
   </tr2:VideoEncoder>
   <tr2:PTZ token="ptz2"><tt:Name>PTZ</tt:Name></tr2:PTZ>
  </tr2:Configurations>
 </tr2:Profiles>
</tr2:GetProfilesResponse>
"""


def test_media1_and_media2_profiles_expose_ptz_token() -> None:
    recorder = _Recorder({"GetProfiles": MEDIA1_PROFILES})
    client = OnvifClient(DEVICE_URL)
    client.session.post = recorder  # type: ignore[method-assign]
    profiles = client.get_profiles("http://192.0.2.30/onvif/media")
    assert [(p.token, p.ptz_config_token, p.has_ptz) for p in profiles] == [
        ("main", "ptzcfg1", True),
        ("sub", "", False),
    ]
    assert profiles[0].source_token == "vs0"

    recorder.replies["GetProfiles"] = MEDIA2_PROFILES
    client.media_namespace = MEDIA2_NS
    profiles = client.get_profiles("http://192.0.2.30/onvif/media2")
    assert profiles[0].ptz_config_token == "ptz2"
    assert profiles[0].source_token == "vs1"
    request = recorder.body()
    assert request.findtext(f"{{{MEDIA2_NS}}}Type") == "All"
    client.close()


def test_get_services_discovers_ptz_and_imaging_urls() -> None:
    services = f"""
<tds:GetServicesResponse>
 <tds:Service><tds:Namespace>{MEDIA_NS}</tds:Namespace>
  <tds:XAddr>http://0.0.0.0/onvif/media</tds:XAddr></tds:Service>
 <tds:Service><tds:Namespace>{PTZ_NS}</tds:Namespace>
  <tds:XAddr>http://0.0.0.0:8080/onvif/ptz</tds:XAddr></tds:Service>
 <tds:Service><tds:Namespace>http://www.onvif.org/ver20/imaging/wsdl</tds:Namespace>
  <tds:XAddr>/onvif/imaging</tds:XAddr></tds:Service>
</tds:GetServicesResponse>
"""
    recorder = _Recorder({"GetServices": services})
    client = OnvifClient(DEVICE_URL)
    client.session.post = recorder  # type: ignore[method-assign]
    client.get_media_service_url()
    assert client.discover_ptz_services() == (
        "http://192.0.2.30:8080/onvif/ptz",
        "http://192.0.2.30/onvif/imaging",
    )
    # Both advertised by GetServices: no extra GetCapabilities round-trip.
    assert [call[1].rsplit("/", 1)[-1] for call in recorder.calls] == ["GetServices"]
    client.close()


def test_get_capabilities_fallback_for_ptz_url() -> None:
    services = f"""
<tds:GetServicesResponse>
 <tds:Service><tds:Namespace>{MEDIA_NS}</tds:Namespace>
  <tds:XAddr>http://192.0.2.30/onvif/media</tds:XAddr></tds:Service>
</tds:GetServicesResponse>
"""
    capabilities = """
<tds:GetCapabilitiesResponse><tds:Capabilities>
 <tt:PTZ><tt:XAddr>http://192.0.2.30/onvif/PTZ</tt:XAddr></tt:PTZ>
</tds:Capabilities></tds:GetCapabilitiesResponse>
"""
    recorder = _Recorder({"GetServices": services, "GetCapabilities": capabilities})
    client = OnvifClient(DEVICE_URL)
    client.session.post = recorder  # type: ignore[method-assign]
    client.get_media_service_url()
    assert client.discover_ptz_services() == ("http://192.0.2.30/onvif/PTZ", "")
    client.close()


def test_read_details_survives_ptz_discovery_failure() -> None:
    client = OnvifClient(DEVICE_URL)
    client.synchronize_clock = lambda: None  # type: ignore[method-assign]
    client.get_device_information = lambda: DeviceInformation("Cam", "PTZ")  # type: ignore[method-assign]
    client.get_media_service_url = lambda: "http://192.0.2.30/onvif/media"  # type: ignore[method-assign]
    client.get_profiles = lambda media_url=None: [  # type: ignore[method-assign]
        StreamProfile("p1", "Main", "vs0", width=1920, height=1080,
                      ptz_config_token="cfg")
    ]
    client.get_stream_uri = lambda token, media_url=None: "rtsp://192.0.2.30/s"  # type: ignore[method-assign]

    def boom() -> tuple[str, str]:
        raise ValueError("broken PTZ catalogue")

    client.discover_ptz_services = boom  # type: ignore[method-assign]
    details = client.read_details(DiscoveredDevice("urn:x", [DEVICE_URL]))
    assert details.streams[0].rtsp_uri == "rtsp://192.0.2.30/s"
    assert details.ptz_service_url == ""
    assert not details.supports_ptz
    client.close()


def test_device_details_supports_ptz() -> None:
    discovery = DiscoveredDevice("urn:x", [DEVICE_URL])
    streams = [StreamProfile("p", "Main", "vs0", ptz_config_token="cfg")]
    details = DeviceDetails(discovery, DeviceInformation(), streams)
    assert not details.supports_ptz
    details.ptz_service_url = PTZ_URL
    assert details.supports_ptz
    details.streams = [StreamProfile("p", "Main", "vs0")]
    assert not details.supports_ptz


class _FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple[object, ...]] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.closed = False
        self.presets = [PtzPreset("1", "A")]

    def _record(self, *call: object) -> None:
        self.calls.append(call)
        self.started.set()
        self.release.wait(5)

    def continuous_move(self, profile: str, pan: float, tilt: float, zoom: float,
                        timeout_s: float | None = None) -> None:
        self._record("move", profile, pan, tilt, zoom)

    def stop(self, profile: str, pan_tilt: bool = True, zoom: bool = True) -> None:
        self._record("stop", profile)

    def goto_preset(self, profile: str, token: str, speed: float | None = None) -> None:
        self._record("goto_preset", profile, token)

    def set_preset(self, profile: str, name: str, preset_token: str | None = None) -> str:
        self._record("set_preset", profile, name)
        self.presets.append(PtzPreset("9", name))
        return "9"

    def get_presets(self, profile: str) -> list[PtzPreset]:
        self._record("get_presets", profile)
        return list(self.presets)

    def remove_preset(self, profile: str, token: str) -> None:
        raise OnvifError("ONVIF 错误：busy")

    def close(self) -> None:
        self.closed = True


@pytest.fixture(scope="module")
def qt_app() -> QCoreApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _wait_for(predicate, timeout: float = 3.0) -> bool:  # noqa: ANN001
    # Worker signals are queued to the GUI thread, so pump the event loop.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return predicate()


def test_ptz_worker_coalesces_moves_and_always_delivers_stop(
    qt_app: QCoreApplication,
) -> None:
    fake = _FakeController()
    worker = PtzWorker(DEVICE_URL, "", "", PTZ_URL, IMAGING_URL,
                       controller_factory=lambda: fake)  # type: ignore[arg-type,return-value]
    ok: list[str] = []
    failed: list[str] = []
    presets: list[list[PtzPreset]] = []
    worker.command_ok.connect(ok.append)
    worker.command_failed.connect(failed.append)
    worker.presets_ready.connect(presets.append)

    worker.move("p", 0.1, 0, 0)
    assert fake.started.wait(3)  # first move is in flight and blocked
    worker.move("p", 0.2, 0, 0)
    worker.move("p", 0.3, 0, 0)
    assert worker.pending_commands() == ["move"]
    worker.stop("p")
    assert worker.pending_commands() == ["stop"]
    worker.move("p", 0.4, 0, 0)
    worker.move("p", 0.5, 0.1, 0)
    worker.stop("p")
    worker.set_preset("p", "门口")
    worker.remove_preset("p", "1")
    fake.release.set()

    assert _wait_for(lambda: len(failed) == 1 and len(presets) == 1)
    assert [c for c in fake.calls if c[0] in ("move", "stop")] == [
        ("move", "p", 0.1, 0, 0),
        ("stop", "p"),
    ]
    assert ok == ["已保存预置位 门口"]
    assert presets[0][-1] == PtzPreset("9", "门口")
    assert "删除预置位失败" in failed[0]

    worker.shutdown()
    worker.shutdown()
    assert fake.closed
    worker.move("p", 1, 1, 1)
    assert worker.pending_commands() == []


def test_ptz_worker_shutdown_still_sends_pending_stop(
    qt_app: QCoreApplication,
) -> None:
    fake = _FakeController()
    worker = PtzWorker(DEVICE_URL, "", "", PTZ_URL, "",
                       controller_factory=lambda: fake)  # type: ignore[arg-type,return-value]
    worker.move("p", 0.5, 0, 0)
    assert fake.started.wait(3)
    worker.goto_preset("p", "1")
    worker.stop("p")
    threading.Timer(0.2, fake.release.set).start()
    worker.shutdown(timeout=3)
    assert [c[0] for c in fake.calls] == ["move", "stop"]
    assert fake.closed
