"""Exercise the menu utility in isolated per-user directories."""
# Author: clive
# Date: 28-Dec-2026
# Description: Check dashboard menu installation, commands, icons and removal.
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.

import hashlib
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import time

import pytest

from olmon import launcher_setup as launcher

SCRIPT = Path(launcher.__file__).resolve()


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
    browser = tmp_path / "google-chrome"
    browser.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    browser.chmod(0o755)
    real_which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda name: str(browser)
                        if name == "google-chrome" and sys.platform == "linux"
                        else real_which(name))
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


@pytest.mark.parametrize("target", ["gufomon", "gufomon-tui"])
def test_gufo_host_launcher_survives_repair(checkout, tmp_path, monkeypatch, target):
    """A launcher starts GufoMon with its selected service after repair."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", "")
    host = "192.168.1.3:8080"
    assert run(monkeypatch, "add", target, "--host", host) == 0
    assert run(monkeypatch, "status", target) == 0
    menu, data = launcher._locations()
    entry = menu / f"infer-insights-{target}.desktop"
    (data / f"{target}.png").unlink()
    assert run(monkeypatch, "add", target) == 0
    line = next(s for s in entry.read_text().splitlines() if s.startswith("Exec="))
    result = subprocess.run(shlex.split(line[5:]), check=True, capture_output=True,
                            text=True, timeout=5)
    assert result.stdout.splitlines()[-2:] == ["--host", host]
    assert run(monkeypatch, "add", target, "--host", "http://bad/path") == 1
    assert line in entry.read_text()


def test_gufo_launcher_switches_between_site_and_host(checkout, tmp_path, monkeypatch):
    """Explicitly selecting either mode replaces the previously saved mode."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("PATH", str(tmp_path))
    opener = tmp_path / "xdg-open"
    opener.write_text("#!/bin/sh\n")
    opener.chmod(0o755)
    assert run(monkeypatch, "add", "gufomon", "--site", "http://zen:8766/") == 0
    assert run(monkeypatch, "add", "gufomon", "--host", "zen:8080") == 0
    assert run(monkeypatch, "status", "gufomon") == 0
    menu, _ = launcher._locations()
    entry = menu / "infer-insights-gufomon.desktop"
    assert '"--host" "zen:8080"' in entry.read_text()
    assert run(monkeypatch, "add", "gufomon", "--site", "http://zen:8766/") == 0
    assert run(monkeypatch, "status", "gufomon") == 0
    assert '"http://zen:8766/"' in entry.read_text()


def test_gufo_web_launcher_retains_listener_and_opens_app_window(checkout, tmp_path, monkeypatch):
    """The saved launcher starts the selected listener with app-mode browsing."""
    monkeypatch.setattr(sys, "platform", "linux")
    assert run(monkeypatch, "add", "gufomon", "--host", "zen:8080",
               "--bind", "127.0.0.1", "--port", "8767") == 0
    assert run(monkeypatch, "status", "gufomon") == 0
    menu, data = launcher._locations()
    receipt = json.loads((data / "gufomon.json").read_text())
    assert receipt["command"][1].endswith(" --app=%s &")
    (data / "gufomon.png").unlink()
    assert run(monkeypatch, "add", "gufomon") == 0
    entry = menu / "infer-insights-gufomon.desktop"
    line = next(s for s in entry.read_text().splitlines() if s.startswith("Exec="))
    result = subprocess.run(shlex.split(line[5:]), check=True, capture_output=True,
                            text=True, timeout=5)
    assert result.stdout.splitlines() == [str(checkout / "gufomon"), "--web",
        "--open-browser", "--host", "zen:8080", "--bind", "127.0.0.1",
        "--port", "8767"]
    assert run(monkeypatch, "add", "gufomon", "--port", "70000") == 1


def test_launcher_browser_setting_opens_dashboard_as_app(checkout, tmp_path, monkeypatch):
    """Python's browser opener passes the dashboard URL in app mode."""
    monkeypatch.setattr(sys, "platform", "linux")
    browser = tmp_path / "google-chrome"
    output = tmp_path / "browser-args"
    browser.write_text('#!/bin/sh\nprintf "%s" "$1" > "$APP_TEST_OUTPUT"\n')
    assert run(monkeypatch, "add", "gufomon") == 0
    _, data = launcher._locations()
    receipt = json.loads((data / "gufomon.json").read_text())
    env = dict(os.environ, APP_TEST_OUTPUT=str(output),
               BROWSER=receipt["command"][1].removeprefix("BROWSER="))
    subprocess.run([sys._base_executable, "-c", "import webbrowser; assert webbrowser.open('http://127.0.0.1:8766/')"],
                   env=env, check=True, timeout=5)
    for _ in range(100):
        if output.exists():
            break
        time.sleep(0.01)
    assert output.read_text() == "--app=http://127.0.0.1:8766/"


@pytest.mark.parametrize("target", ["gufomon", "gufomon-tui"])
def test_named_gufo_entries_are_independent(checkout, tmp_path, monkeypatch, target):
    """Each host label has its own command, title, repair and removal."""
    monkeypatch.setattr(sys, "platform", "linux")
    assert run(monkeypatch, "add", target) == 0
    for name, address in (("zen", "192.168.1.3:8080"), ("atlas", "192.168.1.4:8080")):
        assert run(monkeypatch, "add", target, "--hostname", name, "--host", address) == 0
        assert run(monkeypatch, "status", target, "--hostname", name) == 0
    menu, data = launcher._locations()
    zen = launcher._paths(target, menu, data, hostname="zen")[0]
    atlas = launcher._paths(target, menu, data, hostname="atlas")[0]
    original = launcher._paths(target, menu, data)[0]
    assert f"Name={launcher.TARGETS[target]} (zen)" in zen.read_text()
    assert '"192.168.1.3:8080"' in zen.read_text()
    assert '"192.168.1.4:8080"' in atlas.read_text()
    assert run(monkeypatch, "add", target, "--hostname", "zen") == 0
    assert '"192.168.1.3:8080"' in zen.read_text()
    assert run(monkeypatch, "remove", target, "--hostname", "zen") == 0
    assert not zen.exists()
    assert atlas.is_file() and original.is_file()
    assert run(monkeypatch, "remove", target) == 0
    assert atlas.is_file()


def test_named_launcher_rejects_unsafe_or_ambiguous_labels(checkout, tmp_path, monkeypatch):
    """Labels cannot escape managed paths or target unrelated launcher types."""
    monkeypatch.setattr(sys, "platform", "linux")
    for name in ("../outside", "a/b", "", "bad\nname", "x" * 64):
        with pytest.raises(SystemExit):
            run(monkeypatch, "add", "gufomon", "--hostname", name)
    with pytest.raises(SystemExit):
        run(monkeypatch, "remove", "olmon", "--hostname", "zen")
    assert not list(tmp_path.rglob("*.desktop"))


def test_named_mac_launcher_uses_named_bundle(checkout, tmp_path, monkeypatch):
    """Named macOS bundles keep their own title, icon and command."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert run(monkeypatch, "add", "gufomon-tui", "--hostname", "zen",
               "--host", "zen:8080") == 0
    menu, data = launcher._locations()
    paths = launcher._paths("gufomon-tui", menu, data, hostname="zen")
    assert plistlib.loads(paths[3].read_bytes())["CFBundleName"] == "GufoMon (TUI) (zen)"
    assert paths[1].is_file()
    assert "zen:8080" in paths[2].read_text()
    assert run(monkeypatch, "remove", "gufomon-tui", "--hostname", "zen") == 0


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
