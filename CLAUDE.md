# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Windows-only (10/11 x64), no-admin installer (sole exception: `longpaths.py` asks for UAC once, and only for admins, to set `LongPathsEnabled` — KONZEPT.md 2.12) that sets up student/teacher notebooks for 4diac IEC 61499 trainings under the fixed root `C:\ms\sl`: PortableGit, Python, 4diac IDE + auto-import plugin, the training repos (one pinned tag each), logiBUS ESP32 firmware, PuTTY (single exe), task cards, project documentation tools, USB drivers, and desktop shortcuts in a „SL“ folder. All user-facing text, comments, docs, commit messages and PR titles are **German**; keep it that way.

`KONZEPT.md` is the design document and records every decision (sections like „2.6 Aktualisieren“, „3.3 Verteilung“). Code comments reference it by section number (e.g. `KONZEPT.md 2.10`) — read the relevant section before changing behaviour, and update it when a decision changes.

## Commands

```
python -m unittest discover -s tests -v                 # all tests (no network, no system changes)
python -m unittest tests.test_update -v                 # one test module
python -m unittest tests.test_basics.ManifestTest.test_real_manifest_is_valid
python -m compileall -q trainings_installer             # syntax check (CI does this too)
python tools/check_manifest.py                          # release gate for manifest.json (needs network)
python tools/check_manifest.py --full                   # + download Git/Python/IDE and verify SHA256
python tools/build_release.py                           # build dist/TrainingsInstaller.zip locally
python -m trainings_installer --check                   # run the CLI from the repo
```

For a trial run without touching `C:\ms\sl`, set `MS_SL_ROOT` to a test folder (user PATH and desktop shortcuts are still modified by a full run). Code is stdlib-only (tkinter GUI); the only dependency is `truststore`, vendored unchanged in `trainings_installer/_vendor`.

## Architecture

- **Two-stage bootstrap.** `install.cmd` → `install.ps1` (Windows PowerShell 5.1, must stay 5.1-compatible and ASCII-only) creates `C:\ms\sl`, finishes a pending self-update (`installer.neu` → `installer` via rename, never half-delete), copies itself to `C:\ms\sl\installer`, downloads only Python (version/SHA from `manifest.json`), then starts `python -m trainings_installer` — `pythonw` + GUI without args, console CLI with args.
- **`__main__.py`** activates truststore first (TLS verified by the Windows certificate store), then dispatches to `cli.main` or `gui.main`.
- **`core.py` is the single logic layer.** `gui.py` (tkinter) and `cli.py` (argparse, mutually exclusive actions) only call `core`/feature modules and report through a `report.Reporter` (`step/info/done/skip/warn/error/progress`) — never duplicate logic in a UI.
- **Manifest-driven, pinned versions.** `manifest.json` is authoritative: tool versions with URL + SHA256, repo tags, firmware, esptool, task cards, document_project wheels. No "latest" anywhere. `manifest.py` validates schema; `tools/check_manifest.py` validates against the network (all repos on the same tag as `4diac_training1`, `.lib` content identical, `firmware.json` consistent, URLs reachable). A manifest change requires a `version.txt` bump (one installer version = one set of versions).
- **Old installers validate the new manifest.** During self-update the *old* installer's `manifest.py` checks the *new* `manifest.json`; `check_manifest.py` therefore validates against `manifest.py` of every released tag since v0.1.2. Never reinterpret an existing manifest field — add a new one instead (example: `vt_render` stays on the fork ZIP forever, the upstream exe lives in `vt_render_exe`; 0.1.11 broke self-update from 0.1.6–0.1.10 this way).
- **Manifest sync rule.** All training repos carry the same tag as `4diac_training1`, and exactly one firmware build (from the training1 release's `firmware.json`) matches the ELFs in every repo's `.lib`. A repo enters the manifest only once it runs in training1's `.lib` sync. After unzipping the IDE, `typelibrary` must be deleted (an install without that counts as failed).
- **Paths** come from `paths.Paths` (`Paths.default()` honours `MS_SL_ROOT`); don't hard-code subfolders.
- **Idempotent.** Every step skips when already at the right version (marker files like `tools\python\.ms-sl-version`, cached downloads verified by SHA256 in `downloads\`). Downloads go to `.tmp` and are moved only after the hash matches.
- **Student work is sacred.** `update.py` / `own_update.py` keep modified files on backup branches; `uninstall.py` keeps `prj` if it contains student work unless `--mit-projekten`. `ordner.py` replaces folders so the old state stays intact if Windows holds a lock (WinError 5).
- **Feature modules** map 1:1 to CLI actions: `update`, `new_project`, `document`, `flash` (USB/esptool), `ota`, `cleanup`, `uninstall`, `selfupdate` (GitHub `releases/latest`, SHA256-checked, stages `installer.neu`), plus `shortcuts`/`winsys` (user PATH via registry, `.lnk`, desktop folder icon), `cards`, `usbtreiber`, `firmware`, `repos`.

## Tests

Tests live in `tests/`, insert the repo root into `sys.path`, and mock network, pip and Windows calls. Real `git` is allowed, but only in temporary folders with local repos (see `test_update.py`, `test_own_update.py`, `test_pool_maker.py`). They run on `windows-latest` in CI. `test_basics.py` asserts the real `manifest.json` is valid and all repos share the training1 tag — so manifest edits are tested too.

## Release

Bump `version.txt` via PR to `main`, then tag `v<version>` on `main`. `.github/workflows/release.yml` runs `check_manifest.py --full` and all tests, builds the ZIP with `tools/build_release.py` (tag must match `version.txt`), smoke-tests `install.cmd --help`, and publishes `TrainingsInstaller.zip` as the only asset. `manifest-check.yml` runs the manifest gate on every `manifest.json` change.
