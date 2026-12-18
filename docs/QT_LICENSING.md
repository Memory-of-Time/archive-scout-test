# Qt for Python licensing

Archive Scout 1.4.0 replaces the Tk interface with Qt for Python (PySide6). This note records how the project uses Qt and what each release must include. It is guidance for maintainers, not legal advice.

## What is used

- `PySide6-Essentials` and its `shiboken6` runtime, from PyPI, unmodified. The wheels are offered under `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (or a commercial Qt licence). Archive Scout uses them under **LGPL-3.0**.
- Only the Essentials modules are needed: QtCore, QtGui and QtWidgets. The add-on modules (WebEngine, Multimedia, 3D and others) are not installed or bundled; WebEngine in particular is never used, so archived pages are never rendered as web content.
- `requirements-runtime.txt` and `pyproject.toml` allow `PySide6-Essentials>=6.8.1,<6.13`; `requirements-build.txt` pins the release build to 6.12.1.

## How the obligations are met

- **Separate, replaceable libraries.** The GUI builds are PyInstaller one-folder builds (Windows and Linux `--onedir`, macOS `.app` bundle). The Qt and PySide6 shared libraries stay as individual files in the package, so a user can replace them with a compatible, modified build. Do not switch the GUI build to `--onefile`.
- **No modifications.** Archive Scout does not patch Qt or PySide6. If that ever changes, the modified source must be published.
- **The command-line build** (`ArchiveScoutCLI`) excludes PySide6 and shiboken6 entirely.

## Release checklist (owner action)

The PySide6 wheels do not ship the LGPL text itself (their `licenses` folder holds only a commercial-licence reference), so a release must add it:

1. Add the GNU LGPL v3 and GNU GPL v3 texts (from <https://www.gnu.org/licenses/>) to the release package, for example as `LICENSES/LGPL-3.0.txt` and `LICENSES/GPL-3.0.txt` beside the executable.
2. Add a short notice stating that the package includes Qt and Qt for Python version *x.y.z* under the LGPL v3, with a link to the corresponding source (<https://download.qt.io/official_releases/QtForPython/> and <https://code.qt.io/>).
3. Keep the one-folder build layout described above.

These steps were not automated in 1.4.0 because the licence texts are not vendored in this repository; they are listed in the release checklist.

## Package size

PySide6-Essentials 6.12.1 occupies about 213 MB installed (Windows, all Essentials modules and tools). PyInstaller's PySide6 hooks copy only the Qt modules the application imports plus the platform plugins, so the packaged size is much smaller than the installed wheel; measure each release with the build workflow.
