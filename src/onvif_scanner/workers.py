from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from threading import Condition, Event, Lock, Thread
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal

from .client import OnvifCancelledError, OnvifClient
from .discovery import discover_devices
from .models import DeviceDetails, DiscoveredDevice
from .ptz import PtzController


class DiscoveryThread(QThread):
    device_found = Signal(object)
    scan_error = Signal(str)
    scan_complete = Signal(int)

    def __init__(self, timeout: float, parent: object | None = None) -> None:
        super().__init__(parent)
        self.timeout = timeout
        self._stop_event = Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            results = discover_devices(
                self.timeout,
                stop_event=self._stop_event,
                on_device=self.device_found.emit,
            )
            self.scan_complete.emit(len(results))
        except Exception as exc:  # noqa: BLE001 - must report any worker failure to Qt
            self.scan_error.emit(str(exc))


class DeviceQueryThread(QThread):
    query_complete = Signal(object)
    query_error = Signal(object, str)

    def __init__(
        self,
        device: DiscoveredDevice,
        username: str,
        password: str,
        parent: object | None = None,
    ) -> None:
        super().__init__(parent)
        self.device = device
        self.username = username
        self.password = password
        self._cancel_event = Event()

    def stop(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            with OnvifClient(
                self.device.device_service_url,
                username=self.username,
                password=self.password,
                cancel_event=self._cancel_event,
            ) as client:
                details: DeviceDetails = client.read_details(
                    self.device, cancel_event=self._cancel_event
                )
            if not self._cancel_event.is_set():
                self.query_complete.emit(details)
        except OnvifCancelledError:
            return
        except Exception as exc:  # noqa: BLE001 - must report any worker failure to Qt
            if not self._cancel_event.is_set():
                self.query_error.emit(self.device, str(exc))


@dataclass(slots=True)
class _PtzCommand:
    kind: str
    args: tuple[Any, ...] = ()


# Commands that cancel any queued continuous motion of the same group.
_MOTION_STOPS = {"stop": "move", "focus_stop": "focus"}
_SAFETY_KINDS = frozenset(_MOTION_STOPS)


class PtzWorker(QObject):
    """Serialises PTZ/focus/preset commands for one device on a background thread.

    All public methods are non-blocking and safe to call from the GUI thread.
    Consecutive pending ``move`` (or ``focus``) commands collapse to the latest
    one, while ``stop``/``focus_stop`` always reach the device: queued motions
    before them are dropped. ``move``/``stop``/``focus`` succeed silently;
    preset/home operations report ``command_ok`` with a short Chinese message.
    """

    presets_ready = Signal(list)
    command_failed = Signal(str)
    command_ok = Signal(str)

    def __init__(
        self,
        device_service_url: str,
        username: str,
        password: str,
        ptz_service_url: str,
        imaging_service_url: str,
        parent: QObject | None = None,
        *,
        controller_factory: Callable[[], PtzController] | None = None,
    ) -> None:
        super().__init__(parent)
        self.device_service_url = device_service_url
        self._username = username
        self._password = password
        self.ptz_service_url = ptz_service_url
        self.imaging_service_url = imaging_service_url
        # Optional ContinuousMove Timeout (seconds) as a safety net; None = omit.
        self.move_timeout_s: float | None = None
        self._factory = controller_factory
        self._queue: deque[_PtzCommand] = deque()
        self._cond = Condition()
        self._emit_lock = Lock()
        self._cancel_event = Event()
        self._closed = False
        self._emit_enabled = True
        self._thread: Thread | None = None
        self._controller: PtzController | None = None

    # ------------------------------------------------------------------ public API
    def move(self, profile_token: str, pan: float, tilt: float, zoom: float) -> None:
        self._enqueue(_PtzCommand("move", (profile_token, pan, tilt, zoom)))

    def stop(self, profile_token: str) -> None:
        self._enqueue(_PtzCommand("stop", (profile_token,)))

    def focus(self, video_source_token: str, speed: float) -> None:
        self._enqueue(_PtzCommand("focus", (video_source_token, speed)))

    def focus_stop(self, video_source_token: str) -> None:
        self._enqueue(_PtzCommand("focus_stop", (video_source_token,)))

    def goto_preset(self, profile_token: str, token: str) -> None:
        self._enqueue(_PtzCommand("goto_preset", (profile_token, token)))

    def set_preset(self, profile_token: str, name: str) -> None:
        self._enqueue(_PtzCommand("set_preset", (profile_token, name)))

    def remove_preset(self, profile_token: str, token: str) -> None:
        self._enqueue(_PtzCommand("remove_preset", (profile_token, token)))

    def refresh_presets(self, profile_token: str) -> None:
        self._enqueue(_PtzCommand("refresh_presets", (profile_token,)))

    def goto_home(self, profile_token: str) -> None:
        self._enqueue(_PtzCommand("goto_home", (profile_token,)))

    def set_home(self, profile_token: str) -> None:
        self._enqueue(_PtzCommand("set_home", (profile_token,)))

    @property
    def is_shut_down(self) -> bool:
        return self._closed

    def pending_commands(self) -> list[str]:
        with self._cond:
            return [command.kind for command in self._queue]

    def shutdown(self, timeout: float = 1.5) -> None:
        """Stop the worker thread; pending stop commands are still delivered.

        Safe to call repeatedly. After it returns no further signals are emitted.
        """
        with self._cond:
            already_closed = self._closed
            self._closed = True
            # Keep only safety stops so a moving camera is never left running.
            kept = [cmd for cmd in self._queue if cmd.kind in _SAFETY_KINDS]
            self._queue.clear()
            self._queue.extend(kept)
            self._cond.notify_all()
            thread = self._thread
        with self._emit_lock:
            self._emit_enabled = False
        if already_closed and (thread is None or not thread.is_alive()):
            return
        if thread is not None and thread.is_alive():
            thread.join(max(0.0, timeout))
            if thread.is_alive():
                # Abort any further requests; the daemon thread closes the client.
                self._cancel_event.set()

    # ------------------------------------------------------------------ internals
    def _enqueue(self, command: _PtzCommand) -> None:
        with self._cond:
            if self._closed:
                return
            queue = self._queue
            if command.kind in ("move", "focus"):
                if queue and queue[-1].kind == command.kind:
                    queue[-1] = command
                else:
                    queue.append(command)
            elif command.kind in _MOTION_STOPS:
                motion = _MOTION_STOPS[command.kind]
                kept = [cmd for cmd in queue if cmd.kind != motion]
                queue.clear()
                queue.extend(kept)
                if not (queue and queue[-1] == command):
                    queue.append(command)
            else:
                queue.append(command)
            if self._thread is None:
                self._thread = Thread(
                    target=self._run, name="onvif-ptz-worker", daemon=True
                )
                self._thread.start()
            self._cond.notify()

    def _emit(self, signal: Any, *args: Any) -> None:
        with self._emit_lock:
            if not self._emit_enabled:
                return
            try:
                signal.emit(*args)
            except RuntimeError:
                # The underlying QObject was deleted without shutdown().
                self._emit_enabled = False

    def _make_controller(self) -> PtzController:
        if self._controller is None:
            if self._factory is not None:
                self._controller = self._factory()
            else:
                self._controller = PtzController(
                    self.device_service_url,
                    self._username,
                    self._password,
                    self.ptz_service_url,
                    self.imaging_service_url,
                    cancel_event=self._cancel_event,
                )
        return self._controller

    def _run(self) -> None:
        try:
            while True:
                with self._cond:
                    while not self._queue and not self._closed:
                        self._cond.wait()
                    if not self._queue:
                        return
                    command = self._queue.popleft()
                self._execute(command)
        finally:
            controller, self._controller = self._controller, None
            if controller is not None:
                try:
                    controller.close()
                except Exception:  # noqa: BLE001 - best effort cleanup
                    pass

    _FAILURE_LABELS = {
        "move": "云台转动",
        "stop": "云台停止",
        "focus": "对焦",
        "focus_stop": "停止对焦",
        "goto_preset": "转到预置位",
        "set_preset": "保存预置位",
        "remove_preset": "删除预置位",
        "refresh_presets": "读取预置位",
        "goto_home": "回到原点",
        "set_home": "设置原点",
    }

    def _execute(self, command: _PtzCommand) -> None:
        kind, args = command.kind, command.args
        try:
            controller = self._make_controller()
            if kind == "move":
                profile, pan, tilt, zoom = args
                controller.continuous_move(
                    profile, pan, tilt, zoom, timeout_s=self.move_timeout_s
                )
            elif kind == "stop":
                controller.stop(args[0])
            elif kind == "focus":
                controller.focus_move(args[0], args[1])
            elif kind == "focus_stop":
                controller.focus_stop(args[0])
            elif kind == "goto_preset":
                controller.goto_preset(args[0], args[1])
                self._emit(self.command_ok, f"已转到预置位 {args[1]}")
            elif kind == "set_preset":
                profile, name = args
                token = controller.set_preset(profile, name)
                self._emit(self.command_ok, f"已保存预置位 {name or token}")
                self._emit(self.presets_ready, controller.get_presets(profile))
            elif kind == "remove_preset":
                controller.remove_preset(args[0], args[1])
                self._emit(self.command_ok, f"已删除预置位 {args[1]}")
                self._emit(self.presets_ready, controller.get_presets(args[0]))
            elif kind == "refresh_presets":
                self._emit(self.presets_ready, controller.get_presets(args[0]))
            elif kind == "goto_home":
                controller.goto_home(args[0])
                self._emit(self.command_ok, "已回到原点位置")
            elif kind == "set_home":
                controller.set_home(args[0])
                self._emit(self.command_ok, "已将当前位置设为原点")
        except OnvifCancelledError:
            return
        except Exception as exc:  # noqa: BLE001 - must report any worker failure to Qt
            label = self._FAILURE_LABELS.get(kind, "PTZ 操作")
            self._emit(self.command_failed, f"{label}失败：{exc}")
