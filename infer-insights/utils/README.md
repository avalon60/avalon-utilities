# Infer Insights maintenance utilities

These utilities support packaging, publishing, versioning and application menu
entries for Infer Insights, which includes OlMon and GufoMon. The release
workflow adapts CTk Theme Builder's utilities to the setuptools package. They use Python 3.9+
and portable Bash; Poetry, eval, Git commits and tags are not used. Run from any
working directory. Set PYTHON to one interpreter executable if needed
(for example the absolute path to your virtual environment's Python).

Install build-time tools into your chosen development environment:
`python -m pip install build twine`. They are not terminal runtime dependencies.
An isolated build may need access to the configured Python package index to
obtain setuptools and wheel.

## Contents

- [Release workflow](#release-workflow)
- [Version increments](#version-increments)
- [Application menu launchers](#application-menu-launchers)
- [Dashboard shortcuts](#dashboard-shortcuts)
- [Focused checks](#focused-checks)
  - [Omarchy and Linux Apps menu](#omarchy-and-linux-apps-menu)

## Release workflow

The distribution name is `infer-insights`. Wheel and source archive filenames
use `infer_insights`. The package provides `olmon`, `gufomon` and
`launcher-setup` commands; the Python package is `olmon`.

From the `infer-insights` directory:

```bash
python utils/release_tools.py --version
./utils/package.sh 0.2.1
./utils/publish.sh 0.2.1 testpypi --dry-run
./utils/test_wheel_install.sh 0.2.1 dist/releases/0.2.1/infer_insights-0.2.1-py3-none-any.whl
# Explicit upload commands, only when ready to publish:
./utils/publish.sh 0.2.1 testpypi
./utils/publish.sh 0.2.1 pypi
```

Every wrapper supports --help. These release wrappers use positional version
and repository operands; CTk's -v/-V options are intentionally not copied.
The package and publish operations require the version to match both
pyproject.toml and src/olmon/__init__.py. Only stable MAJOR.MINOR.PATCH releases
are supported. A build creates exactly one wheel and sdist in
dist/releases/VERSION alongside manifest.json. Existing release directories
are refused; explicitly archive or remove that version's directory to rebuild.
No directory is automatically deleted.

The manifest records artefact hashes and a digest of pyproject.toml, README.md, MANIFEST.in
and src, utils, docs and tests files (excluding bytecode and test caches). Publishing refuses missing, extra, modified
or stale artefacts. Keep sources unchanged between build and upload. It runs
Twine check before upload. --dry-run performs all local checks without upload.
The build runs from a staged copy of the sources in which the README's relative
image links are rewritten to absolute GitHub raw URLs, because PyPI renders the
README but serves no files from the package. The repository README keeps its
relative links. Update PYPI_IMAGE_BASE in utils/release_tools.py if the
repository location changes.
Repository selection uses the fixed official PyPI/TestPyPI endpoints; arbitrary
repositories are refused. The selected `pypi` or `testpypi` credentials in
`~/.pypirc` are passed to Twine; existing `TWINE_USERNAME` and
`TWINE_PASSWORD` environment variables take precedence. Twine can also use
its other supported credential mechanisms. Do not place tokens in command
arguments or the source.
The local manifest detects accidental modification; it is not a signed
provenance record.

The Linux wheel smoke test uses a disposable virtual environment, performs no pip
upgrade and installs the explicitly selected wheel without dependencies or an
index. It checks bundled dashboard assets, installed version, CLI help and
absence of optional FastAPI. Windows/macOS terminal runtime smoke tests are
not supported by the current termios-based terminal. It does not exercise live Ollama or a web server.

## Version increments

```bash
./utils/bump_patch.sh --dry-run
./utils/bump_minor.sh --dry-run
./utils/bump_major.sh --dry-run
# Omit --dry-run only when you intend to update both version declarations.
```

Bumps refuse mismatched versions, reset lower components and write both files.
Ordinary write failures trigger rollback of completed writes. The two-file
update is not crash-atomic; inspect both versions after an interrupted operation.
No Git state is changed and the utilities do not require a clean checkout.

## Application menu launchers

The installed `launcher-setup` console command manages menu entries. Run it
as your own user; it creates per-user entries, icons and installation records
without administrator privileges. Activate the environment containing
Infer Insights before running the examples below:

```bash
source ~/Apps/infer-insights-env/bin/activate
```

Alternatively, use the full path `~/Apps/infer-insights-env/bin/launcher-setup`
in place of `launcher-setup`. Substitute your environment's path if different.
The implementation is in `src/olmon/launcher_setup.py`. The optional
`utils/launcher-setup.py` wrapper delegates to it and supports running from a
source checkout without installing the package; the installed command does not
require that wrapper.

```bash
launcher-setup add
launcher-setup status
launcher-setup add gufomon-tui
launcher-setup add olmon-tui
launcher-setup add gufomon --host 192.168.1.3:8080
launcher-setup add gufomon --bind 127.0.0.1 --port 8767
launcher-setup add gufomon --site http://127.0.0.1:8766/
launcher-setup add gufomon --hostname zen --host 192.168.1.3:8080 --port 8766
launcher-setup add gufomon-tui --hostname zen --host 192.168.1.3:8080
launcher-setup status gufomon
launcher-setup status gufomon --hostname zen
launcher-setup remove olmon
launcher-setup remove gufomon
launcher-setup remove gufomon --hostname zen
launcher-setup remove gufomon-tui --hostname zen
launcher-setup remove gufomon-tui
launcher-setup remove
```

The first four entries form the default menu. Use `add all` to include the
optional GufoMon terminal dashboard. Select **Infer-Insights Menu Configuration**
or run `launcher-setup configure` to manage the unnamed
entries one at a time in a terminal. Use the named commands below to manage
entries created with `--hostname`. Press Enter at the selection prompt to quit.

| Target | Menu name | Command |
| --- | --- | --- |
| `olmon-tui` | OlMon (TUI) | `olmon` |
| `olmon` | OlMon (Web) | `olmon --web --open-browser` |
| `gufomon` | GufoMon (Web) | `gufomon --web --open-browser` |
| `config` | Infer-Insights Menu Configuration | Launcher utility with `configure` |
| `gufomon-tui` | GufoMon (TUI) | `gufomon` |

| Option | Applies to | Purpose |
| --- | --- | --- |
| `--host HOST` | `add gufomon` and `add gufomon-tui` | Gufo telemetry address; include its port, such as `192.168.1.3:8080`. |
| `--hostname LABEL` | `add`, `status` and `remove` for `gufomon` or `gufomon-tui` | Name a separate menu entry; this does not set its Gufo address. |
| `--bind ADDRESS` | `add gufomon` | Address on which the local GufoMon web server listens. |
| `--port PORT` | `add gufomon` | Port on which the local GufoMon web server listens. |
| `--site URL` | Linux `add olmon` or `add gufomon` | Open an already-running web dashboard; do not combine with `--host`, `--bind` or `--port`. |

`--bind` and `--port` are **web-server options**. Do not pass them to
`gufomon-tui`: the terminal dashboard does not start a web server. The port
in `--host` is different: it identifies the remote Gufo service and is valid
for both the web and terminal entries. For example, the named terminal command
above connects to Gufo on Zen at port 8080 without using port 8766.

By default web entries require the `[web]` extra. Each starts a local server and
opens the dashboard in your browser. Closing the browser leaves the server
running. On Linux, selecting a local GufoMon web entry again opens the existing
dashboard when it monitors the same Gufo endpoint. A port used by a different
target or service is reported as a conflict. Press Q to close a terminal
dashboard.

Use `--host` with `add gufomon` or `add gufomon-tui` to select the Gufo
service that a locally started GufoMon monitors. Include the service port when
needed. The host is retained by subsequent `add` and `status` commands; pass
another `--host` to change it. The desktop must be able to reach the service.
The web dashboard still runs locally, normally on port 8766.

For `add gufomon`, `--bind` and `--port` select the GufoMon web server's
listening address and port. They are retained across checks and repairs, like
`--host`. An explicit `--site` selects the existing-dashboard mode instead.
On Linux the locally started GufoMon launcher opens a Google Chrome or
Chromium app window without browser tabs; one of those browsers is required.
Restrict access to trusted networks if the server listens beyond loopback.

Use `--hostname` with `add`, `status`, or `remove` for `gufomon` or
`gufomon-tui` to manage a separate named entry. For example, `--hostname zen`
appends `(zen)` to its menu title. It is a case-sensitive label, not the
network address; set that separately with `--host`. Labels contain 1–63
letters, digits, dots, underscores or hyphens and start with a letter or
digit. Use the same label for repair or removal. Without a label, commands
act on the original unnamed entries only, including bulk status and removal.
Choose a distinct local `--port` for each web monitor running at the same time.

If a service already runs a dashboard on Linux, give its reachable URL
to the installer. For example, for a service listening on loopback, run
`launcher-setup add olmon --site http://127.0.0.1:8765/`.
For a service bound to a specific LAN address, use that address and port.
For a wildcard bind, use a reachable address such as loopback.
The entry opens the running dashboard with `omarchy-launch-webapp` or
`xdg-open`. Subsequent `add` calls keep the URL until you supply another
one or remove the entry. `status` checks the launcher files and opener
without contacting the service.
`--site` selects the existing GufoMon or OlMon dashboard URL, not the Gufo
service address. Supplying `--site` or `--host` replaces the other mode.

On Linux and macOS the utility searches the active virtual environment, the
previously recorded command directory, the checkout's `.venv/bin` when run
from a checkout, the running interpreter's
directory and finally `PATH`. It saves absolute paths and copies icons
bundled in the package (`olmon/launcher_icons`). Keep the launcher utility
available for the configuration entry.

Run `status` to check for missing files and stale commands. If you move a
virtual environment, recreate it with the monitors installed, activate it and
run `add` again. Repeat for any optional entries. A stale entry gives
`status` a non-zero exit code. Repeating `add` skips current entries.
`remove` covers all unnamed entries by default and works after an environment
has gone. Remove named entries individually with the same `--hostname` used
to add them. The utility checks its installation records and file contents before
changing or deleting entries. It preserves unrelated and edited files.

- **Linux Mint and Omarchy** use `$XDG_DATA_HOME/applications`. An unset,
  empty or relative value falls back to `~/.local/share/applications`.
  Web entries launch directly. Terminal dashboards and configuration use
  `omarchy-launch-tui` when available, then `xdg-terminal-exec`, then the
  desktop's `Terminal=true` support. The desktop selects the terminal emulator.
- **macOS** uses app bundles in `~/Applications` and opens Terminal.
  The monitors target Linux. Linux journal and `/proc` readings are
  unavailable on macOS.
- **Windows** uses the current user's Start Menu. Run the utility with
  Windows Python (`py utils\launcher-setup.py add`). The monitors
  require Unix terminal support. Install them in the default WSL
  distribution in the checkout's Linux `.venv/bin` or on its `PATH`.
  The installer uses Windows PowerShell to create shortcuts to `wsl.exe`.
  Browser opening depends on the browser configured inside WSL. The
  terminal also shows the dashboard address.

## Dashboard shortcuts

Provide the dashboard URL, target platform and an existing destination directory:

```bash
./utils/launcher.sh create linux /tmp/olmon-shortcuts http://localhost:8765
python utils/release_tools.py launcher create windows /path/to/Desktop https://monitor.example
python utils/release_tools.py launcher create macos /path/to/Desktop https://monitor.example
```

Create the destination yourself first. The launcher operation creates
olmon.desktop (Linux Type=Application), olmon.url (Windows Internet Shortcut), or
olmon.webloc (macOS XML property list) directly in that directory. Use a staging
directory to generate a file for review or copying to another machine; choose
an appropriate existing desktop directory to install it. Existing files and
symlinks are never overwritten.

Shortcuts open the configured URL in the browser; they do not launch or manage
an OlMon or GufoMon server. Credentials, whitespace, backslashes and non-HTTP(S) schemes
are rejected. Desktop environments may ask you to trust the shortcut, and
application discovery depends on the desktop launcher. Native Windows/macOS launch
and Linux desktop integration require validation on the target desktop;
format-level tests do not establish native integration.

## Focused checks

```bash
python -m pytest tests/test_release_tools.py
bash -n utils/package.sh
```

### Omarchy and Linux Apps menu

Install in the standard per-user applications directory for Apps menu discovery
(including Omarchy Super+Space, then Apps). Run these commands yourself when ready:

```bash
launcher_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p -- "$launcher_dir"
./utils/launcher.sh create linux "$launcher_dir" http://localhost:8765
./utils/launcher.sh update linux "$launcher_dir" https://monitor.example
./utils/launcher.sh delete linux "$launcher_dir"
```

The Linux application entry invokes xdg-open with one quoted URL argument;
it does not invoke a shell or start a server. Percent characters are escaped as
desktop Exec field codes. Desktop-menu caching may delay discovery.
The native Omarchy session itself has not been tested.

A dedicated launcher command manages the exact platform filename in an explicit
directory. create refuses existing files; update and delete refuse symlinks and
files whose complete generated content does not match this utility's format.
Delete removes only that shortcut, leaving the directory intact. Keep any desired
manual edits elsewhere, since edited shortcuts are treated as foreign files.
Windows users can run the Python command directly without Bash:

```text
python utils/release_tools.py launcher create windows "C:\Users\you\Desktop" https://monitor.example
python utils/release_tools.py launcher update windows "C:\Users\you\Desktop" https://other.example
python utils/release_tools.py launcher delete windows "C:\Users\you\Desktop"
```
