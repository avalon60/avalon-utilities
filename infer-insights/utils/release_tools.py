"""Build, validate and publish OLMON releases and create URL shortcuts."""
# Author: Clive Bostock
# Date: 22-Dec-2026
# Description: Provide safe local release and dashboard launcher utilities.
# Purpose: Keep release versions and explicit desktop URL shortcuts consistent.
# Usage: python utils/release_tools.py --help
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.

from __future__ import annotations

import argparse
import ast
import configparser
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DISTRIBUTION = "infer-insights"
ARTEFACT_PREFIX = DISTRIBUTION.replace("-", "_")
SEMVER = r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
# PyPI renders the README as HTML but serves no files from the package, so
# relative image links cannot resolve there. Release builds rewrite them to
# absolute GitHub raw URLs; the repository README.md keeps relative links.
PYPI_IMAGE_BASE = ("https://raw.githubusercontent.com/avalon60/avalon-utilities"
                   "/main/infer-insights/docs/images")
RELATIVE_IMAGE_LINK = re.compile(r"\]\(docs/images/")


def _version_files() -> list[tuple[Path, str, str]]:
    pyproject = ROOT / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    section = re.search(r"(?ms)^\[project\]\s*\n(.*?)(?=^\[|\Z)", text)
    if not section:
        raise ValueError("Missing [project] metadata")
    matches = list(re.finditer(r'^version\s*=\s*["\x27]([^"\x27]+)["\x27]\s*$', section[1], re.M))
    if len(matches) != 1:
        raise ValueError("Expected one literal project version")
    init = ROOT / "src/olmon/__init__.py"
    source = init.read_text(encoding="utf-8")
    values = [node.value.value for node in ast.parse(source).body
              if isinstance(node, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "__version__"
                      for t in node.targets)
              and isinstance(node.value, ast.Constant)]
    if len(values) != 1 or values[0] != matches[0][1]:
        raise ValueError("Project and package versions must match")
    version = matches[0][1]
    if not re.fullmatch(SEMVER, version):
        raise ValueError("Only stable MAJOR.MINOR.PATCH versions are supported")
    return [(pyproject, text, version), (init, source, version)]


def current_version() -> str:
    """Return the synchronised stable version.

    Returns:
        The version shared by project metadata and the package.

    Raises:
        ValueError: Versions are absent, inconsistent or unsupported.
    """
    return _version_files()[0][2]


def _require_version(version: str) -> None:
    if version != current_version():
        raise ValueError("Explicit version does not match both version files")


def bump_version(part: str, dry_run: bool = False) -> str:
    """Increment both versions without invoking Git.

    Args:
        part: One of major, minor or patch.
        dry_run: Report the result without writing files.

    Returns:
        The proposed or written version.
    """
    files = _version_files()
    numbers = list(map(int, files[0][2].split(".")))
    index = ("major", "minor", "patch").index(part)
    numbers[index] += 1
    numbers[index + 1:] = [0] * (2 - index)
    version = ".".join(map(str, numbers))
    if dry_run:
        return version
    updates = []
    for file, text, old in files:
        name = "version" if file.name == "pyproject.toml" else "__version__"
        pattern = rf'(?m)^({name}\s*=\s*["\x27]){re.escape(old)}(["\x27])'
        updated, count = re.subn(pattern, lambda m: m[1] + version + m[2], text)
        if count != 1:
            raise ValueError(f"Ambiguous version declaration in {file.name}")
        updates.append((file, updated, text))
    written = []
    try:
        for file, updated, original in updates:
            _replace_text(file, updated)
            written.append((file, original))
    except OSError:
        for file, original in written:
            _replace_text(file, original)
        raise
    return version


def _replace_text(file: Path, text: str) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=file.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        os.chmod(temporary, file.stat().st_mode)
        os.replace(temporary, file)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _source_digest() -> str:
    files = [ROOT / name for name in ("pyproject.toml", "README.md", "MANIFEST.in")
             if (ROOT / name).is_file()]
    for directory in ("src", "utils", "docs", "tests"):
        files.extend(sorted(p for p in (ROOT / directory).rglob("*")
                            if p.is_file() and "__pycache__" not in p.parts
                            and ".pytest_cache" not in p.parts
                            and not any(part.endswith(".egg-info") for part in p.parts)
                            and not p.name.endswith((".pyc", ".pyo"))))
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(ROOT).as_posix().encode())
        digest.update(b"\0" + file.read_bytes() + b"\0")
    return digest.hexdigest()


def _run(arguments: list[str], cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    subprocess.run(arguments, cwd=cwd, env=env, check=True, timeout=600)


def _wheel_name(version: str) -> str:
    return f"{ARTEFACT_PREFIX}-{version}-py3-none-any.whl"


def _release_names(version: str) -> set[str]:
    return {_wheel_name(version), f"{ARTEFACT_PREFIX}-{version}.tar.gz"}


def _pypi_readme_text(text: str) -> str:
    """Rewrite relative README image links into absolute PyPI-safe URLs.

    Only Markdown links into docs/images/ are touched; documentation links
    such as docs/architecture.md remain relative.

    Args:
        text: Repository README.md content.

    Returns:
        Content whose image links resolve when PyPI renders the description.
    """
    return RELATIVE_IMAGE_LINK.sub(f"]({PYPI_IMAGE_BASE}/", text)


def _stage_release_sources(destination: Path) -> None:
    """Copy project sources for a release build with PyPI-safe README links.

    The build runs from this copy so generated metadata carries absolute
    image URLs while the repository README keeps its relative links.

    Args:
        destination: New empty directory for the staged sources.
    """
    shutil.copytree(ROOT, destination, ignore=shutil.ignore_patterns(
        "dist", "build", "__pycache__", ".pytest_cache", "*.egg-info"))
    readme = destination / "README.md"
    if readme.is_file():
        readme.write_text(_pypi_readme_text(readme.read_text(encoding="utf-8")),
                          encoding="utf-8")


def build_release(version: str) -> Path:
    """Build into a fresh directory and retain a release integrity manifest.

    The build runs from a staged copy of the sources whose README image links
    are absolute, so published metadata renders images on PyPI.

    Args:
        version: Exact version expected in both version files.

    Returns:
        The new release directory; existing releases are never overwritten.
    """
    _require_version(version)
    destination = ROOT / "dist/releases" / version
    if destination.exists():
        raise ValueError("Release exists; remove or archive it explicitly first")
    source_digest = _source_digest()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        output = Path(scratch) / "artefacts"
        source_stage = Path(scratch) / "source"
        _stage_release_sources(source_stage)
        _run([sys.executable, "-m", "build", "--sdist", "--wheel",
              "--outdir", str(output)], cwd=source_stage)
        files = sorted(output.iterdir())
        expected = _release_names(version)
        if {p.name for p in files} != expected:
            raise ValueError("Build did not produce the exact expected release pair")
        if _source_digest() != source_digest:
            raise ValueError("Sources changed during build; rebuild before publishing")
        manifest = {"version": version, "source_sha256": source_digest,
                    "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in files}}
        (output / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        # mkdir reserves the destination; no replacement of an existing release.
        destination.mkdir()
        for file in output.iterdir():
            shutil.copy2(file, destination / file.name)
    return destination


def release_files(version: str) -> list[Path]:
    """Verify release hashes, exact contents and source freshness.

    Args:
        version: Explicit current release version.

    Returns:
        The validated wheel and sdist paths.

    Raises:
        ValueError: A release is stale, incomplete or modified.
    """
    _require_version(version)
    directory = ROOT / "dist/releases" / version
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    names = _release_names(version)
    if (manifest.get("version") != version
            or manifest.get("source_sha256") != _source_digest()
            or set(manifest.get("files", {})) != names
            or {p.name for p in directory.iterdir()} != names | {"manifest.json"}):
        raise ValueError("Release manifest is stale or incomplete; rebuild")
    files = [directory / name for name in sorted(names)]
    for file in files:
        if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != manifest["files"][file.name]:
            raise ValueError("Release artefact failed integrity check")
    return files


def _twine_environment(repository: str) -> dict[str, str]:
    """Pass named PyPI credentials to Twine without changing its fixed URL."""
    environment = os.environ.copy()
    config = configparser.RawConfigParser()
    config_path = Path(environment.get("TWINE_CONFIG_FILE", "~/.pypirc")).expanduser()
    try:
        config.read(config_path, encoding="utf-8")
        for option, variable in (("username", "TWINE_USERNAME"),
                                 ("password", "TWINE_PASSWORD")):
            if not environment.get(variable) and config.has_option(repository, option):
                environment[variable] = config.get(repository, option)
    except (configparser.Error, OSError) as exc:
        raise ValueError("Could not read Twine configuration") from exc
    return environment


def publish_release(version: str, repository: str, dry_run: bool) -> None:
    """Check and optionally upload one exact validated release.

    Args:
        version: Explicit current version.
        repository: pypi or testpypi.
        dry_run: Validate locally and skip upload.
    """
    if repository not in ("pypi", "testpypi"):
        raise ValueError("Repository must be pypi or testpypi")
    files = [str(file) for file in release_files(version)]
    _run([sys.executable, "-m", "twine", "check"] + files)
    if not dry_run:
        _run([sys.executable, "-m", "twine", "upload",
              "--repository-url", {"pypi": "https://upload.pypi.org/legacy/",
                                   "testpypi": "https://test.pypi.org/legacy/"}[repository]] + files,
             env=_twine_environment(repository))


def _launcher_bytes(platform: str, url: str) -> tuple[str, bytes]:
    parsed = urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
            or "\\" in url):
        raise ValueError("Provide an HTTP(S) URL without credentials or whitespace")
    parsed.port  # Validate an explicit port before creating anything.
    if platform == "linux":
        name = "olmon.desktop"
        # Exec quoting precedes the desktop-entry string escaping layer.
        quoted = "".join("\\" + char if char in ('"', '$', '`') else char
                         for char in url)
        quoted = quoted.replace("\\", "\\\\").replace("%", "%%")
        content = ("# Author: Clive Bostock\n# Date: 22-Dec-2026\n"
                   "# Purpose: Open the configured OLMON dashboard URL.\n"
                   "# Usage: Open this shortcut with the desktop environment.\n"
                   "[Desktop Entry]\nVersion=1.0\nType=Application\n"
                   "Name=OLMON dashboard\nX-OLMON-URL=" + url + "\n"
                   'Exec=xdg-open "' + quoted + '"\n'
                   "Terminal=false\nCategories=Utility;\nIcon=utilities-system-monitor\n")
        data = content.encode("utf-8")
    elif platform == "windows":
        name = "olmon.url"
        data = ("; Author: Clive Bostock\r\n; Date: 22-Dec-2026\r\n"
                "; Purpose: Open the configured OLMON dashboard URL.\r\n"
                "; Usage: Open this Internet shortcut.\r\n"
                "[InternetShortcut]\r\nURL=" + url + "\r\n").encode("utf-8")
    elif platform == "macos":
        name = "olmon.webloc"
        data = plistlib.dumps({"URL": url})
        data = data.replace(b"<plist", b"<!-- Author: Clive Bostock; Date: 22-Dec-2026; Purpose: Open OLMON dashboard; Usage: Open this shortcut. -->\n<plist", 1)
    else:
        raise ValueError("Platform must be linux, windows or macos")
    return name, data


def create_launcher(platform: str, url: str, destination: Path) -> Path:
    """Create a URL shortcut without overwriting an existing file.

    Args:
        platform: linux, windows or macos.
        url: HTTP(S) dashboard URL.
        destination: Explicit existing output directory.

    Returns:
        The new shortcut path.
    """
    name, data = _launcher_bytes(platform, url)
    if not destination.is_dir():
        raise ValueError("Destination must be an existing directory")
    path = destination / name
    with path.open("xb") as stream:
        stream.write(data)
    return path


def manage_launcher(action: str, platform: str, destination: Path,
                    url: str = "") -> Path:
    """Create, update or delete only an owned dashboard shortcut.

    Args:
        action: create, update or delete.
        platform: Target shortcut platform.
        destination: Explicit existing directory containing the shortcut.
        url: New URL, required for create and update.

    Returns:
        The created, updated or deleted shortcut path.

    Raises:
        ValueError: The existing shortcut is foreign or is a symlink.
    """
    if action == "create":
        return create_launcher(platform, url, destination)
    if action not in ("update", "delete"):
        raise ValueError("Launcher action must be create, update or delete")
    name, _ = _launcher_bytes(platform, "http://localhost/")
    path = destination / name
    if path.is_symlink() or not path.is_file():
        raise ValueError("Shortcut must be an existing regular owned file")
    original = path.read_bytes()
    try:
        if platform == "macos":
            old_url = plistlib.loads(original)["URL"]
        else:
            prefix = "X-OLMON-URL=" if platform == "linux" else "URL="
            lines = [line[len(prefix):] for line in original.decode("utf-8").splitlines()
                     if line.startswith(prefix)]
            if len(lines) != 1:
                raise ValueError("Shortcut URL is missing or ambiguous")
            old_url = lines[0]
        _, expected = _launcher_bytes(platform, old_url)
        if original != expected:
            raise ValueError("Shortcut was not generated by this utility")
    except (KeyError, TypeError, UnicodeError, plistlib.InvalidFileException) as exc:
        raise ValueError("Shortcut was not generated by this utility") from exc
    if action == "delete":
        path.unlink()
    else:
        _, data = _launcher_bytes(platform, url)
        descriptor, temporary = tempfile.mkstemp(dir=destination)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    return path


def test_wheel(version: str, wheel: Path) -> None:
    """Install an explicit wheel into a disposable dependency-free venv.

    Args:
        version: Expected current package version.
        wheel: Explicit matching wheel to smoke test.
    """
    _require_version(version)
    if not sys.platform.startswith("linux"):
        raise ValueError("Terminal wheel smoke testing currently requires Linux")
    wheel = wheel.resolve(strict=True)
    if wheel.name != _wheel_name(version):
        raise ValueError("Wheel filename does not match current release")
    with zipfile.ZipFile(wheel) as archive:
        for asset in ("index.html", "js/dashboard.js", "css/dashboard.css",
                      "vendor/echarts.min.js"):
            archive.getinfo("olmon/web/static/" + asset)
        archive.getinfo("olmon/launcher_icons/Linux/olmon.png")
    with tempfile.TemporaryDirectory(prefix="olmon-wheel-") as scratch:
        directory = Path(scratch)
        _run([sys.executable, "-m", "venv", str(directory / "venv")])
        python = directory / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        _run([str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)], directory)
        _run([str(python), "-I", "-c",
              "import olmon, importlib.util, importlib.metadata; "
              f"assert importlib.metadata.version({DISTRIBUTION!r}) == {version!r}; "
              f"assert olmon.__version__ == {version!r}; "
              "assert importlib.util.find_spec('fastapi') is None"], directory)
        _run([str(python), "-I", "-m", "olmon", "--help"], directory)
        _run([str(python.with_name("olmon")), "--help"], directory)
        _run([str(python), "-I", "-c",
              "import olmon.gufo_cli, olmon.identity; "
              "assert olmon.identity.GUFOMON_IDENTITY.name == 'GufoMon'"], directory)
        _run([str(python.with_name("gufomon")), "--help"], directory)
        _run([str(python.with_name("launcher-setup")), "--help"], directory)


def build_parser() -> argparse.ArgumentParser:
    """Create the utility command parser.

    Returns:
        A parser with explicit release and launcher subcommands.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=current_version())
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("package", "publish", "test-wheel"):
        command = sub.add_parser(name)
        command.add_argument("version", help="exact current MAJOR.MINOR.PATCH")
        if name == "publish":
            command.add_argument("repository", choices=("pypi", "testpypi"))
            command.add_argument("--dry-run", action="store_true")
        if name == "test-wheel":
            command.add_argument("wheel", type=Path)
    bump = sub.add_parser("bump")
    bump.add_argument("part", choices=("major", "minor", "patch"))
    bump.add_argument("--dry-run", action="store_true")
    launcher = sub.add_parser("launcher")
    operations = launcher.add_subparsers(dest="action", required=True)
    for action in ("create", "update", "delete"):
        operation = operations.add_parser(action)
        operation.add_argument("platform", choices=("linux", "windows", "macos"))
        operation.add_argument("destination", type=Path, help="existing output/install directory")
        if action != "delete":
            operation.add_argument("url", help="configured HTTP(S) dashboard URL")
    return parser


def main() -> int:
    """Run the selected utility and return its process exit status.

    Returns:
        Zero on success, two on invalid input or failed operations.
    """
    try:
        args = build_parser().parse_args()
        if args.command == "package":
            print(build_release(args.version))
        elif args.command == "publish":
            publish_release(args.version, args.repository, args.dry_run)
        elif args.command == "bump":
            print(bump_version(args.part, args.dry_run))
        elif args.command == "launcher":
            print(manage_launcher(args.action, args.platform, args.destination,
                                  getattr(args, "url", "")))
        else:
            test_wheel(args.version, args.wheel)
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, KeyError,
            zipfile.BadZipFile) as exc:
        sys.stderr.write(f"OLMON utility failed: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
