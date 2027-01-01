from __future__ import annotations

import base64
import hashlib
import os
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape
from threading import Event
from urllib.parse import urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree as ET

import requests
from requests.auth import HTTPBasicAuth, HTTPDigestAuth

from . import __version__
from .classifier import classify_streams
from .models import (
    DeviceDetails,
    DeviceInformation,
    DiscoveredDevice,
    StreamProfile,
)
from .xmlutil import (
    child,
    child_text,
    descendant_text,
    descendants,
    first_descendant,
    safe_float,
    safe_int,
)

SOAP_ENV = "http://www.w3.org/2003/05/soap-envelope"
DEVICE_NS = "http://www.onvif.org/ver10/device/wsdl"
MEDIA_NS = "http://www.onvif.org/ver10/media/wsdl"
MEDIA2_NS = "http://www.onvif.org/ver20/media/wsdl"
SCHEMA_NS = "http://www.onvif.org/ver10/schema"
PTZ_NS = "http://www.onvif.org/ver20/ptz/wsdl"
IMAGING_NS = "http://www.onvif.org/ver20/imaging/wsdl"
WSSE_NS = (
    "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
)
WSU_NS = (
    "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
)
PASSWORD_DIGEST_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
)
BASE64_NONCE_TYPE = (
    "http://docs.oasis-open.org/wss/2004/01/"
    "oasis-200401-wss-soap-message-security-1.0#Base64Binary"
)
AUTH_FAULT_KEYWORDS = (
    "notauthorized",
    "unauthorized",
    "ter:notauthorized",
    "failedauthentication",
    "failedcheck",
    "securitytoken",
    "sender not authorized",
)


class OnvifError(RuntimeError):
    pass


class OnvifAuthenticationError(OnvifError):
    pass


class OnvifCancelledError(OnvifError):
    pass


class OnvifClient:
    def __init__(
        self,
        device_service_url: str,
        username: str = "",
        password: str = "",
        timeout: float = 6.0,
        verify_tls: bool = False,
        cancel_event: Event | None = None,
    ) -> None:
        self.device_service_url = device_service_url
        self.username = username
        self.password = password
        self.timeout = timeout
        self._request_timeout = (min(3.5, timeout), timeout)
        self.verify_tls = verify_tls
        self.cancel_event = cancel_event
        self.clock_offset = timedelta(0)
        self._clock_synced_from_utc = False
        self._last_http_date = ""
        self._http_auth_mode: str | None = None
        self.media_service_url = ""
        self.media_namespace = MEDIA_NS
        self.media1_fallback_url = ""
        # Raw GetServices catalogue (namespace -> XAddr); None until fetched.
        self.service_urls: dict[str, str] | None = None
        self._capability_xaddrs: dict[str, str] = {}
        self._capabilities_loaded = False
        self.ptz_service_url = ""
        self.imaging_service_url = ""
        self.session = requests.Session()
        self.session.verify = verify_tls

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> OnvifClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _check_cancelled(self) -> None:
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise OnvifCancelledError("设备读取已取消")

    def _build_http_auth(self) -> HTTPBasicAuth | HTTPDigestAuth | None:
        if not self.username:
            return None
        if self._http_auth_mode == "digest":
            return HTTPDigestAuth(self.username, self.password)
        if self._http_auth_mode == "basic":
            return HTTPBasicAuth(self.username, self.password)
        return None

    def _security_header(self) -> str:
        if not self.username:
            return ""
        nonce = os.urandom(20)
        created_at = datetime.now(timezone.utc) + self.clock_offset
        created = created_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        digest = base64.b64encode(
            hashlib.sha1(
                nonce + created.encode("utf-8") + self.password.encode("utf-8")
            ).digest()
        ).decode("ascii")
        nonce_b64 = base64.b64encode(nonce).decode("ascii")
        return f"""
<wsse:Security s:mustUnderstand="1">
 <wsse:UsernameToken>
  <wsse:Username>{escape(self.username)}</wsse:Username>
  <wsse:Password Type="{PASSWORD_DIGEST_TYPE}">{digest}</wsse:Password>
  <wsse:Nonce EncodingType="{BASE64_NONCE_TYPE}">{nonce_b64}</wsse:Nonce>
  <wsu:Created>{created}</wsu:Created>
 </wsse:UsernameToken>
</wsse:Security>"""

    def _envelope(self, body: str, authenticated: bool) -> bytes:
        security = self._security_header() if authenticated else ""
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="{SOAP_ENV}" xmlns:tds="{DEVICE_NS}"
 xmlns:trt="{MEDIA_NS}" xmlns:tr2="{MEDIA2_NS}" xmlns:tt="{SCHEMA_NS}"
 xmlns:tptz="{PTZ_NS}" xmlns:timg="{IMAGING_NS}"
 xmlns:wsse="{WSSE_NS}" xmlns:wsu="{WSU_NS}">
 <s:Header>{security}</s:Header>
 <s:Body>{body}</s:Body>
</s:Envelope>""".encode()

    def _sync_clock_from_http_date(self, date_header: str) -> bool:
        if not date_header:
            return False
        try:
            server_time = parsedate_to_datetime(date_header)
        except (TypeError, ValueError):
            return False
        if server_time.tzinfo is None:
            server_time = server_time.replace(tzinfo=timezone.utc)
        else:
            server_time = server_time.astimezone(timezone.utc)
        new_offset = server_time - datetime.now(timezone.utc)
        changed = abs((new_offset - self.clock_offset).total_seconds()) > 30.0
        self.clock_offset = new_offset
        return changed

    def _post(
        self,
        url: str,
        action: str,
        body: str,
        *,
        authenticated: bool = True,
        _retry_clock: bool = True,
    ) -> ET.Element:
        self._check_cancelled()
        headers = {
            "Content-Type": f'application/soap+xml; charset=utf-8; action="{action}"',
            "SOAPAction": f'"{action}"',
            "User-Agent": f"ONVIF-Deck/{__version__}",
        }
        try:
            auth_handler = self._build_http_auth() if authenticated else None
            response = self.session.post(
                url,
                data=self._envelope(body, authenticated),
                headers=headers,
                timeout=self._request_timeout,
                auth=auth_handler,
            )
            self._last_http_date = response.headers.get("Date", "")
            challenge = response.headers.get("WWW-Authenticate", "").lower()
            if response.status_code == 401 and authenticated and self.username:
                self._check_cancelled()
                retry_auth: HTTPBasicAuth | HTTPDigestAuth | None = None
                if "digest" in challenge:
                    self._http_auth_mode = "digest"
                    retry_auth = HTTPDigestAuth(self.username, self.password)
                elif "basic" in challenge:
                    self._http_auth_mode = "basic"
                    retry_auth = HTTPBasicAuth(self.username, self.password)
                if retry_auth is not None:
                    # Generate a brand-new SOAP envelope so WS-Security Nonce is never replayed.
                    response = self.session.post(
                        url,
                        data=self._envelope(body, authenticated=True),
                        headers=headers,
                        timeout=self._request_timeout,
                        auth=retry_auth,
                    )
                    self._last_http_date = response.headers.get("Date", "") or self._last_http_date
        except OnvifCancelledError:
            raise
        except requests.RequestException as exc:
            raise OnvifError(f"连接失败：{exc}") from exc

        if response.status_code in (401, 403):
            if (
                authenticated
                and _retry_clock
                and not self._clock_synced_from_utc
                and self._sync_clock_from_http_date(self._last_http_date)
            ):
                return self._post(
                    url, action, body, authenticated=authenticated, _retry_clock=False
                )
            raise OnvifAuthenticationError(
                "认证失败，请检查用户名、密码或摄像头 ONVIF 用户权限"
            )
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            snippet = response.text[:160].strip()
            raise OnvifError(
                f"设备返回了无法解析的内容（HTTP {response.status_code}）：{snippet}"
            ) from exc

        fault = first_descendant(root, "Fault")
        if fault is not None:
            reason = descendant_text(fault, "Text") or descendant_text(fault, "Reason")
            code = descendant_text(fault, "Value") or descendant_text(fault, "Code")
            message = (
                " / ".join(part for part in (code, reason) if part) or "未知 SOAP Fault"
            )
            lowered = message.lower()
            if any(key in lowered for key in AUTH_FAULT_KEYWORDS):
                if (
                    authenticated
                    and _retry_clock
                    and not self._clock_synced_from_utc
                    and self._sync_clock_from_http_date(self._last_http_date)
                ):
                    return self._post(
                        url,
                        action,
                        body,
                        authenticated=authenticated,
                        _retry_clock=False,
                    )
                raise OnvifAuthenticationError(f"认证失败：{message}")
            raise OnvifError(f"ONVIF 错误：{message}")
        if not response.ok:
            raise OnvifError(f"ONVIF 请求失败：HTTP {response.status_code}")
        return root

    def _normalize_advertised_url(self, advertised_url: str) -> str:
        """Make relative or placeholder-host service addresses usable."""

        candidate = urljoin(self.device_service_url, advertised_url)
        try:
            parsed = urlsplit(candidate)
            base = urlsplit(self.device_service_url)
            if parsed.hostname not in {"0.0.0.0", "127.0.0.1", "localhost"}:
                return candidate
            if not base.hostname:
                return candidate
            host = f"[{base.hostname}]" if ":" in base.hostname else base.hostname
            if parsed.port:
                host = f"{host}:{parsed.port}"
            return urlunsplit(
                (
                    parsed.scheme or base.scheme,
                    host,
                    parsed.path,
                    parsed.query,
                    parsed.fragment,
                )
            )
        except ValueError:
            return candidate

    def synchronize_clock(self) -> None:
        self._last_http_date = ""
        try:
            root = self._post(
                self.device_service_url,
                f"{DEVICE_NS}/GetSystemDateAndTime",
                "<tds:GetSystemDateAndTime/>",
                authenticated=False,
            )
        except OnvifCancelledError:
            raise
        except OnvifError:
            self._sync_clock_from_http_date(self._last_http_date)
            return
        utc_block = first_descendant(root, "UTCDateTime")
        if utc_block is None:
            self._sync_clock_from_http_date(self._last_http_date)
            return
        date = child(utc_block, "Date")
        clock = child(utc_block, "Time")
        try:
            device_time = datetime(
                safe_int(child_text(date, "Year")),
                safe_int(child_text(date, "Month")),
                safe_int(child_text(date, "Day")),
                safe_int(child_text(clock, "Hour")),
                safe_int(child_text(clock, "Minute")),
                safe_int(child_text(clock, "Second")),
                tzinfo=timezone.utc,
            )
        except ValueError:
            self._sync_clock_from_http_date(self._last_http_date)
            return
        self.clock_offset = device_time - datetime.now(timezone.utc)
        self._clock_synced_from_utc = True

    def get_device_information(self) -> DeviceInformation:
        root = self._post(
            self.device_service_url,
            f"{DEVICE_NS}/GetDeviceInformation",
            "<tds:GetDeviceInformation/>",
        )
        response = first_descendant(root, "GetDeviceInformationResponse")
        if response is None:
            response = root
        return DeviceInformation(
            manufacturer=descendant_text(response, "Manufacturer"),
            model=descendant_text(response, "Model"),
            firmware_version=descendant_text(response, "FirmwareVersion"),
            serial_number=descendant_text(response, "SerialNumber"),
            hardware_id=descendant_text(response, "HardwareId"),
        )

    def get_media_service_url(self) -> str:
        try:
            root = self._post(
                self.device_service_url,
                f"{DEVICE_NS}/GetServices",
                "<tds:GetServices><tds:IncludeCapability>false</tds:IncludeCapability></tds:GetServices>",
            )
            service_urls: dict[str, str] = {}
            for service in descendants(root, "Service"):
                namespace = child_text(service, "Namespace")
                url = child_text(service, "XAddr")
                if namespace and url:
                    service_urls[namespace.rstrip("/")] = url
            self.service_urls = service_urls

            media1_url = service_urls.get(MEDIA_NS.rstrip("/"), "")
            if media1_url:
                self.media1_fallback_url = self._normalize_advertised_url(media1_url)
            for namespace in (MEDIA2_NS, MEDIA_NS):
                url = service_urls.get(namespace.rstrip("/"))
                if url:
                    self.media_namespace = namespace
                    self.media_service_url = self._normalize_advertised_url(url)
                    return self.media_service_url
        except OnvifAuthenticationError:
            raise
        except OnvifError:
            pass

        root = self._post(
            self.device_service_url,
            f"{DEVICE_NS}/GetCapabilities",
            "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>",
        )
        capabilities = first_descendant(root, "Capabilities")
        self._record_capability_xaddrs(capabilities)
        media = child(capabilities, "Media")
        url = child_text(media, "XAddr")
        if url:
            self.media_namespace = MEDIA_NS
            self.media_service_url = self._normalize_advertised_url(url)
            return self.media_service_url
        raise OnvifError("设备未公布 ONVIF Media/Media2 服务，无法读取视频 Profile")

    def get_profiles(self, media_url: str | None = None) -> list[StreamProfile]:
        media_url = media_url or self.media_service_url or self.get_media_service_url()
        is_media2 = self.media_namespace == MEDIA2_NS
        namespace = MEDIA2_NS if is_media2 else MEDIA_NS
        body = (
            "<tr2:GetProfiles><tr2:Type>All</tr2:Type></tr2:GetProfiles>"
            if is_media2
            else "<trt:GetProfiles/>"
        )
        root = self._post(media_url, f"{namespace}/GetProfiles", body)
        parsed: list[tuple[bool, bool, StreamProfile]] = []
        for node in descendants(root, "Profiles"):
            token = node.attrib.get("token", "")
            if not token:
                continue
            if is_media2:
                configurations = child(node, "Configurations")
                source = child(configurations, "VideoSource")
                encoder = child(configurations, "VideoEncoder")
                ptz_config = child(configurations, "PTZ")
            else:
                source = child(node, "VideoSourceConfiguration")
                encoder = child(node, "VideoEncoderConfiguration")
                ptz_config = child(node, "PTZConfiguration")
            ptz_token = (
                ptz_config.attrib.get("token", "").strip()
                if ptz_config is not None
                else ""
            )
            resolution = child(encoder, "Resolution")
            rate_control = child(encoder, "RateControl")
            encoding = child_text(encoder, "Encoding") or (
                encoder.attrib.get("Encoding", "") if encoder is not None else ""
            )
            profile = StreamProfile(
                token=token,
                profile_name=child_text(node, "Name") or token,
                source_token=child_text(source, "SourceToken"),
                source_config_name=child_text(source, "Name"),
                encoder_name=child_text(encoder, "Name"),
                encoding=encoding,
                width=safe_int(child_text(resolution, "Width")),
                height=safe_int(child_text(resolution, "Height")),
                frame_rate=safe_float(child_text(rate_control, "FrameRateLimit")),
                bitrate_kbps=safe_int(child_text(rate_control, "BitrateLimit")),
                ptz_config_token=ptz_token,
            )
            parsed.append((encoder is not None, source is not None, profile))
        if not parsed:
            raise OnvifError("Media 服务没有返回任何视频 Profile")
        if any(has_encoder for has_encoder, _, _ in parsed):
            profiles = [
                profile
                for has_encoder, has_source, profile in parsed
                if has_encoder or has_source
            ]
        else:
            profiles = [profile for _, _, profile in parsed]
        return profiles

    def get_stream_uri(self, profile_token: str, media_url: str | None = None) -> str:
        media_url = media_url or self.media_service_url or self.get_media_service_url()
        if self.media_namespace == MEDIA2_NS:
            body = f"""
<tr2:GetStreamUri>
 <tr2:Protocol>RTSP</tr2:Protocol>
 <tr2:ProfileToken>{escape(profile_token)}</tr2:ProfileToken>
</tr2:GetStreamUri>"""
            action = f"{MEDIA2_NS}/GetStreamUri"
        else:
            body = f"""
<trt:GetStreamUri>
 <trt:StreamSetup>
  <tt:Stream>RTP-Unicast</tt:Stream>
  <tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport>
 </trt:StreamSetup>
 <trt:ProfileToken>{escape(profile_token)}</trt:ProfileToken>
</trt:GetStreamUri>"""
            action = f"{MEDIA_NS}/GetStreamUri"
        root = self._post(media_url, action, body)
        if self.media_namespace == MEDIA2_NS:
            uri = descendant_text(first_descendant(root, "GetStreamUriResponse"), "Uri")
        else:
            uri = descendant_text(first_descendant(root, "MediaUri"), "Uri")
        if not uri:
            raise OnvifError("设备没有为该 Profile 返回 RTSP URI")
        return self._normalize_advertised_url(uri)

    def _populate_stream_uris(
        self, streams: list[StreamProfile], media_url: str
    ) -> None:
        for stream in streams:
            self._check_cancelled()
            try:
                stream.rtsp_uri = self.get_stream_uri(stream.token, media_url)
            except OnvifCancelledError:
                raise
            except OnvifError as exc:
                stream.error = str(exc)

    def read_details(
        self,
        discovery: DiscoveredDevice,
        cancel_event: Event | None = None,
    ) -> DeviceDetails:
        if cancel_event is not None:
            self.cancel_event = cancel_event
        self._check_cancelled()
        self.synchronize_clock()
        information = self.get_device_information()
        media_url = self.get_media_service_url()
        media_protocol = "Media2" if self.media_namespace == MEDIA2_NS else "Media1"
        try:
            streams = self.get_profiles(media_url)
            self._populate_stream_uris(streams, media_url)
        except OnvifCancelledError:
            raise
        except OnvifError:
            if self.media_namespace != MEDIA2_NS or not self.media1_fallback_url:
                raise
            self.media_namespace = MEDIA_NS
            self.media_service_url = self.media1_fallback_url
            media_url = self.media1_fallback_url
            media_protocol = "Media1"
            streams = self.get_profiles(media_url)
            self._populate_stream_uris(streams, media_url)
        else:
            if (
                self.media_namespace == MEDIA2_NS
                and self.media1_fallback_url
                and not any(stream.rtsp_uri for stream in streams)
            ):
                self.media_namespace = MEDIA_NS
                self.media_service_url = self.media1_fallback_url
                media_url = self.media1_fallback_url
                media_protocol = "Media1"
                streams = self.get_profiles(media_url)
                self._populate_stream_uris(streams, media_url)
        classify_streams(streams)
        ptz_url, imaging_url = self._safe_discover_ptz_services()
        return DeviceDetails(
            discovery=discovery,
            information=information,
            streams=streams,
            media_service_url=media_url,
            media_protocol=media_protocol,
            ptz_service_url=ptz_url,
            imaging_service_url=imaging_url,
        )

    def _safe_discover_ptz_services(self) -> tuple[str, str]:
        """PTZ/Imaging discovery is optional: it must never break read_details."""
        try:
            return self.discover_ptz_services()
        except OnvifCancelledError:
            raise
        except Exception:  # noqa: BLE001 - optional capability, keep details usable
            return "", ""

    def _fetch_capability_xaddrs(self) -> dict[str, str]:
        root = self._post(
            self.device_service_url,
            f"{DEVICE_NS}/GetCapabilities",
            "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>",
        )
        self._record_capability_xaddrs(first_descendant(root, "Capabilities"))
        return self._capability_xaddrs

    def _record_capability_xaddrs(self, capabilities: ET.Element | None) -> None:
        for name in ("PTZ", "Imaging"):
            url = child_text(child(capabilities, name), "XAddr")
            if url:
                self._capability_xaddrs[name] = url
        self._capabilities_loaded = True

    def discover_ptz_services(self) -> tuple[str, str]:
        """Return ``(ptz_service_url, imaging_service_url)``; "" when unsupported.

        Reuses the GetServices/GetCapabilities answers collected while locating the
        Media service and only issues an extra GetCapabilities request when the
        GetServices catalogue did not advertise PTZ or Imaging.
        """
        services = self.service_urls or {}
        ptz_url = services.get(PTZ_NS, "")
        imaging_url = services.get(IMAGING_NS, "")
        if not (ptz_url and imaging_url) and (
            self._capabilities_loaded or self.service_urls is not None
        ):
            capabilities = self._capability_xaddrs
            if not self._capabilities_loaded:
                try:
                    capabilities = self._fetch_capability_xaddrs()
                except OnvifCancelledError:
                    raise
                except OnvifError:
                    capabilities = {}
            ptz_url = ptz_url or capabilities.get("PTZ", "")
            imaging_url = imaging_url or capabilities.get("Imaging", "")
        self.ptz_service_url = self._normalize_advertised_url(ptz_url) if ptz_url else ""
        self.imaging_service_url = (
            self._normalize_advertised_url(imaging_url) if imaging_url else ""
        )
        return self.ptz_service_url, self.imaging_service_url
