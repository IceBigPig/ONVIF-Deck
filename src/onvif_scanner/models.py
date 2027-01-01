from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit


def normalized_service_key(url: str, fallback_host: str = "") -> str:
    """Return a canonical lowercase key for deduplicating manual and discovered devices."""
    raw = (url or "").strip()
    if not raw:
        return fallback_host.strip().lower()
    if "://" not in raw:
        raw = f"http://{raw}"
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return raw.lower().rstrip("/") or fallback_host.strip().lower()
    host = (parsed.hostname or fallback_host).strip().lower()
    if not host:
        return raw.lower().rstrip("/")
    scheme = (parsed.scheme or "http").lower()
    default_port = 443 if scheme == "https" else 80 if scheme == "http" else None
    formatted_host = f"[{host}]" if ":" in host else host
    if port and port != default_port:
        formatted_host = f"{formatted_host}:{port}"
    path = (parsed.path or "/onvif/device_service").rstrip("/").lower()
    return f"{scheme}://{formatted_host}{path}"


@dataclass(slots=True)
class DiscoveredDevice:
    endpoint: str
    xaddrs: list[str]
    scopes: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    remote_address: str = ""

    @property
    def device_service_url(self) -> str:
        for address in self.xaddrs:
            if "device_service" in address.lower():
                return address
        return self.xaddrs[0] if self.xaddrs else ""

    @property
    def host(self) -> str:
        try:
            return urlsplit(self.device_service_url).hostname or self.remote_address
        except ValueError:
            return self.remote_address

    @property
    def service_key(self) -> str:
        return normalized_service_key(self.device_service_url, self.remote_address)

    @property
    def display_name(self) -> str:
        prefixes = (
            "onvif://www.onvif.org/name/",
            "onvif://www.onvif.org/hardware/",
        )
        for prefix in prefixes:
            for scope in self.scopes:
                if scope.lower().startswith(prefix):
                    value = scope[len(prefix) :]
                    if value:
                        return value.replace("%20", " ")
        return self.host or "ONVIF 设备"


@dataclass(slots=True)
class DeviceInformation:
    manufacturer: str = ""
    model: str = ""
    firmware_version: str = ""
    serial_number: str = ""
    hardware_id: str = ""

    @property
    def title(self) -> str:
        return " ".join(
            part for part in (self.manufacturer, self.model) if part
        ).strip()


@dataclass(slots=True)
class StreamProfile:
    token: str
    profile_name: str
    source_token: str = ""
    source_config_name: str = ""
    encoder_name: str = ""
    encoding: str = ""
    width: int = 0
    height: int = 0
    frame_rate: float = 0.0
    bitrate_kbps: int = 0
    rtsp_uri: str = ""
    channel_label: str = ""
    lens_hint: str = ""
    stream_role: str = ""
    error: str = ""
    # Token of the PTZConfiguration bound to this profile ("" when none).
    # The video source token used for Imaging/focus is ``source_token``.
    ptz_config_token: str = ""

    @property
    def resolution(self) -> str:
        return f"{self.width}×{self.height}" if self.width and self.height else "-"

    @property
    def quality_score(self) -> tuple[int, int, float]:
        return (self.width * self.height, self.bitrate_kbps, self.frame_rate)

    @property
    def has_ptz(self) -> bool:
        return bool(self.ptz_config_token)


@dataclass(slots=True)
class DeviceDetails:
    discovery: DiscoveredDevice
    information: DeviceInformation
    streams: list[StreamProfile]
    media_service_url: str = ""
    media_protocol: str = "Media1"
    ptz_service_url: str = ""
    imaging_service_url: str = ""

    @property
    def supports_ptz(self) -> bool:
        return bool(self.ptz_service_url) and any(
            stream.has_ptz for stream in self.streams
        )

    @property
    def supports_focus(self) -> bool:
        return bool(self.imaging_service_url)


@dataclass(slots=True)
class PtzPreset:
    token: str
    name: str

    @property
    def display_name(self) -> str:
        return self.name or self.token
