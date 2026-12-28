#!/usr/bin/env python3
# Author: clive
# Date: 28-Dec-2026
# Description: Add or remove current-user Infer Insights application menu entries.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
"""Manage OlMon and GufoMon web and terminal launchers.

Runs both from a source checkout (via utils/launcher-setup.py or directly) and
as the installed launcher-setup console script.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

# In a checkout this is the repository root, which owns the optional .venv/bin
# search; installed, it points inside site-packages where no .venv exists.
ROOT = Path(__file__).resolve().parents[2]
ICONS = Path(__file__).resolve().parent / "launcher_icons"
TARGETS = {
    "olmon-tui": "OlMon (TUI)",
    "olmon": "OlMon (Web)",
    "gufomon": "GufoMon (Web)",
    "config": "Infer-Insights Menu Configuration",
    "gufomon-tui": "GufoMon (TUI)",
}
DEFAULTS = ("olmon-tui", "olmon", "gufomon", "config")
WEB_ARGS = ["--web", "--open-browser"]
SCRIPT_HEADER = """#!/usr/bin/env bash
# Author: clive
# Date: 28-Dec-2026
# Description: Start the selected Infer Insights dashboard.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.
set -euo pipefail
"""


def _locations() -> tuple[Path, Path]:
    """Return the current user's menu and private launcher data directories."""
    if sys.platform == "linux":
        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not data.is_absolute():
            data = Path.home() / ".local/share"
        return data / "applications", data / "infer-insights"
    if sys.platform == "darwin":
        data = Path.home() / "Library/Application Support/Infer Insights"
        return Path.home() / "Applications", data
    if sys.platform == "win32":
        roaming = Path(os.environ["APPDATA"])
        if not roaming.is_absolute():
            raise ValueError("APPDATA must be an absolute path")
        menu = roaming / "Microsoft/Windows/Start Menu/Programs"
        return menu, roaming / "Infer Insights"
    raise ValueError(f"Unsupported platform: {sys.platform}")


def _usable(path: Path) -> bool:
    """Reject console scripts still pointing at a removed interpreter."""
    if not path.is_file() or not os.access(path, os.X_OK):
        return False
    with path.open("rb") as stream:
        header = stream.readline(4096)
    if header.startswith(b"#!/"):
        interpreter = header[2:].split()[0]
        return os.access(interpreter, os.X_OK)
    return True


def _entry_point(command: str, saved: str = "") -> str:
    """Capture the installed command independently of the menu's PATH."""
    local_bin = ROOT / ".venv/bin"
    if sys.platform == "win32":
        # The monitor imports termios, so resolve its Linux command in WSL.
        result = subprocess.run(
            ["wsl.exe", "--exec", "wslpath", "-u", str(ROOT)],
            check=True, capture_output=True, timeout=15,
        )
        checkout = result.stdout.decode().strip()
        if not checkout.startswith("/"):
            raise ValueError("Cannot determine the checkout path in WSL")
        probe = subprocess.run(
            ["wsl.exe", "--exec", "which", f"{checkout}/.venv/bin/{command}", command],
            capture_output=True, timeout=15,
        )
        paths = probe.stdout.decode().splitlines()
        if paths and paths[0].startswith("/"):
            return paths[0]
        raise ValueError(f"Install {command} in the default WSL distribution")

    directories = []
    active = os.environ.get("VIRTUAL_ENV")
    if active and Path(active).is_absolute():
        directories.append(Path(active) / "bin")
    # Menu sessions rarely inherit the virtual environment used to install.
    if saved and Path(saved).is_absolute() and Path(saved).name == command:
        directories.append(Path(saved).parent)
    directories.extend([local_bin, Path(sys.executable).parent])
    for directory in dict.fromkeys(directories):
        candidate = directory / command
        if _usable(candidate):
            return str(candidate.absolute())
    found = shutil.which(command)
    if found and _usable(Path(found)):
        return str(Path(found).absolute())
    raise ValueError(
        f"Cannot find {command}. Install infer-insights[web] in "
        f"{local_bin.parent} or activate its environment."
    )


def _dashboard(site: str) -> list[str]:
    """Open a running Linux dashboard directly through the desktop browser."""
    if not isinstance(site, str) or any(
        c.isspace() or ord(c) < 32 or ord(c) == 127 or c == "\\" for c in site
    ):
        raise ValueError("Provide a dashboard URL without whitespace or backslashes")
    url = urlsplit(site)
    if (url.scheme not in ("http", "https") or not url.hostname
            or url.username is not None or url.password is not None or url.port == 0):
        raise ValueError("Provide an HTTP(S) dashboard URL without credentials")
    if url.hostname in ("0.0.0.0", "::"):
        raise ValueError("Use a reachable dashboard address such as 127.0.0.1")
    browser = shutil.which("omarchy-launch-webapp") or shutil.which("xdg-open")
    if not browser:
        raise ValueError("Cannot find omarchy-launch-webapp or xdg-open")
    return [str(Path(browser).absolute()), site]


def _command(target: str, saved: str = "", site: str | None = None,
             host: str | None = None, bind: str | None = None,
             port: int | None = None) -> list[str]:
    """Keep configuration available independently of the monitor venv."""
    if site is not None:
        if sys.platform != "linux" or target not in ("olmon", "gufomon"):
            raise ValueError("Select a Linux web launcher for --site")
        return _dashboard(site)
    if target == "config":
        python = getattr(sys, "_base_executable", None) or sys.executable
        args = [str(Path(python).absolute()), str(Path(__file__).resolve()), "configure"]
    else:
        executable = _entry_point(target.removesuffix("-tui"), saved)
        args = [executable] if target.endswith("-tui") else [executable, *WEB_ARGS]
        if host is not None:
            args.extend(["--host", host])
        if bind is not None:
            args.extend(["--bind", bind])
        if port is not None:
            args.extend(["--port", str(port)])
        if target == "gufomon" and sys.platform == "linux":
            browser = next((path for name in ("google-chrome", "chromium", "chromium-browser")
                            if (path := shutil.which(name))), None)
            if not browser:
                raise ValueError("Install Google Chrome or Chromium for the app window")
            args = ["/usr/bin/env", "BROWSER=" + shlex.quote(browser) + " --app=%s &",
                    "INFER_INSIGHTS_REUSE_GUFOMON=1", *args]
    return args


def _gufo_host(host: str) -> str:
    """Validate a Gufo service address before saving it in a launcher."""
    if not host or any(c.isspace() or ord(c) < 32 or c == "\\" for c in host):
        raise ValueError("Provide a Gufo host without whitespace or backslashes")
    url = urlsplit(host if "://" in host else "http://" + host)
    if (url.scheme not in ("http", "https") or not url.hostname
            or url.username is not None or url.password is not None
            or url.path not in ("", "/") or url.query or url.fragment
            or url.port == 0):
        raise ValueError("Provide an HTTP(S) Gufo host without credentials or a path")
    return host


def _needs_terminal(target: str) -> bool:
    return target.endswith("-tui") or target == "config"


def _terminal(target: str) -> list[str]:
    """Let the desktop choose its terminal when no native helper exists."""
    if sys.platform != "linux" or not _needs_terminal(target):
        return []
    for name in ("omarchy-launch-tui", "xdg-terminal-exec"):
        helper = shutil.which(name)
        if helper:
            return [str(Path(helper).absolute())]
    return []


def _desktop_entry(name: str, args: list[str], icon: Path, terminal: bool) -> bytes:
    """Encode the Exec argument layer before desktop string escaping."""
    if any(c in arg for arg in [*args, str(icon)] for c in "\r\n\t"):
        raise ValueError("Launcher paths must occupy one line")
    words = []
    for arg in args:
        escaped = "".join("\\" + c if c in '\\"$`' else c for c in arg)
        words.append('"' + escaped.replace("%", "%%") + '"')
    command = " ".join(words).replace("\\", "\\\\")
    icon_path = str(icon).replace("\\", "\\\\")
    return (
        "[Desktop Entry]\nType=Application\n"
        f"Name={name}\nExec={command}\nIcon={icon_path}\n"
        f"Terminal={str(terminal).lower()}\nCategories=System;Monitor;\n"
    ).encode()


def _windows_link(name: str, args: list[str], icon: Path) -> bytes:
    """Build a Start Menu link with Windows Script Host via PowerShell."""
    script = """
    # Create a shortcut in the temporary output directory.
    Set-StrictMode -Version Latest
    $ErrorActionPreference = 'Stop'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($env:II_LINK)
    $link.TargetPath = $env:II_PROGRAM
    $link.Arguments = $env:II_ARGUMENTS
    $link.IconLocation = $env:II_ICON + ',0'
    $link.Description = $env:II_NAME
    $link.Save()
    """
    if name == TARGETS["config"]:
        program, *arguments = args
    else:
        program = shutil.which("wsl.exe")
        if not program:
            raise ValueError("Install WSL to run the monitors")
        arguments = ["--exec", *args]
    with tempfile.TemporaryDirectory() as directory:
        link = Path(directory) / "launcher.lnk"
        env = dict(os.environ, II_LINK=str(link), II_NAME=name, II_ICON=str(icon),
                   II_PROGRAM=program, II_ARGUMENTS=subprocess.list2cmdline(arguments))
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env=env, check=True, capture_output=True, timeout=30,
        )
        return link.read_bytes()


def _entry_name(target: str, hostname: str | None = None) -> str:
    """Return the displayed menu title for a target and optional host label."""
    return TARGETS[target] + (f" ({hostname})" if hostname else "")


def _entry_key(target: str, hostname: str | None = None) -> str:
    """Return a collision-resistant filename component for a named entry."""
    if hostname is None:
        return target
    digest = hashlib.sha256(hostname.encode("ascii")).hexdigest()[:24]
    return f"{target}-named-{digest}"


def _paths(target: str, menu: Path, data: Path, *, legacy: bool = False,
           hostname: str | None = None) -> list[Path]:
    """Limit removal to known filenames even if the receipt changes."""
    name = _entry_name(target, hostname)
    key = _entry_key(target, hostname)
    if legacy:
        name = name.replace(" (Web)", "").replace(" (TUI)", "-TUI")
    if sys.platform == "linux":
        return [
            menu / f"infer-insights-{key}.desktop",
            data / (key + ".png"),
        ]
    if sys.platform == "win32":
        file_name = name if hostname is None else f"{name} [{key}]"
        return [menu / f"{file_name}.lnk", data / (file_name + ".ico")]
    file_name = name if hostname is None else f"{name} [{key}]"
    contents = menu / f"{file_name}.app/Contents"
    return [
        contents / "MacOS/launch",
        contents / "Resources" / (name + ".icns"),
        contents / "Resources/dashboard.command",
        contents / "Info.plist",
    ]


def _files(
    target: str, paths: list[Path], args: list[str], helper: list[str],
    hostname: str | None = None,
) -> dict[Path, bytes]:
    """Build all files for one launcher before publishing its menu entry."""
    name = _entry_name(target, hostname)
    entry, icon, *support = paths
    folders = {"linux": "Linux", "win32": "Windows", "darwin": "macOS"}
    stem = "olmon" if target == "config" else target
    resource = stem
    if sys.platform != "linux":
        resource = TARGETS[stem].replace(" (Web)", "").replace(" (TUI)", "-TUI")
    image = (ICONS / folders[sys.platform] / (resource + icon.suffix)).read_bytes()
    if sys.platform == "linux":
        terminal = _needs_terminal(target) and not helper
        entry_data = _desktop_entry(name, [*helper, *args], icon, terminal)
        return {icon: image, entry: entry_data}
    if sys.platform == "win32":
        return {icon: image, entry: _windows_link(name, args, icon)}

    runner, plist = support
    info = {
        "CFBundleName": name,
        "CFBundleIdentifier": f"org.infer-insights.{_entry_key(target, hostname)}",
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "launch",
        "CFBundleIconFile": name + ".icns",
        "CFBundleVersion": "1",
    }
    return {
        plist: plistlib.dumps(info),
        icon: image,
        runner: (SCRIPT_HEADER + "exec " + shlex.join(args) + "\n").encode(),
        entry: (
            SCRIPT_HEADER
            + 'exec /usr/bin/open -a Terminal "${0%/*}/../Resources/dashboard.command"\n'
        ).encode(),
    }


def _check_paths(paths: list[Path], menu: Path, data: Path) -> None:
    for path in paths:
        for parent in path.parents:
            if parent in (menu.parent, data.parent):
                break
            if parent.is_symlink():
                raise ValueError(f"Refusing symbolic link: {parent}")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"Expected a regular file: {path}")


def _digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _remove(paths: list[Path], receipt: Path | None) -> None:
    """Remove the menu entry before its supporting files."""
    for path in paths:
        path.unlink(missing_ok=True)
    if sys.platform == "darwin":
        contents = paths[0].parents[1]
        folders = (contents / "MacOS", contents / "Resources", contents, contents.parent)
        for folder in folders:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
    if receipt is not None:
        receipt.unlink()


def _publish(files: dict[Path, bytes], existing: set[Path]) -> None:
    """Write new files exclusively and restore verified files on failure."""
    previous: dict[Path, bytes] = {}
    created: list[Path] = []
    try:
        for path, blob in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if path in existing:
                previous[path] = path.read_bytes()
                if previous[path] == blob:
                    continue
                with tempfile.TemporaryDirectory(dir=path.parent) as directory:
                    staged = Path(directory) / path.name
                    staged.write_bytes(blob)
                    if path.name in ("launch", "dashboard.command"):
                        staged.chmod(0o755)
                    staged.replace(path)
            else:
                with path.open("xb") as stream:
                    created.append(path)
                    stream.write(blob)
                if path.name in ("launch", "dashboard.command"):
                    path.chmod(0o755)
    except OSError:
        for path in reversed(created):
            path.unlink(missing_ok=True)
        for path, old in previous.items():
            path.write_bytes(old)
        raise


def _verify(
    target: str, menu: Path, data: Path, receipt: Path, paths: list[Path],
    hostname: str | None = None,
) -> tuple[list[Path], set[Path], dict]:
    """Accept earlier receipts only for their original, fixed filenames."""
    hashes = json.loads(receipt.read_text(encoding="utf-8"))
    if not isinstance(hashes, dict):
        raise ValueError(f"Invalid launcher receipt: {receipt}")
    if "command" not in hashes and target != "config" and hostname is None:
        paths = _paths(target, menu, data, legacy=True)
        _check_paths(paths, menu, data)
    for path in paths:
        digest = hashes.get(path.name)
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f"Invalid launcher receipt: {receipt}")
        if path.exists() and _digest(path.read_bytes()) != digest:
            raise ValueError(f"Refusing to change unrecognised file: {path}")
    return paths, {path for path in paths if path.exists()}, hashes


def _manage(
    action: str, target: str, menu: Path, data: Path, site: str | None = None,
    host: str | None = None, bind: str | None = None, port: int | None = None,
    hostname: str | None = None,
) -> None:
    """Verify ownership before any removal, migration or repair."""
    name = _entry_name(target, hostname)
    receipt = data / (_entry_key(target, hostname) + ".json")
    paths = _paths(target, menu, data, hostname=hostname)
    _check_paths([receipt, *paths], menu, data)
    installed = receipt.exists()
    if not installed and action != "add":
        print(f"Absent: {name}")
        return

    old, existing, hashes = paths, set(), {}
    if installed:
        old, existing, hashes = _verify(target, menu, data, receipt, paths, hostname)
    if action == "remove":
        _remove(old, receipt)
        print(f"Removed {old[0]}")
        return

    saved = hashes.get("command", [])
    if not isinstance(saved, list) or not all(isinstance(arg, str) for arg in saved):
        raise ValueError(f"Invalid command in receipt: {receipt}")
    if host is not None:
        host = _gufo_host(host)
        site = None
    elif site is not None:
        host = None
    else:
        site = hashes.get("site") if bind is None and port is None else None
        host = hashes.get("host")
        if host is not None:
            host = _gufo_host(host)
    if site is None:
        bind = bind if bind is not None else hashes.get("bind")
        port = port if port is not None else hashes.get("port")
        if bind is not None and (not isinstance(bind, str) or not bind
                                 or any(c.isspace() or ord(c) < 32 for c in bind)):
            raise ValueError("Provide a listening address without whitespace")
        if port is not None and (not isinstance(port, int) or not 1 <= port <= 65535):
            raise ValueError("Port must be between 1 and 65535")
    else:
        bind = port = None
    try:
        saved_executable = next((arg for arg in saved if Path(arg).name == target.removesuffix("-tui")), "")
        args = _command(target, saved_executable, site, host, bind, port)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        if installed:
            raise ValueError(f"Stale {name}: {exc}") from exc
        raise
    helper = _terminal(target)
    complete = old == paths and len(existing) == len(paths)
    if installed and complete and saved == args and hashes.get("terminal") == helper:
        print(f"Already installed: {name} at {paths[0]}")
        return
    if action == "status":
        raise ValueError(f"Stale {name}. Run add {target} with the same --hostname to repair it" if hostname else f"Stale {name}. Run add {target} to repair it")
    if sys.platform == "darwin" and (not installed or old != paths):
        if paths[0].parents[2].exists():
            raise ValueError(f"Application already exists: {paths[0].parents[2]}")
    files = _files(target, paths, args, helper, hostname)
    record = {path.name: _digest(blob) for path, blob in files.items()}
    if site is not None:
        record["site"] = site
    if host is not None:
        record["host"] = host
    if bind is not None:
        record["bind"] = bind
    if port is not None:
        record["port"] = port
    files[receipt] = json.dumps({**record, "command": args, "terminal": helper}).encode()
    if installed:
        existing.add(receipt)
    _publish(files, existing)
    if old != paths:
        _remove(old, receipt=None)
    print(f"{'Repaired' if installed else 'Added'} {paths[0]}")


def _apply(action: str, targets: list[str], site: str | None = None,
           host: str | None = None, bind: str | None = None,
           port: int | None = None, hostname: str | None = None) -> int:
    """Report each launcher independently so a conflict cannot hide others."""
    menu, data = _locations()
    failed = False
    for target in targets:
        try:
            _manage(action, target, menu, data, site, host, bind, port, hostname)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            sys.stderr.write(f"{_entry_name(target, hostname)}: {exc}\n")
            failed = True
    return int(failed)


def _configure() -> int:
    """Offer individual menu operations without evaluating typed commands."""
    targets = list(TARGETS)
    while True:
        for index, target in enumerate(targets, 1):
            print(f"{index}. {TARGETS[target]}")
        choice = input("Select an entry (Enter to quit): ").strip()
        if not choice:
            return 0
        if choice not in {str(i) for i in range(1, len(targets) + 1)}:
            continue
        selected = [targets[int(choice) - 1]]
        _apply("status", selected)
        action = input("add to install or repair, remove to uninstall, Enter to skip: ")
        if action in ("add", "remove"):
            _apply(action, selected)


def build_parser() -> argparse.ArgumentParser:
    """Describe menu operations and the optional selection."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("add", "remove", "status", "configure"))
    parser.add_argument("target", nargs="?", choices=["all", *TARGETS])
    addresses = parser.add_mutually_exclusive_group()
    addresses.add_argument("--site", metavar="<site-url>",
                        help="open an existing Linux dashboard with add olmon or add gufomon")
    addresses.add_argument("--host", metavar="HOST",
                           help="Gufo service address for add gufomon or add gufomon-tui")
    parser.add_argument("--bind", metavar="<address>", help="GufoMon web server listening address")
    parser.add_argument("--port", type=int, metavar="<port>", help="GufoMon web server listening port")
    parser.add_argument("--hostname", metavar="<hostname>",
                        help="label a GufoMon entry for a particular host")
    return parser


def main() -> int:
    """Manage the selected launchers for the current user."""
    parser = build_parser()
    args = parser.parse_args()
    if args.hostname is not None:
        if args.action not in ("add", "status", "remove") or args.target not in ("gufomon", "gufomon-tui"):
            parser.error("--hostname requires add, status or remove with gufomon or gufomon-tui")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}", args.hostname):
            parser.error("--hostname must be 1–63 letters, digits, dots, underscores or hyphens, starting with a letter or digit")
    if args.site is not None and (
        args.action != "add" or args.target not in ("olmon", "gufomon")
    ):
        parser.error("--site requires add olmon or add gufomon")
    if args.host is not None and (
        args.action != "add" or args.target not in ("gufomon", "gufomon-tui")
    ):
        parser.error("--host requires add gufomon or add gufomon-tui")
    if (args.bind is not None or args.port is not None) and (
        args.action != "add" or args.target != "gufomon" or args.site is not None
    ):
        parser.error("--bind and --port require add gufomon without --site")
    try:
        if args.action == "configure":
            if args.target:
                parser.error("configure takes no target")
            return _configure()
        if args.target and args.target != "all":
            targets = [args.target]
        elif args.action == "add" and not args.target:
            targets = list(DEFAULTS)
        else:
            targets = list(TARGETS)
        return _apply(args.action, targets, args.site, args.host, args.bind, args.port, args.hostname)
    except (ValueError, OSError, KeyError, EOFError) as exc:
        sys.stderr.write(f"Launcher {args.action} failed: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
