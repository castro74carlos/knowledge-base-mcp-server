"""Regression tests for the README's runnable update commands."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(("pull_status", "install_status"), [(0, 0), (1, 0), (0, 1)])
def test_update_installs_dependencies_only_after_successful_pull(pull_status, install_status):
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("The documented macOS/Linux update commands require Bash")

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    update_section = readme.split("### Update an existing installation", 1)[1]
    commands = update_section.split("```bash\n", 1)[1].split("```", 1)[0]
    stubs = """
pull_status=$1
install_status=$2
git() {
    printf 'git %s\n' "$*"
    return "$pull_status"
}
uv() {
    printf 'uv %s\n' "$*"
    return "$install_status"
}
"""

    result = subprocess.run(
        [
            bash, "--noprofile", "--norc", "-c", stubs + commands,
            "update", str(pull_status), str(install_status),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )

    expected = ["git pull --ff-only"]
    if pull_status == 0:
        expected.append("uv pip install --python .venv/bin/python -r requirements.txt")
    assert result.stdout.splitlines() == expected
    assert result.returncode == (pull_status or install_status)
