<div align="center">

<img src="docs/images/logo.png" width="112" alt="ONVIF Deck logo">

# ONVIF Deck

**A lightweight, cross-platform desktop workbench for ONVIF camera discovery, multi-lens stream diagnostics, and self-healing multi-view RTSP preview.**

[![CI](https://github.com/IceBigPig/ONVIF-Deck/actions/workflows/ci.yml/badge.svg)](https://github.com/IceBigPig/ONVIF-Deck/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/IceBigPig/ONVIF-Deck?color=14b8a6&label=Release)](https://github.com/IceBigPig/ONVIF-Deck/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10--3.13-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Qt](https://img.shields.io/badge/UI-PySide6%20%2F%20Qt6-41CD52?logo=qt&logoColor=white)](https://doc.qt.io/qtforpython-6/)
[![Platforms](https://img.shields.io/badge/Platform-macOS%20%7C%20Windows%20%7C%20Linux-0f172a)](https://github.com/IceBigPig/ONVIF-Deck/releases)
[![License](https://img.shields.io/github/license/IceBigPig/ONVIF-Deck)](LICENSE)

**English** · [简体中文](README.zh-CN.md)

</div>

![ONVIF Deck multi-view preview workspace](docs/images/preview.png)

> All screenshots use RFC 5737 documentation-only addresses (`192.0.2.x`) and synthetic scenes. No real camera, serial number, credential, or private footage is included in this repository.

## Why ONVIF Deck

Inspecting IP cameras on a local network usually means juggling legacy browser plugins, bloated vendor VMS suites, and hand-crafted RTSP strings in a terminal. **ONVIF Deck** brings the entire workflow into one clean, responsive desktop workspace:

- **Zero-plugin cross-platform setup**: Built with PySide6 and bundled FFmpeg—no browser extensions or heavyweight NVR services required.
- **Accurate multi-sensor grouping**: Profiles are grouped strictly by `VideoSourceToken`, preventing a low-resolution telephoto sensor from being misclassified as a wide-angle sub-stream.
- **Self-healing multi-view preview wall**: Built-in `TCP → UDP` fallback, frame-stall watchdogs, exponential-backoff auto-reconnect, and adaptive decode budgets keep long monitoring sessions stable.
- **OS-grade credential isolation**: Passwords live exclusively in your operating system's credential vault; RTSP URIs stay redacted on screen and are URL-encoded automatically when copied for external players.

## Key Capabilities

### 1. Network Discovery & Protocol Diagnostics
- **Multi-interface WS-Discovery**: Probes every active IPv4 NIC with an animated scan progress bar, stop control, and automatic retry of unread/failed devices on re-scan.
- **Guided manual onboarding**: Dedicated modal dialog with live normalized `Device Service URL` preview, optional alias, and optional per-camera credentials.
- **Canonical deduplication**: Merges manually added cameras and WS-Discovery responses via normalized service keys to prevent duplicate cards.
- **Hardened SOAP auth & fallback**: Generates a fresh 20-byte WS-Security nonce on every HTTP `401` retry (preventing nonce replay), compensates clock skew from the HTTP `Date` header, and automatically falls back from Media2 to Media1 when profiles fail or yield zero valid RTSP URIs.

### 2. Multi-Lens & Stream Classification
- **Per-sensor stream ranking**: Ranks resolution, bitrate, and frame rate strictly inside each `VideoSourceToken` to label main, sub, and auxiliary streams accurately.
- **Lens hints**: Surfaces wide, telephoto, panoramic, close-up, and thermal hints whenever profile/source/encoder metadata indicates them.
- **Channel-preserving switching**: Maximizing a tile or toggling `1 / 4 / 9` grids stays locked to the active sensor channel instead of jumping back to Channel 1.

### 3. Self-Healing RTSP Preview Wall
- **Full-bleed dark studio grid**: Responsive `1 / 4 / 9` view layout painted directly from `QImage` via `QPainter` with aspect-ratio preservation—eliminating expensive per-frame `QPixmap.scaled` allocations on the GUI thread.
- **Adaptive decode budget**: Caps decode at `1280px · 25 FPS` in 1-view/focus mode and `768px · 15 FPS` in multi-view grids (preferring sub-streams automatically).
- **Automatic recovery**: Falls back from `RTSP/TCP` to `UDP` on `461 Unsupported Transport`, runs a 10s connect timeout + 8s post-frame stall watchdog, auto-reconnects with `2s / 4s / 8s` backoff, and exposes an inline **Retry** overlay.
- **Complete wall controls**: One-click **Fill Available Devices**, **Reconnect Failed**, tile-to-tile drag-and-drop swap, pause/resume, snapshot export, live resolution/FPS telemetry, and right-click context menu.
- **Session restore**: Manually added cameras and the last preview-wall layout (tile position + selected stream) are remembered and restored automatically as soon as each camera is back online.
- **Lockout-safe retries**: RTSP authentication failures are never retried automatically, so a wrong password cannot trip the camera's failed-login account lockout.

### 4. PTZ Control Dock
- **Built into the preview wall**: Click any tile to make it active (teal outline); cameras exposing an ONVIF PTZ service show a joystick button and a `PTZ` badge, and the right-hand dock binds to that tile's camera and profile automatically.
- **Hold-to-move 8-way pad**: Press and hold a sector to pan/tilt (ONVIF `ContinuousMove`), slide across sectors to change direction, release to stop; the centre button returns to Home. Zoom `+ / −` and focus near/far (Imaging service) work the same way, with a 10-step speed slider.
- **Presets**: List, go to (double-click), save the current position with a name, and delete presets.
- **Keyboard & safety**: Arrow keys pan/tilt, `+ / −` zoom, `Home` returns home. Move commands are coalesced on a background thread, a stop is always delivered, and motion stops automatically when the window loses focus, the dock is hidden or the tile changes.

### 5. Credential Safety & Engineering Polish
- **Unified two-column Credentials workspace**: Left column lists the global default account alongside every camera with live override badges; right column saves, tests, or resets custom overrides back to default in one click.
- **Auto-retry on credential update**: Saving default or per-camera credentials re-reads devices that failed and reconnects failed or timed-out tiles with the new account.
- **Orderly concurrent reads**: At most 4 devices are queried in parallel; the rest queue, so large networks no longer spawn dozens of simultaneous connections.
- **Structured runtime logs**: Bounded 2,000-entry ring buffer with severity colors, filter chips (`All`, `Warnings & Errors`, `Discovery & Auth`, `Preview`), live search, copy, and `.log` export.
- **Purposeful motion & feedback**: Sliding sidebar active indicator with live count badges, pulsing status dots, connecting spinner arc, floating auto-dismiss toast notifications, and inline `✓` copy confirmation.

## Downloads & Quick Start

### Prebuilt binaries (v1.3.0)

| Platform | Archive | Notes |
| :--- | :--- | :--- |
| macOS (Apple Silicon) | [`ONVIF-Deck-v1.3.0-macOS-arm64.dmg`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-macOS-arm64.dmg) | Recommended (M1–M4+); drag into **Applications** |
| macOS (Apple Silicon) | [`ONVIF-Deck-v1.3.0-macOS-arm64.zip`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-macOS-arm64.zip) | Portable archive |
| Windows (x64) | [`ONVIF-Deck-v1.3.0-Windows-x64.zip`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-Windows-x64.zip) | Extract and run `ONVIF-Deck\ONVIF-Deck.exe` |
| Linux (x64) | [`ONVIF-Deck-v1.3.0-Linux-x64.tar.gz`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/ONVIF-Deck-v1.3.0-Linux-x64.tar.gz) | Extract and run `./ONVIF-Deck/ONVIF-Deck` |
| Checksums | [`SHA256SUMS.txt`](https://github.com/IceBigPig/ONVIF-Deck/releases/download/v1.3.0/SHA256SUMS.txt) | Full notes in [v1.3.0 release notes](docs/releases/v1.3.0.md) |

> **macOS first launch**: Binaries currently use an ad-hoc signature and are not Apple-notarized. If macOS blocks the first launch, Control-click the app → choose **Open** → confirm **Open** (once). On Windows, verify `SHA256SUMS.txt` if SmartScreen prompts for an unsigned binary.

### Run from source

Requires Python `3.10–3.13` and a desktop environment. System FFmpeg is preferred when installed; otherwise `imageio-ffmpeg` provides the binary automatically.

```bash
git clone https://github.com/IceBigPig/ONVIF-Deck.git
cd ONVIF-Deck

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e .
onvif-deck
```

## Workspace Tour

### Device discovery & stream inspection
Live search and quick filter chips on the left (`All`, `Online`, `Attention`, `Multi-channel`); protocol badges (`Media2` / `Media1`), copyable device fields, and stream metric chips with one-click **Copy RTSP** on the right.

![Device discovery and stream inspection](docs/images/discovery.png)

### Unified two-column credentials workspace
Clearly distinguishes cameras inheriting the global default account from those with custom overrides, with instant connection testing and one-click reset.

![Unified credentials workspace](docs/images/credentials.png)

### Structured runtime logs
Severity-highlighted logs with category filters, live search, clipboard copy, and `.log` export.

![Structured runtime logs](docs/images/logs.png)

## Interactions & Keyboard Shortcuts

| Action / Shortcut | Behavior |
| :--- | :--- |
| `Ctrl / Cmd + 1` – `4` | Switch between Discovery, Live Preview, Credentials, and Logs |
| `Ctrl / Cmd + R` | Discovery: rescan network · Preview: reconnect failed tiles |
| `Ctrl / Cmd + F` | Focus search box on Discovery or Logs |
| `Esc` | Exit focused single-tile view back to the grid |
| `Ctrl / Cmd + C` | Copy active text selection, device report, or credential-bearing RTSP URI |
| Double-click device card | Add camera directly into the next empty preview tile |
| Drag device card → tile | Assign camera to a specific tile |
| Drag tile header → tile | Swap or move camera assignments between tiles |
| Double-click preview tile | Focus tile on its current lens main stream / restore grid |
| Right-click device card | Add to preview, re-read, copy report / IP address, remove from list |
| Click preview tile | Make it the active tile and bind the PTZ dock to it |
| `←` `→` `↑` `↓` (hold) | PTZ pan / tilt on the active tile (Live Preview page, no text field focused) |
| `+` / `−` (hold) | PTZ zoom in / out |
| `Home` | PTZ return to home position |

## Protocol, Security & Limitations

- **Credential storage**: macOS Keychain, Windows Credential Manager, or Linux Secret Service / KWallet. Settings store only usernames, labels, and device bindings—never plaintext passwords.
- **Clipboard notice**: RTSP URIs are redacted in the UI. Copying an RTSP URI intentionally embeds URL-encoded credentials so it can be pasted directly into VLC or `ffplay`. Clear the clipboard afterward and never paste it into issues or chat logs.
- **Discovery scope**: WS-Discovery relies on UDP multicast `239.255.255.250:3702`. Guest Wi-Fi, AP isolation, VLAN boundaries, or firewalls can block probes—use **Add manually** instead.
- **Write operations & TLS note**: Device discovery and stream inspection use read-only ONVIF calls. The only camera-side changes are the PTZ actions you trigger explicitly (moving, saving or deleting presets). TLS certificate verification is disabled by default for local cameras using self-signed certificates; do not add untrusted public URLs.

See [SECURITY.md](SECURITY.md) for reporting and deployment guidance.

## Development & Demo

```bash
python -m pip install -e ".[dev]"
ruff check src tests scripts
QT_QPA_PLATFORM=offscreen pytest -q
```

Launch the offline, privacy-safe demo or regenerate all repository screenshots:

```bash
python scripts/demo.py --page preview
xvfb-run -a -s "-screen 0 1920x1200x24" python scripts/demo.py --capture-dir docs/images
```

Cross-platform build and automated release details are documented in [docs/BUILDING.md](docs/BUILDING.md). Release history is tracked in [CHANGELOG.md](CHANGELOG.md).

## Contributing & License

Issues and pull requests are welcome—please read [CONTRIBUTING.md](CONTRIBUTING.md) first and scrub credentials, public IPs, serial numbers, and private scenes from diagnostics.

Released under the [MIT License](LICENSE). ONVIF is a trademark of ONVIF, Inc. This project is independent and not affiliated with or endorsed by ONVIF, Inc.
