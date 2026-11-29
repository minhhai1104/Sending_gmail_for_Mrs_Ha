"""Exercise release coverage enforcement and installation from a clean source tree."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import publish_release

ROOT = Path(__file__).resolve().parents[1]


def test_release_gate_rejects_passing_tests_with_insufficient_coverage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Removing coverage measurement must not turn a release gate green."""
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "app" / "sample.py").write_text(
        "def exercised():\n    return 1\n\ndef never_exercised():\n"
        + "".join(f"    value_{number} = {number}\n" for number in range(30))
        + "    return 0\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_sample.py").write_text(
        "from app.sample import exercised\n\ndef test_exercised():\n    assert exercised() == 1\n",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[tool.coverage.run]\nsource = ["app"]\nbranch = true\n', encoding="utf-8"
    )
    monkeypatch.setattr(publish_release, "ROOT", tmp_path)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    # An outer pytest-cov session must not measure the synthetic subprocess suite.
    for name in tuple(os.environ):
        if name.startswith("COV_CORE_") or name.startswith("COVERAGE_"):
            monkeypatch.delenv(name)
    pytest_output: list[str] = []

    def run_pytest_only(command: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
        if command[1:3] == ["-m", "pytest"]:
            result = subprocess.run(
                command, cwd=tmp_path, text=True, capture_output=True, check=False
            )
            pytest_output.append(result.stdout + result.stderr)
            if check:
                result.check_returncode()
            return result
        # Lint/type checks are unrelated to the coverage boundary under test.
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(publish_release, "_run", run_pytest_only)
    with pytest.raises(subprocess.CalledProcessError) as failure:
        publish_release._run_quality_gate()
    assert failure.value.returncode == 1
    assert "1 passed" in pytest_output[0]
    assert "not reached" in pytest_output[0]
    assert (tmp_path / ".coverage").is_file()


@pytest.fixture
def clean_source(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    source.mkdir()
    for name in ("pyproject.toml", "README.md", "main.py", "updater_runner.py"):
        shutil.copy2(ROOT / name, source / name)
    for name in ("app", "assets", "vendor", "installer"):
        shutil.copytree(
            ROOT / name,
            source / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return source


def _pip(*arguments: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [sys.executable, "-m", "pip", "--disable-pip-version-check", *arguments],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


@pytest.mark.parametrize("editable", [False, True], ids=["wheel", "editable"])
def test_clean_install_resolves_web_ui_and_icons_outside_repository(
    clean_source: Path, tmp_path: Path, editable: bool
) -> None:
    """Catch both ambiguous discovery and resources missing from an installed app."""
    installed = tmp_path / "installed"
    if editable:
        install_arguments = ["--editable", str(clean_source)]
    else:
        wheels = tmp_path / "wheels"
        _pip(
            "wheel", "--no-deps", "--no-build-isolation", "--wheel-dir", str(wheels),
            str(clean_source), cwd=tmp_path,
        )
        wheel = next(wheels.glob("gmail_auto_mailer-*.whl"))
        install_arguments = [str(wheel)]
    _pip(
        "install", "--no-deps", "--no-build-isolation", "--target", str(installed),
        *install_arguments, cwd=tmp_path,
    )
    probe = subprocess.run(
        [
            sys.executable, "-I", "-c",
            "import json, pathlib, site, sys; site.addsitedir(sys.argv[1]); "
            "import app, main, updater_runner; "
            "from app.adapters.paths import get_icon_path, get_web_ui_dir; "
            "web = get_web_ui_dir(); icon = get_icon_path(); "
            "print(json.dumps({'origin': str(pathlib.Path(app.__file__).resolve()), "
            "'web': {name: (web / name).stat().st_size "
            "for name in ['index.html', 'styles.css', 'app.js']}, "
            "'icon_bytes': icon.read_bytes()[:4].hex(), "
            "'png_bytes': icon.with_suffix('.png').read_bytes()[:8].hex()}))",
            str(installed),
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
    resources = json.loads(probe.stdout)
    expected_root = clean_source if editable else installed
    assert Path(resources["origin"]).is_relative_to(expected_root)
    assert all(size > 0 for size in resources["web"].values())
    assert resources["icon_bytes"] == "00000100"
    assert resources["png_bytes"] == "89504e470d0a1a0a"
    assert not (installed / "vendor").exists()
    assert not (installed / "installer").exists()
