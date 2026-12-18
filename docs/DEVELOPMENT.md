# Development

Archive Scout v1.4.0 supports Python 3.11 and 3.12 in CI on Windows, macOS Intel/Apple Silicon, and Linux. Newer Python versions may work, but are not included in the official matrix. The desktop interface needs PySide6-Essentials, which `pip install .` installs; on Linux the Qt platform libraries (`libegl1`, `libxkbcommon-x11-0`, `libfontconfig1`, `libdbus-1-3`) are also required.

```bash
python -m pip install .
python scripts/verify_release.py
python scripts/run_tests.py --output validation/test-results
python scripts/benchmark_offline.py --cdx-rows 1000 --result-rows 100 --body-bytes 1024
```

The source lives in `archive_scout/`; tests live in `tests/`. Keep compatibility-critical module names, serialized settings, supported schema migrations (currently schema 13), and operation keys stable when changing public branding. `scripts/verify_release.py` checks version alignment, executable names, and the published asset contract. CI runs the canonical test runner on every platform with `QT_QPA_PLATFORM=offscreen` and `ARCHIVE_SCOUT_REQUIRE_QT=1`, so the Qt interface tests in `tests/ui` run headless and fail rather than skip if Qt is missing. Keep decisions in the toolkit-free modules under `archive_scout/ui/` and test them in `tests/unit`; keep `archive_scout/ui/qt/` to presentation. Release packages are built using the three platform build scripts.

Do not mistake successful local fixture benchmarks for live Wayback throughput. Keep regression tests for preservation, interrupted downloads/scans, media routing, and report correctness.
