# Archive Scout v1.4.0

**Archive Scout** is an independent, cross-platform desktop and command-line workspace for discovering, preserving, searching and reviewing public Wayback Machine captures. Choose websites and dates, and Archive Scout finds what the Wayback Machine holds, saves validated copies in a project folder on your computer, searches them with your keywords, and writes reports you can review and share.

## Download

| Windows x64 | macOS Universal | Linux x64 |
|---|---|---|
| [Download ZIP](https://github.com/Memory-of-Time/archive-scout/releases/latest/download/ArchiveScout-Windows-x64.zip) | [Download ZIP](https://github.com/Memory-of-Time/archive-scout/releases/latest/download/ArchiveScout-macOS-Universal.zip) | [Download tar.gz](https://github.com/Memory-of-Time/archive-scout/releases/latest/download/ArchiveScout-Linux-x64.tar.gz) |

[All releases](https://github.com/Memory-of-Time/archive-scout/releases) · [Report a bug](https://github.com/Memory-of-Time/archive-scout/issues)

### Installation

- **Windows:** Open `ArchiveScout.exe` in the extracted `ArchiveScout` folder, or run `Install Archive Scout.cmd` for current-user desktop/start-menu shortcuts. See [Windows instructions](packaging/windows/README-WINDOWS.txt).
- **macOS:** Extract the ZIP and open `Archive Scout.app`. You can also use the included `ArchiveScoutCLI`. See [macOS instructions](packaging/macos/README.md).
- **Linux:** Extract the archive, run `install.sh`, or run `ArchiveScout/ArchiveScout` directly. See [Linux installer](packaging/linux/install.sh).

From source, use Python 3.11 or 3.12. The desktop interface uses Qt for Python (PySide6), which is installed automatically:

```bash
python -m pip install .
archive-scout-gui
archive-scout --help
```

The `scout` and `scout-gui` entry points remain available. The Python module is still named `archive_scout`, so imports and existing projects keep working. On Linux the Qt platform libraries `libegl1`, `libxkbcommon-x11-0` and `libfontconfig1` (or your distribution's equivalents) must be present.

## What's new in 1.4.0

- **A redesigned desktop interface.** A sidebar leads to eight pages: **Overview**, **Discover**, **Acquire**, **Search & Scan**, **Reports**, **Operations**, **Errors & Diagnostics** and **Settings**. Everyday choices are up front; request pacing, index options and the full operation list appear when **Show advanced options** is turned on in Settings.
- **Guided first run.** The welcome screen offers a new project or a recent one. **Start a new project** walks through the folder, websites, dates, what to preserve, optional keywords and a final review, and can start the work immediately.
- **Progress you can read.** The Overview shows the current step, a progress bar, the engine's own *processed/s* and *saved/s* rates, remaining captures and an optional time estimate. A bounded, filterable activity feed keeps problems visible without flooding the window.
- **Light, dark and system themes**, adjustable text size, full keyboard navigation (Ctrl+1–8 for pages, Ctrl+N new, Ctrl+O open, Ctrl+S save, F5 refresh, Ctrl+. stop) and accessible names on every control.
- **Retired features.** Archive analysis (forum rebuilding, duplicates, timelines, snapshot differences, regex extraction and provenance reports), Research Intelligence, AI relevance review and **merging another project** are no longer part of Archive Scout. See [Projects and compatibility](#projects-and-compatibility).

## Core workflows

- **Discover:** resume-capable CDX indexing with durable page and range checkpoints, per-website overrides, and safeguards for `collapse=urlkey`.
- **Acquire:** validated text acquisition with fixed request pacing, persisted transient retries and streaming retention; optional image and video preservation, including media embedded in preserved pages.
- **Search & Scan:** one selected keyword set per scan, saved matches with score-zero coverage, reviews, tags and notes, full-text search, and CSV/JSON/Markdown exports and review packages. Preserved pages are always shown as plain text; nothing in them is run or loaded.
- **Reports:** choose report contents, write a report snapshot at any time (even during an operation; saved in `reports/manual/`), compare two scans, and manage scan history.
- **Operations:** integrity checks, backups and restores, repair, and importing pages saved by other tools.

For existing projects, run **Search saved pages again** (Search & Scan → Keywords and searching) to refresh matches and snippets from saved files. For the full eligible output choose a lowest score of 1 and set the match and snippet limits to *No limit* under **Reports → Snippets, columns and storage**.

A preservation pass can finish with confirmed missing or archive-blocked captures recorded in **Errors & Diagnostics**. These unavailable captures do not need **Resume interrupted work**; they are still failures, never saved bodies. Transient failures recover automatically in fair, bounded sweeps. Unverified indexing, remaining retryable captures, size-limit refusals and local failures leave the operation incomplete, and the finished message says why. With the Summary report enabled, `reports/indexing_status.tsv` lists the selected websites, unfinished scopes and last recorded reasons.

An eight-requests-per-second admission target is **not** a guarantee of eight saved captures per second on the live Internet Archive. Checkpoint safety and correct coverage take priority over throughput.

### Understanding the rates

*Processed/s* is a 30-second wall-clock rate of newly committed terminal outcomes (validated retained bodies, confirmed archive unavailability, non-text routing and legitimate policy skips). *Saved/s* counts validated saved bodies only and is the archival throughput figure. Temporary errors, requests, retries and existing terminal captures are not new progress. Both figures come directly from the engine's counters; the interface never calculates its own. The optional estimate uses up to 15 minutes of observed progress and stops extrapolating during stalls. Selected retry batches report their own scope, not whole-project completion.

## Find media from a domain list

Under **Discover**, choose **Find media from a domain list** (advanced options), or use the command line. Select a UTF-8 `.txt` file with one `*.example.com/*` entry per line, choose **Images** or **Videos**, and set the date range. The default is 1996 through the current year. Each entry covers the named domain and its subdomains.

Archive Scout follows CDX continuation keys in every calendar year in the range and writes each distinct original address on its own line in `indexed_urls.txt` under `reports/domain-media-index`. Only capture metadata is requested. Use the same file contents, media type and dates to resume; `unfinished_domains.tsv` lists the next year and reason for each unfinished domain.

```bash
archive-scout discover-urls domains.txt --media videos --from 1996 --to 2026 --output-dir reports/domain-media-index
```

Media matching combines CDX MIME types with modern and historical filename extensions, including camera RAW, vector images, legacy video containers and extensionless addresses labelled as media. The format list draws on [IANA](https://www.iana.org/assignments/media-types), [MDN image formats](https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Formats/Image_types), [MDN media containers](https://developer.mozilla.org/en-US/docs/Web/Media/Guides/Formats/Containers), [ImageMagick formats](https://imagemagick.org/formats/), [FFmpeg formats](https://ffmpeg.org/general.html#File-Formats) and the [Library of Congress Recommended Formats Statement](https://www.loc.gov/preservation/resources/rfs/format-pref-summary.html). The legacy CLI `--url-filter` option still opens the original one-page search and its checkpoints. [Legacy discovery notes](docs/V131_DISCOVERY_AND_RESUME.md)

## Troubleshooting a project run

When network diagnostics are enabled, Archive Scout writes runtime diagnostics to the project's `errors` folder; `latest-run.json` names the newest run folder. It holds the effective settings, progress and resource timelines, detailed failures and retry times, and text and media acquisition health. A stalled operation can also contain a thread-location snapshot. Four run folders are kept. Request URLs have session IDs and secrets removed, and archived response bodies are never included.

`diagnostics/runs/<run-id>/` stores bounded structured histories linked to the Errors run ID. Configure run retention with `ARCHIVE_SCOUT_DIAGNOSTIC_RUNS` (default 4, 1–32). To share evidence, use **Errors & Diagnostics → Diagnostics → Export diagnostics**, or run `archive-scout run PROJECT_JSON --mode diagnostics`. The package includes checksummed bounded run histories, sanitized settings and aggregate integrity and error evidence; it excludes capture bodies, raw logs, the project database and `project.json`. Review website and host names before sharing.

**Keep the computer awake while preserving pages (Windows)** is an optional connection setting and is off by default. It prevents automatic idle sleep during text acquisition only, on any power source, and is released on Stop or completion. It does not keep the display on or prevent manual sleep.

## Projects and compatibility

Archive Scout 1.4.0 opens projects from earlier versions directly; there is no required reindex. It uses **SQLite schema 13**, the same as 1.3.4.

- **1.3.x projects** open unchanged. Settings for the retired features (`analysis`, `ai`, `research` sections in `project.json`) are kept exactly as they were and ignored, so an older version can still read them. Tables created by those features stay in the database untouched.
- **Projects from before schema 13** open read-only with a banner. Results and errors become browsable after you choose **Upgrade now** (or run any operation); a database backup is made first.
- **Projects from a newer version** are shown with an explanation and are not changed.
- **Retired operations** (`analysis`, `forum_rebuild`, `research_index`, `merge_project`) and the CLI commands `ai-review`, `research`, `research-index` and `search` stop with a message explaining that the feature was discontinued, before anything in the project is touched. To combine work from two projects, keep both folders and run searches in each.
- **Interface preferences** move to `preferences.json` in the application-support folder. On first start, the theme, detail level, text size and activity settings from 1.3.x `settings.json` are copied over and the last project is reopened; `settings.json` itself is left unchanged.

Before replacing an installation, stop any active run and back up the project folder. See [Project migration](docs/MIGRATION.md), [Project recovery](docs/PROJECT_RECOVERY.md) and the [operations and report snapshot guide](docs/OPERATIONS.md).

## Development and verification

```bash
python -m pip install .
python scripts/verify_release.py
python scripts/run_tests.py --output validation/test-results
python scripts/benchmark_offline.py --cdx-rows 1000 --result-rows 100 --body-bytes 1024
```

The interface tests in `tests/ui` run headless with `QT_QPA_PLATFORM=offscreen`; set `ARCHIVE_SCOUT_REQUIRE_QT=1` to make a missing Qt installation fail instead of skipping them. The [CI test workflow](.github/workflows/tests.yml) covers Python 3.11/3.12 on Windows, Linux, Intel macOS and Apple Silicon macOS. The [build workflow](.github/workflows/build-and-release.yml) creates platform-native packages and verifies their contents. See [Architecture](docs/ARCHITECTURE.md), [Operations](docs/OPERATIONS.md), [Developer guide](docs/DEVELOPMENT.md), [Contributing](CONTRIBUTING.md) and [Security](SECURITY.md).

## Licences

Archive Scout is MIT-licensed and not affiliated with the Internet Archive. The desktop interface uses [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/), used under the GNU Lesser General Public License v3. Release packages keep the unmodified PySide6 and Qt shared libraries as separate, replaceable files. See [Qt licensing](docs/QT_LICENSING.md) for what a release must include.

## Earlier releases

1.3.x recovery and observability notes are kept in [docs/V134_RECOVERY_VALIDATION.md](docs/V134_RECOVERY_VALIDATION.md), [docs/V134_FOLLOWUP_VALIDATION.md](docs/V134_FOLLOWUP_VALIDATION.md) and [docs/V130_SUSTAINABILITY.md](docs/V130_SUSTAINABILITY.md). Those documents describe the 1.3.x interface and features that have since been retired.
