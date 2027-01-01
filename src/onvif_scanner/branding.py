"""Vector brand mark for ONVIF Deck.

The same painter routine drives the runtime window icon, the sidebar mark and
the packaged application icons (``scripts/build_icons.py``), so every surface
stays pixel-consistent and crisp at any size.

Concept: a camera lens ("ONVIF") seated on a 2x2 monitoring wall ("Deck").
Graphite squircle, signal-teal lens ring, one live tile lit in amber.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

BRAND_TEAL = "#2dd4bf"
BRAND_SKY = "#38bdf8"
BRAND_AMBER = "#fbbf24"
BRAND_INK = "#0b1118"


def _squircle(rect: QRectF, radius_ratio: float = 0.225) -> QPainterPath:
    path = QPainterPath()
    radius = rect.width() * radius_ratio
    path.addRoundedRect(rect, radius, radius)
    return path


def paint_logo(painter: QPainter, rect: QRectF, *, with_plate: bool = True) -> None:
    """Paint the logo into ``rect`` (should be square).

    ``with_plate`` draws the graphite squircle background; disable it to draw
    just the glyph on an existing dark surface.
    """
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    s = rect.width()
    x0, y0 = rect.x(), rect.y()

    def p(fx: float, fy: float) -> QPointF:
        return QPointF(x0 + fx * s, y0 + fy * s)

    def r(fx: float, fy: float, fw: float, fh: float) -> QRectF:
        return QRectF(x0 + fx * s, y0 + fy * s, fw * s, fh * s)

    if with_plate:
        plate = _squircle(rect)
        bg = QLinearGradient(p(0.0, 0.0), p(1.0, 1.0))
        bg.setColorAt(0.0, QColor("#1b2733"))
        bg.setColorAt(0.55, QColor("#111a23"))
        bg.setColorAt(1.0, QColor("#080d12"))
        painter.fillPath(plate, bg)
        # soft top sheen
        sheen = QLinearGradient(p(0.5, 0.0), p(0.5, 0.55))
        sheen.setColorAt(0.0, QColor(255, 255, 255, 34))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillPath(plate, sheen)
        painter.setPen(QPen(QColor(255, 255, 255, 28), max(1.0, s * 0.006)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inset = s * 0.003
        painter.drawPath(_squircle(rect.adjusted(inset, inset, -inset, -inset)))

    # --- 2x2 monitoring wall ---
    gap = 0.035
    tile = (0.62 - gap) / 2
    left, top = 0.19, 0.19
    tile_radius = s * 0.045
    tiles = [
        (left, top),
        (left + tile + gap, top),
        (left, top + tile + gap),
        (left + tile + gap, top + tile + gap),
    ]
    for idx, (fx, fy) in enumerate(tiles):
        rr = r(fx, fy, tile, tile)
        grad = QLinearGradient(rr.topLeft(), rr.bottomRight())
        if idx == 1:  # the "live" tile
            grad.setColorAt(0.0, QColor(251, 191, 36, 210))
            grad.setColorAt(1.0, QColor(245, 158, 11, 120))
        else:
            grad.setColorAt(0.0, QColor(148, 163, 184, 70))
            grad.setColorAt(1.0, QColor(100, 116, 139, 34))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawRoundedRect(rr, tile_radius, tile_radius)

    # --- lens: dark cut-out ring so the lens "sits" on the wall ---
    center = p(0.5, 0.5)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0d141b"))
    painter.drawEllipse(center, s * 0.235, s * 0.235)

    ring = QLinearGradient(p(0.3, 0.28), p(0.72, 0.74))
    ring.setColorAt(0.0, QColor(BRAND_TEAL))
    ring.setColorAt(1.0, QColor("#0ea5e9"))
    painter.setBrush(ring)
    painter.drawEllipse(center, s * 0.195, s * 0.195)

    # glass
    glass = QRadialGradient(p(0.46, 0.45), s * 0.16)
    glass.setColorAt(0.0, QColor("#1d3a4a"))
    glass.setColorAt(0.6, QColor("#0b1620"))
    glass.setColorAt(1.0, QColor("#05090d"))
    painter.setBrush(glass)
    painter.drawEllipse(center, s * 0.145, s * 0.145)

    # aperture ring (dropped at tiny sizes where it would just be noise)
    tiny = s < 40
    if not tiny:
        painter.setPen(QPen(QColor(45, 212, 191, 120), max(1.0, s * 0.012)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, s * 0.085, s * 0.085)

    # pupil + highlights
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#020407"))
    painter.drawEllipse(center, s * 0.055, s * 0.055)
    painter.setBrush(QColor(255, 255, 255, 215))
    painter.drawEllipse(p(0.445, 0.44), s * 0.024, s * 0.024)
    if not tiny:
        painter.setBrush(QColor(255, 255, 255, 90))
        painter.drawEllipse(p(0.555, 0.565), s * 0.012, s * 0.012)

    # live indicator
    painter.setBrush(QColor(BRAND_INK))
    painter.drawEllipse(p(0.785, 0.215), s * 0.062, s * 0.062)
    painter.setBrush(QColor("#22c55e"))
    painter.drawEllipse(p(0.785, 0.215), s * 0.04, s * 0.04)
    painter.restore()


def render_logo_image(size: int, *, margin_ratio: float = 0.0) -> QImage:
    """Render the logo to an ARGB image. ``margin_ratio`` adds transparent
    padding (macOS icons use ~10% so the squircle matches system icons)."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    margin = size * margin_ratio
    paint_logo(painter, QRectF(margin, margin, size - 2 * margin, size - 2 * margin))
    painter.end()
    return image


def build_app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        icon.addPixmap(QPixmap.fromImage(render_logo_image(size, margin_ratio=0.04)))
    return icon
