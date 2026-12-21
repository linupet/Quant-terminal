"""Fångar kodfiler som git ignorerar. De fungerar lokalt men saknas i commiten."""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(
    shutil.which("git") is None or not (REPO / ".git").exists(), reason="kräver git-repo"
)
def test_ingen_kod_eller_testdata_ignoreras_av_git() -> None:
    candidates = [
        str(p.relative_to(REPO))
        for folder in ("backend/src", "backend/tests", "config", "frontend/src", "docs")
        for p in (REPO / folder).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    ]
    result = subprocess.run(
        ["git", "check-ignore", "--no-index", "--stdin"],  # noqa: S607
        input="\n".join(candidates),
        capture_output=True,
        text=True,
        cwd=REPO,
        check=False,
    )
    ignored = result.stdout.split()
    assert ignored == [], f"git ignorerar filer som ska finnas i repot: {ignored}"
