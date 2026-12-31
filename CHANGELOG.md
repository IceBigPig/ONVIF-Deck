# Changelog

All notable changes to ONVIF Deck are documented in this file.

## [1.2.0] - 2026-12-31

### Added

- **Self-healing RTSP streaming**: Automatic `TCP -> UDP` (`461 Unsupported Transport`) fallback, post-frame stall watchdog (8s), exponential-backoff auto-reconnect (`2s / 4s / 8s`, up to 3 attempts), pause/resume/retry controls, and live decoded resolution + FPS telemetry on every tile.
- **Adaptive multi-view NVR wall**: Full-bleed dark studio grid canvas (`1 / 4 / 9` views), adaptive decode budget (`1280px @ 25 FPS` in 1-view/focus, `768px @ 15 FPS` in 4/9-view), one-click **Fill Available Devices**, **Reconnect Failed**, tile-to-tile drag-and-drop swap, right-click context menu, and inline **Retry** overlay.
- **Purposeful UI animations & feedback**: Sliding active sidebar indicator with live numeric badges, animated scan progress bar, pulsing status dots, floating auto-dismiss toast banner, inline `✓` copy confirmation, subtle page fade transitions, and connecting spinner arc.
- **Styled manual onboarding dialog**: Live normalized Device Service URL preview, optional device alias, and optional dedicated ONVIF credentials right inside the dialog.
- **Unified two-column Credentials workspace**: Side-by-side target list (global default + per-camera overrides with live status badges) and editor with one-click **Reset to Default**.
- **Structured runtime logs**: Bounded 2,000-entry ring buffer with severity/category color coding, filter chips (`All`, `Warnings & Errors`, `Discovery & Auth`, `Preview`), live search, copy, and `.log` export.
- **Keyboard shortcuts**: `Ctrl+1–4` workspace switching, `Ctrl+R` rescan / reconnect failed, `Ctrl+F` focus search, and `Esc` exit tile focus.
- **Automated cross-platform releases**: GitHub Actions release pipeline producing macOS Apple Silicon (`.dmg` & `.zip`), Windows x64 (`.zip`), Linux x64 (`.tar.gz`), and `SHA256SUMS.txt`.

### Changed

- Rebuilt the visual design system with a wider deep-slate sidebar, custom vector dropdown chevrons (`StyledComboBox`) with non-truncating wide popups, transparent scroll areas, and full Linux/macOS/Windows CJK + monospace font stacks.
- Custom-painted `PreviewSurface` draws `QImage` directly with aspect-ratio preservation and smooth transform, eliminating per-frame `QPixmap.scaled` allocations on the GUI thread.
- Upgraded `scripts/demo.py` with architectural synthetic camera scenes, Media2/Media1 badges, custom credential override showcase, and structured log examples.
- Rewrote English and Simplified Chinese READMEs as polished product documentation.
- Updated `packaging/onvif-deck.spec` to read version dynamically, bundle platform-specific `keyring` backends, use portable ASCII names on Windows/Linux, and exclude unused Qt WebEngine/PDF modules.

### Fixed

- **FFmpeg pipe deadlock & FD leaks**: Added a background `stderr` drain thread, explicit pipe cleanup in `finally`, and `CREATE_NO_WINDOW` on Windows.
- **WS-Security nonce replay & clock skew**: Removed global `HTTPDigestAuth` from unauthenticated requests, regenerated fresh SOAP envelopes with new 20-byte nonces on HTTP `401` retries, expanded SOAP auth fault detection, and added HTTP `Date` clock-skew compensation with one-shot retry.
- **Media2 -> Media1 fallback**: Automatically falls back to Media1 when Media2 `GetProfiles` succeeds but returns zero valid RTSP URIs.
- **Multi-lens channel jump bug**: `VideoTile.select_role` now matches the active `SourceToken` / channel first so maximizing or restoring a telephoto channel stays on that lens.
- **Duplicate manual vs. WS-Discovery devices**: Added canonical `normalized_service_key` deduplication and automatic merging of scopes/addresses in place.
- **UI defects**: Fixed clipped sidebar text, unstyled combo dropdown bevels, grey scroll-area bleed, conflicting duplicate dropdowns on the Credentials page, and unsafe `QThread.terminate()` during shutdown.
- Removed unused legacy `DetailsDrawer` code from `dashboard.py`.

## [1.1.1] - 2026-08-31

### Added

- Credential-bearing RTSP URL copy actions with correct URL encoding.
- Privacy-safe documentation demo and reproducible screenshots.
- macOS Apple Silicon application bundle specification.
- English and Simplified Chinese documentation.

### Changed

- Redesigned navigation, discovery details, credential management, and logs as separate workspaces.
- Improved 1/4/9-view preview layout and source aspect-ratio preservation.
- Reduced packaged application size by excluding unused OpenCV/Numpy fallback components when bundled FFmpeg is present.

### Fixed

- FFmpeg connection and shutdown paths no longer block the UI indefinitely.
- Media2 discovery and Media1 fallback behavior across tested cameras.

## [1.0.0] - 2026-08-21

- Initial ONVIF discovery, profile inspection, and RTSP preview implementation.
