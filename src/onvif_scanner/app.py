from __future__ import annotations

import sys
import traceback

from PySide6.QtWidgets import QApplication

from .branding import build_app_icon
from .ui import MainWindow

__all__ = ["build_app_icon", "install_exception_hook", "main"]


def install_exception_hook(window: MainWindow) -> None:
    """Route uncaught exceptions from Qt slots into the runtime log.

    Without this, an unexpected error inside a slot is only printed to a
    console that packaged (windowed) builds don't have, and the user sees a
    silently half-finished action.
    """
    previous = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb) -> None:  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc_value, exc_tb)
            return
        traceback.print_exception(exc_type, exc_value, exc_tb)
        try:
            window.log(
                f"内部错误：{exc_type.__name__}: {exc_value}",
                level="ERR",
                category="system",
            )
            window.show_toast("发生内部错误，详情已记录到运行日志", "error")
        except Exception:  # noqa: BLE001 - never raise from the hook itself
            pass

    sys.excepthook = _hook


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ONVIF 摄像头扫描器")
    app.setOrganizationName("Local Tools")
    app.setApplicationDisplayName("ONVIF Deck · 设备工作台")
    app.setStyle("Fusion")
    app.setWindowIcon(build_app_icon())
    window = MainWindow()
    install_exception_hook(window)
    window.show()
    window.start_background_services()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
