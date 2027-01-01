"""Synchronous ONVIF PTZ (pan/tilt/zoom), preset and focus control.

All methods block on the network and raise :class:`OnvifError` subclasses on
failure, so call them from a worker thread (see ``workers.PtzWorker``).
"""

from __future__ import annotations

from html import escape
from threading import Event, Lock
from xml.etree import ElementTree as ET

from .client import IMAGING_NS, PTZ_NS, OnvifClient, OnvifError
from .models import PtzPreset
from .xmlutil import child_text, descendant_text, descendants, first_descendant

DEFAULT_PTZ_TIMEOUT = 3.0


def clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:  # NaN
        return 0.0
    return max(low, min(high, number))


def _fmt(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _duration(seconds: float) -> str:
    return f"PT{_fmt(max(0.0, seconds))}S"


class PtzController:
    """Thin wrapper around :class:`OnvifClient` for interactive PTZ control."""

    def __init__(
        self,
        device_service_url: str,
        username: str = "",
        password: str = "",
        ptz_service_url: str = "",
        imaging_service_url: str = "",
        *,
        timeout: float = DEFAULT_PTZ_TIMEOUT,
        cancel_event: Event | None = None,
    ) -> None:
        self.ptz_service_url = ptz_service_url
        self.imaging_service_url = imaging_service_url
        self.client = OnvifClient(
            device_service_url,
            username=username,
            password=password,
            timeout=timeout,
            cancel_event=cancel_event,
        )
        self._clock_ready = False
        self._clock_lock = Lock()

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> PtzController:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # ------------------------------------------------------------------ helpers
    def _ensure_clock(self) -> None:
        """Sync WS-Security clock once; unauthenticated devices need nothing."""
        if self._clock_ready or not self.client.username:
            return
        with self._clock_lock:
            if not self._clock_ready:
                self.client.synchronize_clock()
                self._clock_ready = True

    def _ptz_call(self, operation: str, body: str) -> ET.Element:
        if not self.ptz_service_url:
            raise OnvifError("设备不支持 PTZ 云台控制")
        self._ensure_clock()
        return self.client._post(self.ptz_service_url, f"{PTZ_NS}/{operation}", body)

    def _imaging_call(self, operation: str, body: str) -> ET.Element:
        if not self.imaging_service_url:
            raise OnvifError("设备不支持远程对焦（未提供 Imaging 服务）")
        self._ensure_clock()
        return self.client._post(
            self.imaging_service_url, f"{IMAGING_NS}/{operation}", body
        )

    @staticmethod
    def _profile(profile_token: str) -> str:
        if not profile_token:
            raise OnvifError("当前码流没有可用的 PTZ Profile")
        return f"<tptz:ProfileToken>{escape(profile_token)}</tptz:ProfileToken>"

    @staticmethod
    def _source(video_source_token: str) -> str:
        if not video_source_token:
            raise OnvifError("当前码流没有视频源 Token，无法对焦")
        return (
            f"<timg:VideoSourceToken>{escape(video_source_token)}</timg:VideoSourceToken>"
        )

    # ------------------------------------------------------------------ PTZ moves
    @staticmethod
    def build_continuous_move(
        profile_token: str,
        pan: float,
        tilt: float,
        zoom: float,
        timeout_s: float | None = None,
    ) -> str:
        pan, tilt, zoom = clamp(pan), clamp(tilt), clamp(zoom)
        parts: list[str] = []
        if pan or tilt or not zoom:
            # Always send at least one vector; omit zero vectors otherwise.
            parts.append(f'<tt:PanTilt x="{_fmt(pan)}" y="{_fmt(tilt)}"/>')
        if zoom:
            parts.append(f'<tt:Zoom x="{_fmt(zoom)}"/>')
        timeout_xml = (
            f"<tptz:Timeout>{_duration(timeout_s)}</tptz:Timeout>"
            if timeout_s is not None and timeout_s > 0
            else ""
        )
        return (
            "<tptz:ContinuousMove>"
            f"{PtzController._profile(profile_token)}"
            f"<tptz:Velocity>{''.join(parts)}</tptz:Velocity>"
            f"{timeout_xml}"
            "</tptz:ContinuousMove>"
        )

    def continuous_move(
        self,
        profile_token: str,
        pan: float,
        tilt: float,
        zoom: float,
        timeout_s: float | None = None,
    ) -> None:
        self._ptz_call(
            "ContinuousMove",
            self.build_continuous_move(profile_token, pan, tilt, zoom, timeout_s),
        )

    def stop(
        self, profile_token: str, pan_tilt: bool = True, zoom: bool = True
    ) -> None:
        body = (
            "<tptz:Stop>"
            f"{self._profile(profile_token)}"
            f"<tptz:PanTilt>{'true' if pan_tilt else 'false'}</tptz:PanTilt>"
            f"<tptz:Zoom>{'true' if zoom else 'false'}</tptz:Zoom>"
            "</tptz:Stop>"
        )
        self._ptz_call("Stop", body)

    # ------------------------------------------------------------------ presets
    def get_presets(self, profile_token: str) -> list[PtzPreset]:
        root = self._ptz_call(
            "GetPresets",
            f"<tptz:GetPresets>{self._profile(profile_token)}</tptz:GetPresets>",
        )
        response = first_descendant(root, "GetPresetsResponse")
        presets: list[PtzPreset] = []
        seen: set[str] = set()
        for node in descendants(response if response is not None else root, "Preset"):
            token = node.attrib.get("token", "").strip()
            if not token or token in seen:
                continue
            seen.add(token)
            presets.append(PtzPreset(token=token, name=child_text(node, "Name")))
        return presets

    @staticmethod
    def _speed_xml(speed: float | None) -> str:
        if speed is None:
            return ""
        value = _fmt(clamp(speed, 0.0, 1.0))
        return (
            "<tptz:Speed>"
            f'<tt:PanTilt x="{value}" y="{value}"/><tt:Zoom x="{value}"/>'
            "</tptz:Speed>"
        )

    def goto_preset(
        self, profile_token: str, preset_token: str, speed: float | None = None
    ) -> None:
        if not preset_token:
            raise OnvifError("未选择预置位")
        body = (
            "<tptz:GotoPreset>"
            f"{self._profile(profile_token)}"
            f"<tptz:PresetToken>{escape(preset_token)}</tptz:PresetToken>"
            f"{self._speed_xml(speed)}"
            "</tptz:GotoPreset>"
        )
        self._ptz_call("GotoPreset", body)

    def set_preset(
        self, profile_token: str, name: str, preset_token: str | None = None
    ) -> str:
        name_xml = (
            f"<tptz:PresetName>{escape(name.strip())}</tptz:PresetName>"
            if name and name.strip()
            else ""
        )
        token_xml = (
            f"<tptz:PresetToken>{escape(preset_token)}</tptz:PresetToken>"
            if preset_token
            else ""
        )
        body = (
            "<tptz:SetPreset>"
            f"{self._profile(profile_token)}{name_xml}{token_xml}"
            "</tptz:SetPreset>"
        )
        root = self._ptz_call("SetPreset", body)
        token = descendant_text(first_descendant(root, "SetPresetResponse"), "PresetToken")
        return token or preset_token or ""

    def remove_preset(self, profile_token: str, preset_token: str) -> None:
        if not preset_token:
            raise OnvifError("未选择预置位")
        body = (
            "<tptz:RemovePreset>"
            f"{self._profile(profile_token)}"
            f"<tptz:PresetToken>{escape(preset_token)}</tptz:PresetToken>"
            "</tptz:RemovePreset>"
        )
        self._ptz_call("RemovePreset", body)

    def goto_home(self, profile_token: str, speed: float | None = None) -> None:
        body = (
            "<tptz:GotoHomePosition>"
            f"{self._profile(profile_token)}{self._speed_xml(speed)}"
            "</tptz:GotoHomePosition>"
        )
        self._ptz_call("GotoHomePosition", body)

    def set_home(self, profile_token: str) -> None:
        self._ptz_call(
            "SetHomePosition",
            f"<tptz:SetHomePosition>{self._profile(profile_token)}</tptz:SetHomePosition>",
        )

    # ------------------------------------------------------------------ focus
    def focus_move(self, video_source_token: str, speed: float) -> None:
        body = (
            "<timg:Move>"
            f"{self._source(video_source_token)}"
            "<timg:Focus><tt:Continuous>"
            f"<tt:Speed>{_fmt(clamp(speed))}</tt:Speed>"
            "</tt:Continuous></timg:Focus>"
            "</timg:Move>"
        )
        self._imaging_call("Move", body)

    def focus_stop(self, video_source_token: str) -> None:
        self._imaging_call(
            "Stop", f"<timg:Stop>{self._source(video_source_token)}</timg:Stop>"
        )
