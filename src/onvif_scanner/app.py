from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication

from .ui import MainWindow


def build_app_icon() -> QIcon:
    """Render a crisp vector-style application icon across all platforms."""
    pixmap = QPixmap(256, 256)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    bg = QLinearGradient(0, 0, 256, 256)
    bg.setColorAt(0.0, QColor("#0f172a"))
    bg.setColorAt(1.0, QColor("#1e293b"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(bg)
    painter.drawRoundedRect(QRectF(12, 12, 232, 232), 54, 54)

    # Subtle 2x2 camera wall grid motif inside the frame
    grid_pen = QPen(QColor(148, 163, 184, 70), 4)
    painter.setPen(grid_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(44, 44, 168, 168), 26, 26)
    painter.drawLine(128, 44, 128, 212)
    painter.drawLine(44, 128, 212, 128)

    # Center ocean-blue lens ring
    lens_grad = QLinearGradient(82, 82, 174, 174)
    lens_grad.setColorAt(0.0, QColor("#38bdf8"))
    lens_grad.setColorAt(1.0, QColor("#1672e8"))
    painter.setPen(QPen(QColor("#0f172a"), 10))
    painter.setBrush(lens_grad)
    painter.drawEllipse(QRectF(80, 80, 96, 96))

    # Inner dark aperture + specular highlight + live status dot
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0b1220"))
    painter.drawEllipse(QRectF(104, 104, 48, 48))
    painter.setBrush(QColor("#7dd3fc"))
    painter.drawEllipse(QRectF(112, 111, 14, 14))
    painter.setBrush(QColor("#22c55e"))
    painter.drawEllipse(QRectF(176, 56, 20, 20))

    painter.end()
    return QIcon(pixmap)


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
