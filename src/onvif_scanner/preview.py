from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage


def uri_with_credentials(uri: str, username: str, password: str) -> str:
    if not username:
        return uri
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except ValueError:
        return uri
    if not parsed.hostname:
        return uri
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    if port:
        host = f"{host}:{port}"
    userinfo = f"{quote(username, safe='')}:{quote(password, safe='')}@"
    return urlunsplit(
        (parsed.scheme, userinfo + host, parsed.path, parsed.query, parsed.fragment)
    )


def safe_display_uri(uri: str) -> str:
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except ValueError:
        return uri
    if not parsed.hostname or parsed.username is None:
        return uri
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    if port:
        host = f"{host}:{port}"
    netloc = f"{parsed.username}:***@{host}"
    return urlunsplit(
        (parsed.scheme, netloc, parsed.path, parsed.query, parsed.fragment)
    )


def _should_fallback_to_udp(stderr_text: str) -> bool:
    lowered = stderr_text.lower()
    return "461" in lowered or "unsupported transport" in lowered


_USERINFO_RE = re.compile(r"(?i)\b(rtsps?|https?)://([^/\s@]+)@")


def _redact_userinfo(text: str) -> str:
    """Mask credentials in any URL embedded in free-form FFmpeg output."""

    def _mask(match: re.Match[str]) -> str:
        user = match.group(2).split(":", 1)[0]
        return f"{match.group(1)}://{user}:***@"

    return _USERINFO_RE.sub(_mask, text)


_FFMPEG_ERROR_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("401", "unauthorized", "authorization failed"), "RTSP 认证失败，请检查账号密码"),
    (("403", "forbidden"), "设备拒绝访问该码流（权限不足）"),
    (("404", "not found"), "码流路径不存在"),
    (("connection refused",), "连接被拒绝，RTSP 端口可能未开放"),
    (("timed out", "timeout"), "连接超时，请检查网络连通性"),
    (("no route to host", "network is unreachable"), "网络不可达"),
    (("453", "not enough bandwidth"), "设备带宽或连接数已满"),
)


def _humanize_ffmpeg_error(stderr_text: str) -> str:
    lowered = stderr_text.lower()
    for keywords, hint in _FFMPEG_ERROR_HINTS:
        if any(keyword in lowered for keyword in keywords):
            return hint
    return ""


class PreviewThread(QThread):
    frame_ready = Signal(QImage)
    preview_error = Signal(str)
    preview_state = Signal(str)
    stats_ready = Signal(int, int, float)

    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        parent: object | None = None,
        *,
        max_width: int = 1280,
        max_fps: float = 20.0,
    ) -> None:
        super().__init__(parent)
        self.uri = uri_with_credentials(uri, username, password)
        self.max_width = max(320, int(max_width))
        self.max_fps = max(1.0, float(max_fps))
        self._process: subprocess.Popen[bytes] | None = None
        self._process_lock = threading.Lock()

    def stop(self) -> None:
        """Interrupt decoding and force an FFmpeg child out of a blocked connect/read."""

        self.requestInterruption()
        with self._process_lock:
            process = self._process
        if process and process.poll() is None:
            with suppress(OSError):
                process.terminate()

    @staticmethod
    def _ffmpeg_executable() -> str:
        discovered = shutil.which("ffmpeg")
        if discovered:
            return discovered
        for candidate in (
            "/opt/homebrew/bin/ffmpeg",
            "/usr/local/bin/ffmpeg",
            "C:/ffmpeg/bin/ffmpeg.exe",
        ):
            if Path(candidate).is_file():
                return candidate
        try:
            import imageio_ffmpeg

            bundled = imageio_ffmpeg.get_ffmpeg_exe()
            if Path(bundled).is_file():
                return bundled
        except (ImportError, RuntimeError, OSError):
            pass
        return ""

    def _build_ffmpeg_command(self, executable: str, transport: str) -> list[str]:
        return [
            executable,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            "-rtsp_transport",
            transport,
            "-i",
            self.uri,
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-vf",
            f"scale={self.max_width}:-2:force_original_aspect_ratio=decrease",
            "-q:v",
            "5",
            "-f",
            "image2pipe",
            "-vcodec",
            "mjpeg",
            "pipe:1",
        ]

    def run(self) -> None:
        ffmpeg = self._ffmpeg_executable()
        if ffmpeg:
            self._run_ffmpeg(ffmpeg)
        else:
            self._run_opencv()

    def _run_ffmpeg(self, executable: str) -> None:
        received_frame, returncode, stderr_text = self._stream_ffmpeg_once(
            executable, "tcp"
        )
        if (
            not received_frame
            and not self.isInterruptionRequested()
            and _should_fallback_to_udp(stderr_text)
        ):
            self.preview_state.emit("切换 RTSP/UDP 重试…")
            received_frame, returncode, stderr_text = self._stream_ffmpeg_once(
                executable, "udp"
            )

        if self.isInterruptionRequested():
            return
        if not received_frame:
            lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
            message = lines[-1] if lines else "设备未返回视频帧"
            message = message.replace(self.uri, safe_display_uri(self.uri))
            message = _redact_userinfo(message)
            hint = _humanize_ffmpeg_error(stderr_text)
            if hint:
                message = f"{hint}（{message}）"
            self.preview_error.emit(f"RTSP 连接失败：{message}")
        elif returncode not in (0, None):
            self.preview_error.emit("视频流已中断")

    def _stream_ffmpeg_once(
        self, executable: str, transport: str
    ) -> tuple[bool, int | None, str]:
        command = self._build_ffmpeg_command(executable, transport)
        label = transport.upper()
        self.preview_state.emit(f"正在连接 RTSP/{label}…")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
            )
        except OSError as exc:
            return False, -1, f"无法启动 FFmpeg：{exc}"

        with self._process_lock:
            self._process = process

        stderr_lines: deque[str] = deque(maxlen=24)

        def _drain_stderr() -> None:
            pipe = process.stderr
            if pipe is None:
                return
            try:
                for raw_line in iter(pipe.readline, b""):
                    decoded = raw_line.decode("utf-8", errors="replace").strip()
                    if decoded:
                        stderr_lines.append(decoded)
            except (OSError, ValueError):
                pass

        stderr_thread = threading.Thread(
            target=_drain_stderr, name="onvif-ffmpeg-stderr", daemon=True
        )
        stderr_thread.start()

        buffer = bytearray()
        received_frame = False
        min_interval = 1.0 / self.max_fps
        last_emit = 0.0
        fps_window_start = time.monotonic()
        frames_in_window = 0
        last_width = 0
        last_height = 0
        try:
            if process.stdout is None:
                return False, -1, "FFmpeg 没有创建视频输出管道"
            stdout_fd = process.stdout.fileno()
            while not self.isInterruptionRequested():
                chunk = os.read(stdout_fd, 65536)
                if not chunk:
                    break
                buffer.extend(chunk)
                while not self.isInterruptionRequested():
                    start = buffer.find(b"\xff\xd8")
                    if start < 0:
                        if len(buffer) > 1024 * 1024:
                            del buffer[:-2]
                        break
                    end = buffer.find(b"\xff\xd9", start + 2)
                    if end < 0:
                        if start:
                            del buffer[:start]
                        break
                    now = time.monotonic()
                    if received_frame and (now - last_emit) < min_interval:
                        del buffer[: end + 2]
                        continue
                    jpeg = bytes(buffer[start : end + 2])
                    del buffer[: end + 2]
                    image = QImage.fromData(jpeg, "JPG")
                    if image.isNull():
                        continue
                    last_emit = now
                    last_width = image.width()
                    last_height = image.height()
                    frames_in_window += 1
                    if not received_frame:
                        received_frame = True
                        fps_window_start = now
                        self.preview_state.emit(f"预览中 · {label}")
                        self.stats_ready.emit(last_width, last_height, 0.0)
                    elif now - fps_window_start >= 1.0:
                        elapsed = max(0.001, now - fps_window_start)
                        measured_fps = frames_in_window / elapsed
                        self.stats_ready.emit(last_width, last_height, measured_fps)
                        frames_in_window = 0
                        fps_window_start = now
                    self.frame_ready.emit(image)
        except OSError:
            pass
        finally:
            if process.poll() is None:
                with suppress(OSError):
                    process.terminate()
                try:
                    process.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    with suppress(OSError):
                        process.kill()
                    with suppress(subprocess.TimeoutExpired, OSError):
                        process.wait(timeout=1.0)
            if process.stdout is not None:
                with suppress(OSError):
                    process.stdout.close()
            if process.stderr is not None:
                with suppress(OSError):
                    process.stderr.close()
            stderr_thread.join(timeout=0.5)
            with self._process_lock:
                self._process = None

        return received_frame, process.returncode, "\n".join(stderr_lines)

    def _run_opencv(self) -> None:
        try:
            import cv2
        except ImportError:
            self.preview_error.emit("缺少 opencv-python，无法启动 RTSP 预览")
            return

        os.environ.setdefault(
            "OPENCV_FFMPEG_CAPTURE_OPTIONS",
            "rtsp_transport;tcp|stimeout;5000000",
        )
        self.preview_state.emit("正在连接 RTSP（OpenCV）…")
        try:
            params: list[int] = []
            if hasattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC"):
                params += [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 6000]
            if hasattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC"):
                params += [cv2.CAP_PROP_READ_TIMEOUT_MSEC, 4000]
            capture = cv2.VideoCapture(self.uri, cv2.CAP_FFMPEG, params)
        except (cv2.error, TypeError):
            capture = cv2.VideoCapture(self.uri, cv2.CAP_FFMPEG)

        if not capture.isOpened():
            capture.release()
            self.preview_error.emit(
                "RTSP 连接失败，请检查账号、网络和摄像头的 RTSP 服务"
            )
            return

        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self.preview_state.emit("预览中 · OpenCV")
        failures = 0
        last_emit = 0.0
        try:
            while not self.isInterruptionRequested():
                ok, frame = capture.read()
                if not ok:
                    failures += 1
                    if failures >= 20:
                        self.preview_error.emit("视频流已中断")
                        break
                    self.msleep(30)
                    continue
                failures = 0
                now = time.monotonic()
                if now - last_emit < 1 / 30:
                    continue
                last_emit = now
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                height, width, channels = rgb.shape
                image = QImage(
                    rgb.data,
                    width,
                    height,
                    channels * width,
                    QImage.Format.Format_RGB888,
                ).copy()
                self.frame_ready.emit(image)
        finally:
            capture.release()
