# Building & Releasing ONVIF Deck

## Source environment

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
ruff check src tests scripts
QT_QPA_PLATFORM=offscreen pytest -q
```

PyInstaller is platform-specific. Build macOS bundles on macOS, Windows bundles on Windows, and Linux bundles on Linux. The checked-in spec (`packaging/onvif-deck.spec`) automatically reads `__version__` from `src/onvif_scanner/__init__.py`, bundles `imageio-ffmpeg`, selects the right OS `keyring` backend, and excludes unused Qt WebEngine/PDF modules.

## App icons

The logo is drawn in code (`src/onvif_scanner/branding.py`) so the window icon, sidebar mark and packaged icons always match. The platform icon files are generated from it and committed:

| File | Used by |
| :--- | :--- |
| `packaging/icons/onvif-deck.icns` | macOS `.app` bundle (`BUNDLE(icon=...)`) |
| `packaging/icons/onvif-deck.ico` | Windows `.exe` (16–256 px) |
| `packaging/icons/onvif-deck.png` | Linux tarball + `onvif-deck.desktop`, runtime asset |
| `docs/images/logo.png` | README header |

Regenerate them after changing the logo (needs Pillow, which is a dev-only dependency):

```bash
python -m pip install pillow
QT_QPA_PLATFORM=offscreen python scripts/build_icons.py
```

## Local packaging

```bash
python -m pip install "pyinstaller>=6.11,<7"
pyinstaller --noconfirm --clean packaging/onvif-deck.spec
```

### macOS Apple Silicon

```bash
codesign --verify --deep --strict "dist/ONVIF设备工作台.app"

hdiutil create \
  -volname "ONVIF Deck" \
  -srcfolder "dist/ONVIF设备工作台.app" \
  -ov -format UDZO \
  "dist/ONVIF-Deck-v1.3.0-macOS-arm64.dmg"

ditto -c -k --sequesterRsrc --keepParent \
  "dist/ONVIF设备工作台.app" \
  "dist/ONVIF-Deck-v1.3.0-macOS-arm64.zip"
```

### Windows x64 (PowerShell)

```powershell
Compress-Archive -Path "dist/ONVIF-Deck" -DestinationPath "dist/ONVIF-Deck-v1.3.0-Windows-x64.zip" -Force
```

### Linux x64

```bash
tar -czf "dist/ONVIF-Deck-v1.3.0-Linux-x64.tar.gz" -C dist ONVIF-Deck
```

## Automated GitHub Releases

`.github/workflows/release.yml` runs on every `v*` tag push (and supports manual `workflow_dispatch`):

1. Verifies that the Git tag matches `__version__` in `src/onvif_scanner/__init__.py`.
2. Builds and tests natively on `macos-15` (arm64), `windows-latest` (x64), and `ubuntu-24.04` (x64).
3. Generates `SHA256SUMS.txt` across all four archives.
4. Publishes the GitHub Release using `docs/releases/v<version>.md` (or auto-generated notes if absent).

## Release checklist

1. Bump version in `pyproject.toml` and `src/onvif_scanner/__init__.py` (the sidebar label and PyInstaller spec update automatically).
2. Run `ruff check src tests scripts` and `QT_QPA_PLATFORM=offscreen pytest -q`.
3. Regenerate screenshots with `xvfb-run -a -s "-screen 0 1920x1200x24" python scripts/demo.py --capture-dir docs/images` and inspect all four images.
4. Run a privacy check across tracked files and screenshots (only RFC 5737 `192.0.2.x` demo data).
5. Update `CHANGELOG.md` and create `docs/releases/v<version>.md`.
6. Merge to `main`, push tag `v<version>`, and verify both `CI` and `Release` workflows complete green.
