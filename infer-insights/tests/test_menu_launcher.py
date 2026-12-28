"""Exercise the menu utility in isolated per-user directories."""
# Author: clive
# Date: 28-Dec-2026
# Description: Check dashboard menu installation, commands, icons and removal.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "utils/launcher-setup.py"
SPEC = importlib.util.spec_from_file_location("menu_launcher", SCRIPT)
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """Provide console scripts in a checkout separate from the invoking shell."""
    root = tmp_path / "my checkout"
    scripts = root / ".venv/bin"
    scripts.mkdir(parents=True)
    for command in ("olmon", "gufomon"):
        path = scripts / command
        path.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@"\n', encoding="utf-8")
        path.chmod(0o755)
    monkeypatch.setattr(launcher, "ROOT", root)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "my data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.chdir(tmp_path)
    return scripts


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *args])
    return launcher.main()


@pytest.mark.parametrize("helper", [None, "omarchy-launch-tui", "xdg-terminal-exec"])
def test_linux_menu(checkout, tmp_path, monkeypatch, helper):
    """Both Linux menus start the checkout commands and use distinct icons."""
    monkeypatch.setattr(sys, "platform", "linux")
    if helper:
        terminal = tmp_path / helper
        terminal.write_text('#!/bin/sh\nexec "$@"\n', encoding="utf-8")
        terminal.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert run(monkeypatch, "add") == 0
    assert run(monkeypatch, "add") == 0
    menu = tmp_path / "my data/applications"
    assert len(list(menu.iterdir())) == 4
    config = menu / "infer-insights-config.desktop"
    assert "Name=Infer-Insights Menu Configuration" in config.read_text()
    assert f'"{SCRIPT}" "configure"' in config.read_text()
    for target in ("olmon", "gufomon", "olmon-tui"):
        entry = menu / f"infer-insights-{target}.desktop"
        fields = dict(line.split("=", 1) for line in entry.read_text().splitlines()
                      if "=" in line)
        terminal_needed = target.endswith("-tui") and not helper
        assert fields["Terminal"] == str(terminal_needed).lower()
        assert fields["Name"] == launcher.TARGETS[target]
        if helper:
            assert (str(terminal) in fields["Exec"]) == target.endswith("-tui")
        icon = launcher.ICONS / "Linux" / (target + ".png")
        assert Path(fields["Icon"]).read_bytes() == icon.read_bytes()
        command = checkout / target.split("-")[0]
        expected = [str(command)]
        if not target.endswith("-tui"):
            expected.extend(["--web", "--open-browser"])
        result = subprocess.run(shlex.split(fields["Exec"]), check=True,
                                capture_output=True, text=True, timeout=5)
        assert result.stdout.splitlines() == expected
    assert not (tmp_path / "Desktop").exists()
    shutil.rmtree(checkout)
    assert run(monkeypatch, "remove", "olmon") == 0
    assert len(list(menu.iterdir())) == 3
    assert run(monkeypatch, "remove") == 0
    assert run(monkeypatch, "remove") == 0
    assert not list(menu.iterdir())
    assert not list((tmp_path / "my data/infer-insights").iterdir())


def test_environment_fallback_and_missing_command(checkout, tmp_path, monkeypatch):
    """Resolve an active environment once and fail clearly if absent."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    active = tmp_path / "active"
    monkeypatch.setenv("VIRTUAL_ENV", str(active))
    active.mkdir()
    checkout.rename(active / "bin")
    assert run(monkeypatch, "add", "olmon-tui") == 0
    entry = tmp_path / "my data/applications/infer-insights-olmon-tui.desktop"
    assert str(active / "bin/olmon") in entry.read_text()
    (active / "bin/gufomon").unlink()
    assert run(monkeypatch, "add", "gufomon") == 1
    assert list(entry.parent.iterdir()) == [entry]


def test_reject_multiline_command(checkout, tmp_path, monkeypatch):
    """An environment path cannot inject additional desktop fields."""
    monkeypatch.setattr(sys, "platform", "linux")
    unsafe = tmp_path / "bad\nHidden=true"
    checkout.rename(unsafe)
    monkeypatch.setenv("PATH", str(unsafe))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    assert run(monkeypatch, "add", "olmon") == 1
    assert not list(tmp_path.rglob("*.desktop"))


def test_preserve_foreign_and_edited_entries(checkout, tmp_path, monkeypatch):
    """Collisions, edits and links never authorise deleting another file."""
    monkeypatch.setattr(sys, "platform", "linux")
    menu, data = launcher._locations()
    menu.mkdir(parents=True)
    entry = menu / "infer-insights-olmon.desktop"
    entry.write_text("mine")
    assert run(monkeypatch, "add", "olmon") == 1
    assert entry.read_text() == "mine"
    assert not (data / "olmon.png").exists()
    entry.unlink()
    assert run(monkeypatch, "add", "olmon") == 0
    entry.write_text("edited")
    assert run(monkeypatch, "remove", "olmon") == 1
    assert entry.read_text() == "edited"
    entry.unlink()
    entry.symlink_to(tmp_path / "missing")
    assert run(monkeypatch, "remove", "olmon") == 1
    assert entry.is_symlink()


def test_mac_bundle(checkout, tmp_path, monkeypatch):
    """Check the bundle metadata and run the same command Terminal receives."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert run(monkeypatch, "add", "gufomon-tui") == 0
    contents = tmp_path / "Applications/GufoMon (TUI).app/Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    launch = contents / "MacOS" / info["CFBundleExecutable"]
    assert os.access(launch, os.X_OK)
    assert (contents / "Resources" / info["CFBundleIconFile"]).is_file()
    runner = contents / "Resources/dashboard.command"
    subprocess.run(["bash", "-n", launch], check=True, timeout=5)
    result = subprocess.run([runner], check=True, capture_output=True,
                            text=True, timeout=5)
    assert result.stdout.strip() == str(checkout / "gufomon")
    assert run(monkeypatch, "remove") == 0
    assert not contents.parent.exists()


def test_windows_start_menu(checkout, tmp_path, monkeypatch):
    """Check the Start Menu destination and WSL link inputs without COM."""
    monkeypatch.setattr(sys, "platform", "win32")
    calls = []

    def windows(args, **kwargs):
        calls.append(args)
        if args[2] == "wslpath":
            return subprocess.CompletedProcess(args, 0, b"/mnt/c/my checkout\n")
        if args[2] == "which":
            return subprocess.CompletedProcess(args, 0, args[3].encode())
        env = kwargs["env"]
        assert env["II_ARGUMENTS"] == (
            '--exec "/mnt/c/my checkout/.venv/bin/olmon" --web --open-browser'
        )
        assert env["II_ICON"].endswith("OlMon (Web).ico")
        Path(env["II_LINK"]).write_bytes(b"shortcut")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(shutil, "which", lambda name: "wsl.exe")
    monkeypatch.setattr(subprocess, "run", windows)
    assert run(monkeypatch, "add", "olmon") == 0
    menu = tmp_path / "Roaming/Microsoft/Windows/Start Menu/Programs"
    assert (menu / "OlMon (Web).lnk").read_bytes() == b"shortcut"
    assert run(monkeypatch, "remove") == 0
    assert not list(menu.iterdir())
    assert len(calls) == 3


@pytest.mark.parametrize("setting", [None, "", "relative/path"])
def test_xdg_default(checkout, tmp_path, monkeypatch, setting):
    """Use the home directory for absent or invalid XDG values."""
    monkeypatch.setattr(sys, "platform", "linux")
    if setting is None:
        monkeypatch.delenv("XDG_DATA_HOME")
    else:
        monkeypatch.setenv("XDG_DATA_HOME", setting)
    assert run(monkeypatch, "add", "olmon") == 0
    entry = tmp_path / ".local/share/applications/infer-insights-olmon.desktop"
    assert entry.exists()
    assert run(monkeypatch, "remove", "olmon") == 0
    assert not entry.exists()


def test_repair_moved_environment(checkout, tmp_path, monkeypatch, capsys):
    """Moving the venv makes the old command stale until reinstallation."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    assert run(monkeypatch, "add", "olmon") == 0
    new = tmp_path / "new environment"
    new.mkdir()
    checkout.rename(new / "bin")
    assert run(monkeypatch, "status", "olmon") == 1
    assert "Stale" in capsys.readouterr().err
    monkeypatch.setenv("VIRTUAL_ENV", str(new))
    assert run(monkeypatch, "add", "olmon") == 0
    menu, data = launcher._locations()
    entry = menu / "infer-insights-olmon.desktop"
    assert str(new / "bin/olmon") in entry.read_text()
    assert run(monkeypatch, "status") == 0
    (data / "olmon.png").unlink()
    assert run(monkeypatch, "add", "olmon") == 0
    assert (data / "olmon.png").is_file()
    (new / "bin/olmon").write_text("#!/missing/venv/bin/python\n")
    assert run(monkeypatch, "status") == 1
    assert run(monkeypatch, "remove") == 0


@pytest.mark.parametrize("browser", ["omarchy-launch-webapp", "xdg-open"])
def test_service_menu(checkout, tmp_path, monkeypatch, browser):
    """Keep an existing service URL through repeated installation and checks."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    opener = tmp_path / browser
    opener.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    opener.chmod(0o755)
    url = "http://192.0.2.5:8765/"
    assert run(monkeypatch, "add", "olmon", "--site", url) == 0
    assert run(monkeypatch, "add", "olmon") == 0
    assert run(monkeypatch, "status", "olmon") == 0
    entry = launcher._locations()[0] / "infer-insights-olmon.desktop"
    line = next(s for s in entry.read_text().splitlines() if s.startswith("Exec="))
    assert shlex.split(line[5:]) == [str(opener), url]
    for bad in ("http://0.0.0.0/", "http://[::]/", "file:///tmp", "http://a:b@host/"):
        assert run(monkeypatch, "add", "olmon", "--site", bad) == 1
        assert line in entry.read_text()
    assert run(monkeypatch, "remove", "olmon") == 0


def test_configuration_menu(checkout, monkeypatch):
    """The configuration entry can add and remove the optional TUI."""
    monkeypatch.setattr(sys, "platform", "linux")
    answers = iter(["5", "add", ""])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert run(monkeypatch, "configure") == 0
    menu, _ = launcher._locations()
    entry = menu / "infer-insights-gufomon-tui.desktop"
    assert entry.is_file()
    answers = iter(["5", "remove", ""])
    assert run(monkeypatch, "configure") == 0
    assert not entry.exists()


def test_upgrade_owned_menu_without_activation(checkout, tmp_path, monkeypatch):
    """Repair earlier entries and retain the environment in desktop sessions."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", "")
    active = tmp_path / "monitor venv"
    active.mkdir()
    checkout.rename(active / "bin")
    monkeypatch.setenv("VIRTUAL_ENV", str(active))
    assert run(monkeypatch, "add", "olmon") == 0
    menu, data = launcher._locations()
    entry = menu / "infer-insights-olmon.desktop"
    receipt = data / "olmon.json"
    entry.write_text("[Desktop Entry]\nName=OlMon\n")
    receipt.write_text(json.dumps({
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in [entry, data / "olmon.png"]
    }))
    assert run(monkeypatch, "status", "olmon") == 1
    assert run(monkeypatch, "add", "olmon") == 0
    assert "Name=OlMon (Web)" in entry.read_text()
    monkeypatch.delenv("VIRTUAL_ENV")
    assert run(monkeypatch, "status", "olmon") == 0
    before = entry.stat().st_mtime_ns
    assert run(monkeypatch, "add", "olmon") == 0
    assert entry.stat().st_mtime_ns == before
    receipt.unlink()
    assert run(monkeypatch, "remove") == 0
    assert entry.exists()
