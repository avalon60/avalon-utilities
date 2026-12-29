"""Test release safety and explicit cross-platform URL launcher output."""
# Author: Clive Bostock
# Date: 22-Dec-2026
# Description: Verify local release helpers without uploads or user installation.
# Purpose: Protect version, release integrity and launcher boundaries.
# Usage: python -m pytest tests/test_release_tools.py
# Codex-assisted generated/modified.
# Codex SDK reviewability guardrails followed.

import importlib.util
from pathlib import Path
import plistlib
import shutil

import pytest

SPEC = importlib.util.spec_from_file_location(
    "release_tools", Path(__file__).parents[1] / "utils/release_tools.py")
tools = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tools)


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Provide a scratch release project with a fixed starting version."""
    files = {
        "pyproject.toml": '[project]\nname = "infer-insights"\nversion = "0.2.0"\n',
        "README.md": "# OLMON fixture\n",
        "src/olmon/__init__.py": '__version__ = "0.2.0"\n',
    }
    for relative, content in files.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    monkeypatch.setattr(tools, "ROOT", tmp_path)
    return tmp_path


@pytest.mark.parametrize("part, expected", [
    ("major", "1.0.0"), ("minor", "0.3.0"), ("patch", "0.2.1")])
def test_bumps_synchronise_both_versions_without_git(project, part, expected):
    """Semantic bumps reset lower components and update both declarations."""
    assert tools.bump_version(part, True) == expected
    assert tools.current_version() == "0.2.0"
    assert tools.bump_version(part) == expected
    assert tools.current_version() == expected


def test_mismatched_versions_fail_without_editing(project):
    """Release helpers refuse inconsistent metadata before mutation."""
    file = project / "src/olmon/__init__.py"
    file.write_text('__version__ = "9.0.0"\n', encoding="utf-8")
    original = (project / "pyproject.toml").read_bytes()
    with pytest.raises(ValueError):
        tools.bump_version("patch")
    assert (project / "pyproject.toml").read_bytes() == original


def test_build_and_publish_only_current_integrity_checked_pair(project, monkeypatch):
    """Stale sources, tampering and arbitrary repository names block upload."""
    calls = []

    def run(arguments, cwd=None, env=None):
        calls.append(arguments)
        if "build" in arguments:
            output = Path(arguments[-1])
            output.mkdir()
            for name in ("infer_insights-0.2.0.tar.gz", "infer_insights-0.2.0-py3-none-any.whl"):
                (output / name).write_bytes(b"fixture")

    monkeypatch.setattr(tools, "_run", run)
    with pytest.raises(ValueError):
        tools.build_release("9.0.0")
    directory = tools.build_release("0.2.0")
    assert len(tools.release_files("0.2.0")) == 2
    tools.publish_release("0.2.0", "testpypi", True)
    assert not any("upload" in call for call in calls)
    tools.publish_release("0.2.0", "testpypi", False)
    assert "https://test.pypi.org/legacy/" in calls[-1]
    with pytest.raises(ValueError):
        tools.publish_release("0.2.0", "custom", False)
    with pytest.raises(ValueError):
        tools.build_release("0.2.0")
    (directory / "infer_insights-0.2.0.tar.gz").write_bytes(b"tampered")
    with pytest.raises(ValueError):
        tools.release_files("0.2.0")


def test_pypi_readme_rewrite_only_touches_relative_image_links():
    """Image links become absolute PyPI URLs; documentation links stay relative."""
    text = ("![Terminal](docs/images/olmon-tui-expanded.png)\n"
            "![Web](docs/images/GufoMon-web1.png)\n"
            "[Guide](docs/web-dashboard.md) and [utils](utils/README.md)\n")
    rewritten = tools._pypi_readme_text(text)
    assert ("https://raw.githubusercontent.com/avalon60/avalon-utilities/main/"
            "infer-insights/docs/images/olmon-tui-expanded.png)" in rewritten)
    assert ("https://raw.githubusercontent.com/avalon60/avalon-utilities/main/"
            "infer-insights/docs/images/GufoMon-web1.png)" in rewritten)
    assert "](docs/images/" not in rewritten
    assert "[Guide](docs/web-dashboard.md)" in rewritten
    assert "[utils](utils/README.md)" in rewritten


def test_build_stages_absolute_image_urls_without_changing_repository_readme(project, monkeypatch):
    """The release build renders PyPI-safe README links; sources keep relative ones."""
    readme = "# OLMON fixture\n![Terminal](docs/images/olmon-tui-expanded.png)\n"
    (project / "README.md").write_text(readme, encoding="utf-8")
    staged_readme = {}

    def run(arguments, cwd=None, env=None):
        # The staged copy lives in a temporary directory removed on return.
        staged_readme["text"] = (cwd / "README.md").read_text(encoding="utf-8")
        output = Path(arguments[-1])
        output.mkdir()
        for name in ("infer_insights-0.2.0.tar.gz", "infer_insights-0.2.0-py3-none-any.whl"):
            (output / name).write_bytes(b"fixture")

    monkeypatch.setattr(tools, "_run", run)
    tools.build_release("0.2.0")
    assert ("https://raw.githubusercontent.com/avalon60/avalon-utilities/main/"
            "infer-insights/docs/images/olmon-tui-expanded.png)" in staged_readme["text"])
    assert (project / "README.md").read_text(encoding="utf-8") == readme


def test_publish_credentials_follow_repository_and_environment(tmp_path, monkeypatch):
    """Named credentials are used without changing the upload endpoint."""
    config = tmp_path / "pypirc"
    config.write_text("[pypi]\nusername = user-one\npassword = token-one\n"
                      "[testpypi]\nusername = user-two\npassword = token-two\n")
    monkeypatch.setenv("TWINE_CONFIG_FILE", str(config))
    monkeypatch.delenv("TWINE_USERNAME", raising=False)
    monkeypatch.delenv("TWINE_PASSWORD", raising=False)
    assert tools._twine_environment("pypi")["TWINE_PASSWORD"] == "token-one"
    assert tools._twine_environment("testpypi")["TWINE_PASSWORD"] == "token-two"
    monkeypatch.setenv("TWINE_PASSWORD", "environment-token")
    assert tools._twine_environment("pypi")["TWINE_PASSWORD"] == "environment-token"


def test_invalid_twine_configuration_does_not_reveal_contents(tmp_path, monkeypatch):
    """Malformed credentials configuration fails without exposing its contents."""
    config = tmp_path / "pypirc"
    config.write_text("not-a-section = sensitive-fixture\n")
    monkeypatch.setenv("TWINE_CONFIG_FILE", str(config))
    with pytest.raises(ValueError, match="Could not read Twine configuration") as exc:
        tools._twine_environment("pypi")
    assert "sensitive-fixture" not in str(exc.value)


def test_source_change_blocks_existing_release(project, monkeypatch):
    """A source edit invalidates a previously built release manifest."""
    def build(arguments, cwd=None):
        output = Path(arguments[-1])
        output.mkdir()
        for name in ("infer_insights-0.2.0.tar.gz", "infer_insights-0.2.0-py3-none-any.whl"):
            (output / name).write_bytes(b"fixture")
    monkeypatch.setattr(tools, "_run", build)
    tools.build_release("0.2.0")
    (project / "README.md").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError):
        tools.release_files("0.2.0")


@pytest.mark.parametrize("platform, extension", [
    ("linux", ".desktop"), ("windows", ".url"), ("macos", ".webloc")])
def test_launcher_exact_url_and_no_overwrite(tmp_path, platform, extension):
    """All platform shortcuts open the configured URL without server startup."""
    url = "https://monitor.example:8765/dashboard?a=1&b=two%20words"
    file = tools.create_launcher(platform, url, tmp_path)
    assert file.suffix == extension
    if platform == "macos":
        assert plistlib.loads(file.read_bytes())["URL"] == url
    else:
        assert "URL=" + url in file.read_text(encoding="utf-8")
    before = file.read_bytes()
    with pytest.raises(FileExistsError):
        tools.create_launcher(platform, "https://other.example", tmp_path)
    assert file.read_bytes() == before


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "javascript:alert(1)", "https://user:pass@example.com",
    "https://example.com\nExec=bad", "https://example.com:invalid", "http://",
    "https://example.com\\bad"])
def test_launcher_rejects_unsafe_urls_before_writing(tmp_path, url):
    """URL shortcuts reject credentials, arbitrary schemes and line injection."""
    with pytest.raises(ValueError):
        tools.create_launcher("linux", url, tmp_path)
    assert not list(tmp_path.iterdir())


def test_launcher_requires_existing_explicit_destination(tmp_path):
    """Installation never invents a user desktop directory."""
    with pytest.raises(ValueError):
        tools.create_launcher("linux", "http://localhost:8765", tmp_path / "missing")


def test_version_write_failure_restores_first_file(project, monkeypatch):
    """A failure on the second write restores the first version declaration."""
    replace = tools._replace_text
    calls = []

    def fail_second(file, text):
        calls.append(file)
        if len(calls) == 2:
            raise OSError("simulated write failure")
        replace(file, text)

    monkeypatch.setattr(tools, "_replace_text", fail_second)
    with pytest.raises(OSError):
        tools.bump_version("patch")
    assert tools.current_version() == "0.2.0"


def test_failed_build_never_creates_release(project, monkeypatch):
    """Build command failure cannot leave a publishable release directory."""
    import subprocess

    def fail(arguments, cwd=None):
        raise subprocess.CalledProcessError(1, arguments)

    monkeypatch.setattr(tools, "_run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        tools.build_release("0.2.0")
    assert not (project / "dist/releases/0.2.0").exists()


def test_generated_egg_info_does_not_invalidate_source_digest(project):
    """Setuptools build metadata cannot make every release appear stale."""
    before = tools._source_digest()
    generated = project / "src/infer_insights.egg-info"
    generated.mkdir()
    (generated / "PKG-INFO").write_text("generated metadata", encoding="utf-8")
    assert tools._source_digest() == before


@pytest.mark.parametrize("platform", ["linux", "windows", "macos"])
def test_launcher_update_and_delete_owned_files_only(tmp_path, platform):
    """Dedicated operations modify one exact generated shortcut only."""
    path = tools.manage_launcher("create", platform, tmp_path, "https://old.example")
    tools.manage_launcher("update", platform, tmp_path, "https://new.example")
    assert path.read_bytes() == tools._launcher_bytes(platform, "https://new.example")[1]
    path.write_bytes(b"foreign file")
    with pytest.raises(ValueError):
        tools.manage_launcher("update", platform, tmp_path, "https://other.example")
    with pytest.raises(ValueError):
        tools.manage_launcher("delete", platform, tmp_path)
    assert path.read_bytes() == b"foreign file"
    path.unlink()
    tools.manage_launcher("create", platform, tmp_path, "https://owned.example")
    tools.manage_launcher("delete", platform, tmp_path)
    assert not path.exists()
    assert tmp_path.is_dir()


def test_launcher_management_refuses_symlink(tmp_path):
    """Update/delete cannot operate on a symlink to another file."""
    original = tmp_path / "original"
    original.write_text("foreign", encoding="utf-8")
    shortcut = tmp_path / "olmon.desktop"
    shortcut.symlink_to(original)
    for action in ("update", "delete"):
        with pytest.raises(ValueError):
            tools.manage_launcher(action, "linux", tmp_path, "http://localhost")
    assert shortcut.is_symlink()
    assert original.read_text(encoding="utf-8") == "foreign"


def test_linux_apps_entry_quotes_url_without_a_shell(tmp_path):
    """Linux Apps launchers preserve percent and reserved characters in Exec."""
    url = 'https://monitor.example/path%20value?q="$HOME;&other=`id`'
    path = tools.create_launcher("linux", url, tmp_path)
    text = path.read_text(encoding="utf-8")
    assert "Type=Application\n" in text
    command = next(line[5:] for line in text.splitlines() if line.startswith("Exec="))
    assert command.startswith('xdg-open "') and command.endswith('"')
    assert "%20" not in command.replace("%%20", "")
    # Decode desktop-entry general escapes, then Exec quoting and field codes.
    argument = command[len('xdg-open "'):-1].replace("\\\\", "\\")
    argument = argument.replace('\\"', '"').replace("\\$", "$").replace("\\`", "`")
    assert argument.replace("%%", "%") == url
    validator = shutil.which("desktop-file-validate")
    if validator:
        import subprocess
        subprocess.run([validator, str(path)], check=True, capture_output=True)
