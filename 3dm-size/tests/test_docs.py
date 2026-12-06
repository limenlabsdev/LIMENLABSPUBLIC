"""The README shows real output; keep it real."""
import re
from pathlib import Path

from size3dm.cli import main

ROOT = Path(__file__).resolve().parent.parent


def test_readme_example_is_current_output(capsys, monkeypatch):
    monkeypatch.chdir(ROOT)
    assert main(["tests/data/mixed_v80.3dm", "--top", "3"]) == 0
    real = capsys.readouterr().out
    readme = (ROOT / "README.md").read_text()
    blocks = re.findall(r"```text\n(.*?)```", readme, re.S)
    assert real in blocks


def test_docs_name_the_limits():
    readme = (ROOT / "README.md").read_text()
    for phrase in ("No file written by Rhino itself has been tested", "Linux only", "not why",
                   "does not check the CRC"):
        assert phrase in readme


def test_version_is_consistent():
    import size3dm
    assert f'version = "{size3dm.__version__}"' in (ROOT / "pyproject.toml").read_text()
