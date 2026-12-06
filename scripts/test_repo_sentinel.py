"""the checkout-under-test must never gain a commit while the suite runs.

The incident is a `base` commit that deletes every tracked file, visible only via `git log`
(the working tree is untouched, so `git status` looks clean). It reproduced twice; its MECHANISM
is unknown — the GIT_DIR-export theory was measured false (see close_gate_lib.clean_env). These
tests exercise a mechanism-agnostic guard: it records HEAD before the suite and refuses to let the
suite finish if HEAD moved, whatever produced the move.

This file tests the library (repo_sentinel) against throwaway fixture repos, plus one end-to-end
test that drives pytest itself against a rogue test to prove the conftest wiring fires.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import repo_sentinel


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    )


def _make_repo(root: Path) -> str:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@t.t")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "init")
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    ).stdout.strip()


# ---------------------------------------------------------------- strip_git_env ----

def test_strip_git_env_removes_every_git_prefixed_var() -> None:
    env = {"GIT_DIR": "/x", "GIT_WORK_TREE": "/y", "GIT_SOMETHING_NEW": "z", "PATH": "/usr/bin"}
    removed = repo_sentinel.strip_git_env(env)
    assert set(removed) == {"GIT_DIR", "GIT_WORK_TREE", "GIT_SOMETHING_NEW"}
    assert env == {"PATH": "/usr/bin"}


def test_strip_git_env_is_a_noop_when_no_git_vars() -> None:
    env = {"PATH": "/usr/bin", "HOME": "/nonexistent-home"}
    assert repo_sentinel.strip_git_env(env) == []
    assert env == {"PATH": "/usr/bin", "HOME": "/nonexistent-home"}


# ---------------------------------------------------------------- head_sha ----

def test_head_sha_reads_a_fixture_repo(tmp_path: Path) -> None:
    sha = _make_repo(tmp_path / "r")
    assert repo_sentinel.head_sha(tmp_path / "r") == sha


def test_head_sha_is_none_for_a_non_repo(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    assert repo_sentinel.head_sha(tmp_path / "plain") is None


# ---------------------------------------------------------------- assert_head_unmoved ----

def test_assert_head_unmoved_passes_when_head_is_unchanged(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    sha = _make_repo(repo)
    repo_sentinel.assert_head_unmoved(repo, sha, "a quiet test")  # must not raise


def test_assert_head_unmoved_raises_when_a_commit_appeared(tmp_path: Path) -> None:
    """The signature: HEAD moved during the session. The guard must catch it regardless of
    how the commit got there, name the move, and hand back a reset command."""
    repo = tmp_path / "r"
    before = _make_repo(repo)
    (repo / "b.txt").write_text("two\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")  # the rogue commit
    after = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    ).stdout.strip()

    with pytest.raises(AssertionError) as exc:
        repo_sentinel.assert_head_unmoved(repo, before, "the rogue test")
    msg = str(exc.value)
    assert "HEAD-MOVED" in msg
    assert before in msg and after in msg
    assert f"reset --soft {before}" in msg


def test_assert_head_unmoved_raises_when_a_repo_appeared_where_there_was_none(tmp_path: Path) -> None:
    """before=None means 'was not a checkout'. A commit appearing there is still a violation."""
    repo = tmp_path / "r"
    (repo).mkdir()
    assert repo_sentinel.head_sha(repo) is None
    _make_repo(repo)
    with pytest.raises(AssertionError) as exc:
        repo_sentinel.assert_head_unmoved(repo, None, "the rogue test")
    assert "HEAD-MOVED" in str(exc.value)


# ---------------------------------------------------------------- end-to-end conftest wiring ----

def test_conftest_sentinel_catches_a_rogue_test_end_to_end(tmp_path: Path) -> None:
    """Drive a real pytest run whose checkout gains a commit mid-suite, and prove the conftest
    wiring (not just the library) fails the run and names the HEAD move. This is the 'decoy HEAD must never
    move' done-criterion, exercised through the actual pytest hooks."""
    proj = tmp_path / "proj"
    scripts_dir = proj / "scripts"
    scripts_dir.mkdir(parents=True)

    # The real repo_sentinel module, copied in so the temp project imports the same code.
    src = Path(repo_sentinel.__file__).read_text(encoding="utf-8")
    (scripts_dir / "repo_sentinel.py").write_text(src, encoding="utf-8")

    # A minimal conftest that wires the sentinel exactly as the real one does.
    (scripts_dir / "conftest.py").write_text(textwrap.dedent("""
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from repo_sentinel import (  # noqa: F401 — hooks must land in the conftest namespace
            install_checkout_sentinel,
            pytest_sessionfinish,
            pytest_runtest_teardown,
        )
        install_checkout_sentinel(Path(__file__).resolve().parents[1])
    """), encoding="utf-8")

    # A rogue test that commits into the checkout root (the HEAD-move behaviour, simulated directly).
    (scripts_dir / "test_rogue.py").write_text(textwrap.dedent("""
        import subprocess
        from pathlib import Path
        ROOT = Path(__file__).resolve().parents[1]
        def _g(*a):
            subprocess.run(["git", "-C", str(ROOT), *a], check=True, capture_output=True)
        def test_rogue_commits_into_the_checkout():
            (ROOT / "sneaky.txt").write_text("x\\n")
            _g("add", "-A")
            _g("commit", "-qm", "base")
            assert True  # the test itself "passes"; the sentinel must fail the session
    """), encoding="utf-8")

    before = _make_repo(proj)

    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", str(scripts_dir / "test_rogue.py"), "-q", "-p", "no:cacheprovider"],
        cwd=proj, capture_output=True, text=True, env=env,
    )
    combined = run.stdout + run.stderr
    assert run.returncode != 0, f"sentinel did not fail the session:\n{combined}"
    assert "HEAD-MOVED" in combined, combined
    # and it must point at the actual move
    assert before in combined, combined
