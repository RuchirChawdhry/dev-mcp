import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


# Guard ruff precommit fixes and blocks against regressions.
@pytest.mark.skipif(
    not shutil.which("git") or not shutil.which("uv"), reason="Git or uv unavailable"
)
def test_ruff_precommit_fixes_and_blocks(tmp_path):
    # Keep git behavior consistent across callers.
    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init")
    shutil.copyfile(ROOT / ".pre-commit-config.yaml", tmp_path / ".pre-commit-config.yaml")
    # Use the actual project environment while running the real hook on temporary files.
    env = dict(os.environ, UV_PROJECT=str(ROOT), UV_NO_SYNC="1")
    env["PRE_COMMIT_HOME"] = str(tmp_path / ".hook-cache")

    # Keep hook behavior consistent across callers.
    def hook():
        return subprocess.run(
            [sys.executable, "-m", "pre_commit", "run", "ruff-fix", "--files", "sample.py"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    sample = tmp_path / "sample.py"
    sample.write_text("import os\nprint('hello')\n", encoding="utf-8")
    git("add", "sample.py", ".pre-commit-config.yaml")
    fixed = hook()
    assert fixed.returncode == 1, fixed.stdout + fixed.stderr
    assert "import os" not in sample.read_text(encoding="utf-8")
    git("add", "sample.py")
    clean = hook()
    assert clean.returncode == 0, clean.stdout + clean.stderr
    sample.write_text("print(undefined_name)\n", encoding="utf-8")
    git("add", "sample.py")
    failed = hook()
    assert failed.returncode == 1
    assert "F821" in failed.stdout + failed.stderr
