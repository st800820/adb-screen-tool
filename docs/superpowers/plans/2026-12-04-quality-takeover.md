# ADB Screen Tool Quality Takeover Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Improve recording reliability, visual consistency, and release accuracy while preserving the single-file Windows product.

**Architecture:** Retain PySide6 and the existing ADB/scrcpy/ffmpeg pipelines. Make video capture disk-backed and MP4 offsets large-file safe; introduce shared page styling and reorganize the two most crowded pages before propagating the design system to all ten pages. Keep changes incremental.

**Tech Stack:** Python 3.10+, PySide6, embedded scrcpy 2.4 server, bundled ffmpeg, PyInstaller, GitHub Releases.

**Spec:** `docs/quality-roadmap.md`

## Global Constraints

- Keep the Windows x64 single-file EXE and bundled adb workflow.
- Keep Android 4.4+ screenrecord fallback; internal audio requires Android 11+ and device/ROM support.
- Preserve recordings on mux, remux, process, or disk failures; never overwrite a good completed file with a failed temporary result.
- Do not store GitHub tokens in source, config, command arguments, or committed files.
- Public screenshots must use synthetic device identifiers and paths.
- No unrelated feature additions during the reliability and UI pass.

## Review Focus

- Long recordings: payload memory must stay bounded and staging files must be cleaned after success or failure.
- More than 4 GiB: `mdat` and sample offsets must use valid 64-bit representations.
- Audio recordings: video smoothing/remux must preserve audio timestamps and duration.
- Early stop/device loss/disk full: a playable partial file or a clear failure must result; no false “completed” state.
- Small windows/high DPI/dark mode: primary action and status remain visible and pages do not clip essential controls.
- Screenshot publication: no serial, MAC, local IP, private filesystem path, or old version label.

---

### Task 1: Make MP4 writing disk-backed and large-file safe

**Files:**
- Modify: `src/mp4mux.py`
- Modify: `src/scrcpy_record.py`
- Add: `temp/strict_mp4_check.py` only if future user-approved validation work requires a committed checker; keep transient diagnostics out of the Release commit.

**Interfaces:**
- Preserve `H264Mp4Muxer.add_frame()`, `add_audio_frame()`, `smooth_video()`, `finalize()` and `ScrcpyRecorder` public lifecycle unless an internal staging interface is required.
- Store sample bytes in a temporary spool and retain per-sample PTS, length, sync state, and spool offset in memory.

- [ ] Identify ownership and cleanup for the spool across start failure, normal stop, stream error, and mux error.
- [ ] Replace byte-list storage with a file-backed sample store and keep smoothing metadata-only.
- [ ] Write `mdat` with extended size when needed and use `co64` when any offset exceeds 32-bit range.
- [ ] Write to a sibling temporary file, flush/close, then atomically replace final output only after the MP4 tables are complete.
- [ ] Ensure audio/video track sample metadata and timescale remain consistent after smoothing.
- [ ] Review every `struct.pack` boundary and box-size calculation for overflow behavior.

### Task 2: Unify recorder lifecycle and user-visible status

**Files:**
- Modify: `src/scrcpy_record.py`
- Modify: `src/adbtool.py` (`RecordPage` lifecycle and `_finish`/faststart flow)

**Interfaces:**
- Return an explicit record outcome containing produced path, duration/frame/sample counts, audio availability, and cleanup/remux state.
- Keep screenrecord fallback only before usable scrcpy frames have been written; do not silently replace a partial recording after user stop.

- [ ] Define completion states for recording, finalizing, remuxing, ready, partial, and failed.
- [ ] Serialize finalization and faststart so the UI cannot open the output while it is being replaced.
- [ ] Clean stale `.fs.mp4` and mux spool files only when ownership is known and preserve recoverable originals.
- [ ] Surface when audio is unavailable, recording is partial, disk space is low, or finalization failed.
- [ ] Ensure window close and device disconnect stop network streams and server processes before finalization.

### Task 3: Establish shared visual tokens and page components

**Files:**
- Modify: `src/adbtool.py` (`STYLE_SHEET`, `Card`, shared page helpers, page background/scroll containers)
- Modify: `docs/03_UI设计说明.md`

- [ ] Normalize page/viewport backgrounds, card surfaces, separators, spacing, typography, focus/hover states, and action hierarchy.
- [ ] Define common empty/loading/error/connected/recording status patterns.
- [ ] Remove nested or redundant scrollbars where they clip content; preserve scroll support for genuinely long pages.
- [ ] Review theme switching for all tokens and custom-painted widgets.

### Task 4: Rework recording and remote-control pages

**Files:**
- Modify: `src/adbtool.py` (`RecordPage`, `ControlPage`, `FilePanel`)

- [ ] Make the recording page’s start/stop action, current engine, elapsed time, and output state visible together at the default window size.
- [ ] Group basic settings and move rare/advanced settings out of the main visual path.
- [ ] Clarify whether audio will work on the connected device and whether a finished file can be opened.
- [ ] Separate remote keys, file transfer, applications, presets, macros, and maintenance actions into visually clear regions.
- [ ] Confirm hazardous actions show target and consequence before execution.

### Task 5: Propagate the design system and refresh screenshots

**Files:**
- Modify: `src/adbtool.py` (remaining pages)
- Modify: `tools/render_shots.py`
- Modify: `assets/screenshots/*.png`
- Modify: `README.md`

- [ ] Apply shared tokens to device info, screenshots, apps, diagnostics, performance, LAN scan, settings, and about.
- [ ] Replace screenshot fixtures with synthetic IP, serial, MAC, app names, and paths.
- [ ] Render images with the current application version and verify captions match current behavior.
- [ ] Update the README recording section to describe scrcpy as the recommended engine and screenrecord as fallback.

### Task 6: Synchronize engineering docs and release the iteration

**Files:**
- Modify: `HANDOFF.md`
- Modify: `README.md`
- Modify: `docs/quality-roadmap.md`
- Modify: `docs/03_UI设计说明.md`
- Modify: `build.py`, `tools/publish_release.py` only where needed for accurate version and safe asset handling.

- [ ] Make v1.15.0 the single current release across app, docs, screenshots, and asset metadata.
- [ ] Keep environment credentials out of source and output; use the connected GitHub authorization.
- [ ] Build the Windows x64 executable without writing build output over user recordings.
- [ ] Inspect generated MP4s with the strict structural checker and a decoder before release.
- [ ] Compare local executable SHA-256/size with the GitHub Release asset digest after upload.
- [ ] Publish a concise known-limitations section and preserve the current v1.14.2 release.
