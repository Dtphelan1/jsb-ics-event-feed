"""The command line: where it reads and writes, and when it refuses to run."""
import pytest

from jsb_feed import __main__ as cli


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "run", lambda root, now, dry_run: seen.append((root, dry_run)) or 0)
    return seen


def test_uses_current_folder_or_root(calls, monkeypatch, tmp_path):
    here, other = tmp_path / "here", tmp_path / "other"
    (here / "state").mkdir(parents=True); (other / "state").mkdir(parents=True)
    monkeypatch.chdir(here)
    monkeypatch.setattr("sys.argv", ["jsb-feed"])
    assert cli.main() == 0
    monkeypatch.setattr("sys.argv", ["jsb-feed", "--root", str(other)])
    assert cli.main() == 0
    assert calls == [(here, False), (other, False)]


def test_refuses_a_folder_without_state(calls, monkeypatch, tmp_path):
    monkeypatch.setattr("sys.argv", ["jsb-feed", "--root", str(tmp_path)])
    assert cli.main() == 1 and calls == []      # 1 tells the workflow nothing was written
    monkeypatch.setattr("sys.argv", ["jsb-feed", "--root", str(tmp_path), "--dry-run"])
    assert cli.main() == 0 and calls == [(tmp_path, True)]
