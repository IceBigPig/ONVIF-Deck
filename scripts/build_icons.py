"""Regenerate packaged application icons from the vector brand mark.

Outputs (committed to the repo so CI needs no extra dependencies):
  packaging/icons/onvif-deck.icns   macOS app bundle icon (16-1024 px)
  packaging/icons/onvif-deck.ico    Windows executable icon (16-256 px)
  packaging/icons/onvif-deck.png    1024 px master (Linux / README)
  docs/images/logo.png              256 px README logo

Usage:  pip install pillow && QT_QPA_PLATFORM=offscreen python scripts/build_icons.py
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from onvif_scanner.branding import render_logo_image  # noqa: E402


def _to_pil(size: int, margin: float) -> Image.Image:
    image = render_logo_image(size, margin_ratio=margin)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


def main() -> int:
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    out = ROOT / "packaging" / "icons"
    out.mkdir(parents=True, exist_ok=True)

    # macOS: Apple's grid leaves ~10% transparent margin around the squircle.
    mac_master = _to_pil(1024, 0.1)
    mac_master.save(out / "onvif-deck.icns", sizes=[(s, s) for s in (16, 32, 64, 128, 256, 512, 1024)])
    # Windows/Linux: fill more of the canvas, render each size natively.
    win_images = [_to_pil(s, 0.03) for s in (16, 24, 32, 48, 64, 128, 256)]
    win_images[-1].save(
        out / "onvif-deck.ico",
        sizes=[(im.width, im.height) for im in win_images],
        append_images=win_images[:-1],
    )
    _to_pil(1024, 0.03).save(out / "onvif-deck.png")
    _to_pil(256, 0.03).save(ROOT / "docs" / "images" / "logo.png")
    print("icons written to", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
