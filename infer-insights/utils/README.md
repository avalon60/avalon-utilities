# OLMON maintenance utilities

These source-checkout utilities adapt the package, publish and version workflow
from CTk Theme Builder to OLMON's setuptools package. They use Python 3.9+
and portable Bash; Poetry, eval, Git commits and tags are not used. Run from any
working directory. Set PYTHON to one interpreter executable if needed
(for example the absolute path to your virtual environment's Python).

Install build-time tools into your chosen development environment:
`python -m pip install build twine`. They are not terminal runtime dependencies.
An isolated build may need access to the configured Python package index to
obtain setuptools and wheel.

## Release workflow

The distribution name is `infer-insights`. Wheel and source archive filenames
use `infer_insights`. The installed command and Python package are both `olmon`.

From the OLMON directory:

```bash
python utils/release_tools.py --version
./utils/package.sh 0.2.1
./utils/publish.sh 0.2.1 testpypi --dry-run
./utils/test_wheel_install.sh 0.2.1 dist/releases/0.2.1/infer_insights-0.2.1-py3-none-any.whl
# Explicit upload commands, only when ready to publish:
./utils/publish.sh 0.2.1 testpypi
./utils/publish.sh 0.2.1 pypi
```

Every wrapper supports --help. These new OLMON wrappers use positional version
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
an OLMON server. Credentials, whitespace, backslashes and non-HTTP(S) schemes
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
