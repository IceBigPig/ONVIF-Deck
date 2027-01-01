"""Launch ONVIF Deck with reproducible, privacy-safe demonstration data.

This helper never contacts a camera. It is used to review the UI and generate
the screenshots published in the repository documentation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRectF,
    QSettings,
    Qt,
    QTemporaryDir,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication

from onvif_scanner.app import build_app_icon
from onvif_scanner.credentials import DEFAULT_PROFILE, Credential, CredentialStore
from onvif_scanner.models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    PtzPreset,
    StreamProfile,
)
from onvif_scanner.ui import MainWindow


class DemoPtzWorker(QObject):
    """Offline stand-in for :class:`onvif_scanner.workers.PtzWorker`.

    It keeps presets in memory so the PTZ panel can be reviewed without a
    camera; movement commands are only logged.
    """

    presets_ready = Signal(list)
    command_failed = Signal(str)
    command_ok = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.presets = [
            PtzPreset("1", "入口闸机"),
            PtzPreset("2", "东侧车道"),
            PtzPreset("3", "访客车位"),
            PtzPreset("4", "充电桩区域"),
        ]
        self.commands: list[tuple[object, ...]] = []

    def move(self, profile_token: str, pan: float, tilt: float, zoom: float) -> None:
        self.commands.append(("move", profile_token, pan, tilt, zoom))

    def stop(self, profile_token: str) -> None:
        self.commands.append(("stop", profile_token))

    def focus(self, video_source_token: str, speed: float) -> None:
        self.commands.append(("focus", video_source_token, speed))

    def focus_stop(self, video_source_token: str) -> None:
        self.commands.append(("focus_stop", video_source_token))

    def refresh_presets(self, _profile_token: str) -> None:
        self.presets_ready.emit(list(self.presets))

    def goto_preset(self, _profile_token: str, token: str) -> None:
        self.command_ok.emit(f"已转到预置位 {token}（演示）")

    def set_preset(self, profile_token: str, name: str) -> None:
        self.presets.append(PtzPreset(str(len(self.presets) + 1), name))
        self.command_ok.emit(f"已保存预置位 {name}（演示）")
        self.refresh_presets(profile_token)

    def remove_preset(self, profile_token: str, token: str) -> None:
        self.presets = [p for p in self.presets if p.token != token]
        self.command_ok.emit(f"已删除预置位 {token}（演示）")
        self.refresh_presets(profile_token)

    def goto_home(self, _profile_token: str) -> None:
        self.command_ok.emit("已回到原点位置（演示）")

    def set_home(self, _profile_token: str) -> None:
        self.command_ok.emit("已将当前位置设为原点（演示）")

    def shutdown(self, _timeout: float = 1.5) -> None:
        self.commands.append(("shutdown",))


class MemoryVault:
    """Minimal keyring replacement used only by the documentation demo."""

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.values.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.values[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.values.pop((service, username), None)


def make_stream(
    host: str,
    token: str,
    source: str,
    channel: str,
    role: str,
    encoding: str,
    width: int,
    height: int,
    fps: float,
    bitrate: int,
    ptz: bool = False,
) -> StreamProfile:
    channel_number = token.split("-")[0].removeprefix("ch")
    stream_number = "01" if role == "主码流" else "02"
    return StreamProfile(
        token=token,
        profile_name=f"Profile_{token}",
        source_token=source,
        source_config_name=channel,
        encoder_name=f"{encoding} {role}",
        encoding=encoding,
        width=width,
        height=height,
        frame_rate=fps,
        bitrate_kbps=bitrate,
        rtsp_uri=f"rtsp://{host}/Streaming/Channels/{channel_number}{stream_number}",
        channel_label=channel,
        stream_role=role,
        ptz_config_token="ptz-config-1" if ptz else "",
    )


def make_device(
    number: int,
    name: str,
    manufacturer: str,
    model: str,
    streams: list[StreamProfile],
    protocol: str = "Media2",
    ptz: bool = False,
) -> tuple[str, DiscoveredDevice, DeviceDetails]:
    host = f"192.0.2.{10 + number}"
    key = f"urn:uuid:onvif-deck-demo-{number}"
    service = f"http://{host}/onvif/device_service"
    device = DiscoveredDevice(
        endpoint=key,
        xaddrs=[service],
        scopes=[f"onvif://www.onvif.org/name/{name.replace(' ', '%20')}"],
        types=["dn:NetworkVideoTransmitter"],
        remote_address=host,
    )
    information = DeviceInformation(
        manufacturer=manufacturer,
        model=model,
        firmware_version=f"V1.{number + 2}.0",
        serial_number=f"DEMO-2026-{number + 1:04d}",
        hardware_id=f"DEMO-{model}",
    )
    details = DeviceDetails(
        discovery=device,
        information=information,
        streams=streams,
        media_service_url=f"http://{host}/onvif/{'media2' if protocol == 'Media2' else 'media_service'}",
        media_protocol=protocol,
        ptz_service_url=f"http://{host}/onvif/ptz_service" if ptz else "",
        imaging_service_url=f"http://{host}/onvif/imaging_service" if ptz else "",
    )
    return key, device, details


def demo_devices() -> list[tuple[str, DiscoveredDevice, DeviceDetails]]:
    hosts = [f"192.0.2.{number}" for number in range(10, 14)]
    devices = [
        make_device(
            0,
            "North Lobby",
            "ArcVision",
            "AV-Dome-4K",
            [
                make_stream(
                    hosts[0], "ch1-main", "sensor-wide", "通道 1 · 广角",
                    "主码流", "H265", 3840, 2160, 25, 6144,
                ),
                make_stream(
                    hosts[0], "ch1-sub", "sensor-wide", "通道 1 · 广角",
                    "子码流", "H264", 640, 360, 15, 768,
                ),
            ],
            protocol="Media2",
        ),
        make_device(
            1,
            "Parking PTZ",
            "VisionCraft",
            "VC-PTZ-30X",
            [
                make_stream(
                    hosts[1], "ch1-main", "sensor-wide", "通道 1 · 广角",
                    "主码流", "H265", 2560, 1440, 25, 4096, ptz=True,
                ),
                make_stream(
                    hosts[1], "ch1-sub", "sensor-wide", "通道 1 · 广角",
                    "子码流", "H264", 640, 360, 15, 768, ptz=True,
                ),
                make_stream(
                    hosts[1], "ch2-main", "sensor-tele", "通道 2 · 长焦",
                    "主码流", "H265", 1920, 1080, 25, 3072, ptz=True,
                ),
                make_stream(
                    hosts[1], "ch2-sub", "sensor-tele", "通道 2 · 长焦",
                    "子码流", "H264", 640, 360, 15, 640, ptz=True,
                ),
            ],
            protocol="Media2",
            ptz=True,
        ),
        make_device(
            2,
            "Warehouse West",
            "OpenCam",
            "OC-Bullet-2MP",
            [
                make_stream(
                    hosts[2], "ch1-main", "sensor-1", "通道 1",
                    "主码流", "H264", 1920, 1080, 20, 3072,
                ),
                make_stream(
                    hosts[2], "ch1-sub", "sensor-1", "通道 1",
                    "子码流", "H264", 640, 360, 15, 512,
                ),
            ],
            protocol="Media1",
        ),
        make_device(
            3,
            "Loading Dock",
            "SafeSight",
            "SS-Turret-5MP",
            [
                make_stream(
                    hosts[3], "ch1-main", "sensor-1", "通道 1",
                    "主码流", "H265", 2592, 1944, 20, 4096,
                ),
                make_stream(
                    hosts[3], "ch1-sub", "sensor-1", "通道 1",
                    "子码流", "H264", 640, 480, 15, 640,
                ),
            ],
            protocol="Media2",
        ),
    ]
    return devices


def demo_frame(
    index: int, title: str, channel_tag: str, bitrate_kbps: int
) -> QImage:
    """Render a realistic architectural synthetic camera scene (no real footage)."""
    width, height = 1280, 720
    image = QImage(width, height, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    themes = [
        ("#0f2233", "#1f4e68", "#38bdf8", "#0d1b26", "#1d3d52"),  # Lobby cool dusk
        ("#14212e", "#2d4c5c", "#f59e0b", "#101a24", "#243647"),  # Parking twilight
        ("#0e2420", "#1e4b40", "#34d399", "#0b1a17", "#193830"),  # Warehouse bay
        ("#182032", "#33415c", "#60a5fa", "#111724", "#253149"),  # Loading dock
    ]
    sky_top, sky_bot, accent, floor_dark, structure = themes[index % len(themes)]

    # Sky / ceiling gradient
    sky = QLinearGradient(0, 0, 0, height * 0.62)
    sky.setColorAt(0.0, QColor(sky_top))
    sky.setColorAt(1.0, QColor(sky_bot))
    painter.fillRect(QRectF(0, 0, width, height * 0.62), sky)

    # Soft overhead glow
    glow = QRadialGradient(QPointF(width * (0.28 + 0.14 * index), height * 0.22), 460)
    glow_color = QColor(accent)
    glow_color.setAlpha(60)
    glow.setColorAt(0.0, glow_color)
    glow.setColorAt(1.0, QColor(0, 0, 0, 0))
    painter.fillRect(image.rect(), glow)

    # Ground plane
    ground = QLinearGradient(0, height * 0.56, 0, height)
    ground.setColorAt(0.0, QColor(structure))
    ground.setColorAt(1.0, QColor(floor_dark))
    painter.fillRect(QRectF(0, height * 0.56, width, height * 0.44), ground)

    # Perspective corridor / apron lines
    horizon_y = height * 0.56
    vp_x = width * (0.52 if index % 2 == 0 else 0.46)
    painter.setPen(QPen(QColor(255, 255, 255, 26), 1.8))
    for i in range(-5, 6):
        painter.drawLine(QPointF(vp_x, horizon_y), QPointF(vp_x + i * 240, height))
    for step in (0.62, 0.71, 0.82, 0.94):
        y = height * step
        painter.drawLine(QPointF(0, y), QPointF(width, y))

    # Architectural silhouette blocks tailored per camera scene
    painter.setPen(Qt.PenStyle.NoPen)
    if index == 0:
        # Lobby glass columns + reception desk
        for x in (110, 310, 880, 1080):
            painter.setBrush(QColor(255, 255, 255, 22))
            painter.drawRoundedRect(QRectF(x, 120, 72, 320), 6, 6)
        painter.setBrush(QColor(8, 17, 26, 210))
        painter.drawRoundedRect(QRectF(420, 355, 440, 125), 14, 14)
        painter.setBrush(QColor(accent))
        painter.setOpacity(0.55)
        painter.drawRoundedRect(QRectF(452, 382, 376, 12), 6, 6)
        painter.setOpacity(1.0)
    elif index == 1:
        # Parking bays + lamp posts
        painter.setPen(QPen(QColor(245, 158, 11, 110), 4))
        for offset in (-260, -70, 120, 310):
            painter.drawLine(
                QPointF(vp_x + offset * 0.42, horizon_y + 20),
                QPointF(vp_x + offset * 1.4, height - 30),
            )
        painter.setPen(Qt.PenStyle.NoPen)
        for lx in (230, 660, 1040):
            painter.setBrush(QColor(15, 23, 42, 190))
            painter.drawRect(QRectF(lx, 170, 8, 250))
            lamp = QColor(accent)
            lamp.setAlpha(185)
            painter.setBrush(lamp)
            painter.drawEllipse(QPointF(lx + 4, 170), 14, 8)
    elif index == 2:
        # Warehouse shelving racks
        for rx in (80, 910):
            painter.setBrush(QColor(7, 16, 14, 210))
            painter.drawRoundedRect(QRectF(rx, 155, 290, 290), 8, 8)
            painter.setBrush(QColor(255, 255, 255, 26))
            for sy in (190, 265, 340):
                painter.drawRoundedRect(QRectF(rx + 22, sy, 246, 48), 5, 5)
        painter.setBrush(QColor(accent))
        painter.setOpacity(0.45)
        painter.drawRoundedRect(QRectF(520, 360, 240, 85), 8, 8)
        painter.setOpacity(1.0)
    else:
        # Loading dock doors
        for dx in (140, 480, 820):
            painter.setBrush(QColor(10, 16, 28, 215))
            painter.drawRoundedRect(QRectF(dx, 185, 280, 240), 10, 10)
            painter.setPen(QPen(QColor(255, 255, 255, 28), 2))
            for dy in range(215, 420, 34):
                painter.drawLine(QPointF(dx + 16, dy), QPointF(dx + 264, dy))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(accent))
            painter.drawEllipse(QPointF(dx + 140, 170), 7, 7)

    # Subtle framing brackets (viewfinder aesthetic)
    bracket_pen = QPen(QColor(255, 255, 255, 72), 2.2)
    painter.setPen(bracket_pen)
    m, bl = 34, 28
    for (x1, y1, sx, sy) in (
        (m, m, 1, 1),
        (width - m, m, -1, 1),
        (m, height - m, 1, -1),
        (width - m, height - m, -1, -1),
    ):
        painter.drawLine(QPointF(x1, y1), QPointF(x1 + sx * bl, y1))
        painter.drawLine(QPointF(x1, y1), QPointF(x1, y1 + sy * bl))

    # Top-left HUD pill
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(7, 11, 19, 172))
    painter.drawRoundedRect(QRectF(48, 42, 410, 64), 10, 10)
    painter.setBrush(QColor("#22c55e"))
    painter.drawEllipse(QPointF(72, 66), 6, 6)
    painter.setPen(QColor("#f8fafc"))
    painter.setFont(QFont("Sans Serif", 19, QFont.Weight.Bold))
    painter.drawText(QRectF(90, 48, 350, 32), title.upper())
    painter.setPen(QColor(203, 213, 225, 220))
    painter.setFont(QFont("Monospace", 12))
    painter.drawText(QRectF(90, 78, 350, 22), f"{channel_tag}  ·  {bitrate_kbps} kbps")

    # Top-right synthetic timestamp
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(7, 11, 19, 172))
    painter.drawRoundedRect(QRectF(width - 318, 42, 270, 40), 10, 10)
    painter.setPen(QColor("#e2e8f0"))
    painter.setFont(QFont("Monospace", 13, QFont.Weight.DemiBold))
    painter.drawText(
        QRectF(width - 306, 42, 246, 40),
        Qt.AlignmentFlag.AlignCenter,
        f"2026-12-31  19:21:{45 + index:02d}",
    )

    # Bottom-right privacy watermark
    painter.setPen(QColor(255, 255, 255, 165))
    painter.setFont(QFont("Monospace", 12, QFont.Weight.Bold))
    painter.drawText(
        QRectF(width - 360, height - 62, 310, 26),
        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        "SYNTHETIC DEMO · TEST-NET-1",
    )

    # Subtle bottom-left signal bars
    painter.setPen(Qt.PenStyle.NoPen)
    bar_poly = QPolygonF(
        [QPointF(50, height - 42), QPointF(50, height - 50), QPointF(56, height - 50), QPointF(56, height - 42)]
    )
    painter.setBrush(QColor(accent))
    for i in range(4):
        bh = 7 + i * 4
        painter.drawRoundedRect(QRectF(50 + i * 9, height - 42 - bh, 5.5, bh), 2, 2)
    del bar_poly
    painter.end()
    return image


def populate_window(window: MainWindow) -> None:
    window.ptz_worker_factory = lambda _key, _details, _cred: DemoPtzWorker(window)
    default_cred = Credential(
        profile_id=DEFAULT_PROFILE,
        label="默认摄像头账号",
        username="demo-operator",
        password="demo-password",
        remember=True,
    )
    window.session_credentials[DEFAULT_PROFILE] = default_cred
    window.credential_store.save(default_cred)
    window.credentials_panel.set_credential(default_cred)

    devices = demo_devices()
    for key, device, details in devices:
        window.devices[key] = device
        window._service_index[device.service_key] = key
        window.details[key] = details
        window.device_list.add_device(key, device).set_details(details)
        label = f"{device.display_name}  ·  {device.host}"
        window.preview_device_combo.addItem(label, key)
        window.credential_target_list.upsert_device(key, device, has_custom=False)

    # Configure one camera (Parking PTZ) with a custom credential override for showcase
    ptz_key = devices[1][0]
    ptz_store_id = window.credential_store.device_profile_id(ptz_key)
    ptz_cred = Credential(
        profile_id=ptz_store_id,
        label="当前设备专用账号",
        username="ptz-operator",
        password="ptz-demo-password",
        remember=True,
    )
    window.credential_store.save(ptz_cred)
    window.credential_store.bind_device(ptz_key, ptz_store_id)
    window.session_credentials[ptz_store_id] = ptz_cred
    window.credential_target_list.set_device_custom(ptz_key, True)

    selected_key = ptz_key
    window.device_list.select_key(selected_key)
    window.show_device_details(selected_key)
    window._update_summary()
    window._set_online_chip("演示数据", "online")
    window.statusBar().showMessage("演示模式 · 所有设备和画面均为 RFC 5737 合成数据")

    # Populate structured runtime logs spanning INFO / OK / WARN / ERR
    window.log("开始扫描局域网设备（5 秒）", level="INFO", category="discovery")
    for _key, device, details in devices:
        window.log(
            f"发现演示设备：{device.host} → {device.device_service_url}",
            level="INFO",
            category="discovery",
        )
        window.log(
            f"读取成功：{device.host}（{details.media_protocol}，{len(details.streams)} 路码流）",
            level="OK",
            category="discovery",
        )
    window.log("已为 Parking PTZ (192.0.2.11) 加载专用凭据覆盖", level="OK", category="auth")
    window.log(
        "预览连接：192.0.2.12 首次 RTSP/TCP 握手超时，已自动重连成功",
        level="WARN",
        category="preview",
    )
    window.log("演示模式不会访问网络、摄像头或系统钥匙串", level="INFO", category="system")

    window.video_wall.set_mode(4)
    for index, (key, device, details) in enumerate(devices):
        tile = window.video_wall.tiles[index]
        substream = next(
            (s for s in details.streams if s.stream_role == "子码流"),
            details.streams[0],
        )
        channel_tag = (
            f"CH{substream.token.split('-')[0].removeprefix('ch')} "
            f"{'WIDE' if 'wide' in substream.source_token else 'TELE' if 'tele' in substream.source_token else 'MAIN'} "
            f"· {substream.encoding}"
        )
        frame = demo_frame(
            index,
            device.display_name,
            channel_tag,
            substream.bitrate_kbps,
        )
        tile.set_demo_frame(
            key,
            details,
            frame,
            preferred_token=substream.token,
            state_text="演示画面 · TCP",
        )

    # Bind the PTZ panel to the Parking PTZ tile so the screenshot shows it live.
    window.video_wall.set_active_tile(window.video_wall.tiles[1])
    window.set_ptz_panel_visible(True)

    # Select Parking PTZ on the credentials page to showcase custom override + reset button
    window.credential_target_list.select_target(ptz_key)


def capture_pages(
    app: QApplication, window: MainWindow, output_directory: Path
) -> None:
    output_directory.mkdir(parents=True, exist_ok=True)
    pages = (
        ("discovery", 0),
        ("preview", 1),
        ("credentials", 2),
        ("logs", 3),
    )
    for name, page_index in pages:
        window._activate_nav(page_index, animate=False)
        app.processEvents()
        window.toast.hide()
        app.processEvents()
        window.grab().save(str(output_directory / f"{name}.png"), "PNG")
    window.close()
    app.quit()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--page",
        choices=("discovery", "preview", "credentials", "logs"),
        default="discovery",
        help="Page shown when running interactively.",
    )
    parser.add_argument(
        "--capture-dir",
        type=Path,
        help="Capture every documentation page to this directory and exit.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("ONVIF Deck Documentation Demo")
    app.setOrganizationName("IceBigPig")
    app.setStyle("Fusion")
    app.setWindowIcon(build_app_icon())
    temporary_directory = QTemporaryDir()
    settings = QSettings(
        str(Path(temporary_directory.path()) / "demo.ini"),
        QSettings.Format.IniFormat,
    )
    window = MainWindow(CredentialStore(settings, MemoryVault()))
    window._allow_animations = False
    window.resize(1580, 980)
    populate_window(window)
    page_names = {"discovery": 0, "preview": 1, "credentials": 2, "logs": 3}
    window._activate_nav(page_names[args.page], animate=False)
    window.show()
    if args.capture_dir:
        QTimer.singleShot(500, lambda: capture_pages(app, window, args.capture_dir))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
