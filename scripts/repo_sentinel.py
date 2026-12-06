"""refuse to let the test suite leave a commit behind in the checkout under test.

THE INCIDENT, AND WHY THIS GUARD IGNORES THE MECHANISM. Running the full suite twice produced a
`base` commit on the current branch that deleted every tracked file. It was invisible to
`git status` (the working tree was untouched) and only `git log` / `git diff` revealed it; both
times it was undone with `git reset --soft`. The *mechanism* was never pinned: the GIT_DIR-export
theory that the earlier fixture guards were built around was measured false on git 2.50.1 (see
`close_gate_lib.clean_env` — git does not export GIT_DIR to hooks, and nothing here exports it).
So the cause is recorded as unknown.

A guard that depends on knowing the cause cannot protect against an unknown one. This one depends
only on the OBSERVABLE SIGNATURE: the checkout's HEAD must not move while the suite runs. Every
fixture commits into its own throwaway `tmp_path` repo, so the real checkout's HEAD moving is
never legitimate — whatever produced the move, it is the incident. Two layers, defence-in-depth:

  1. `strip_git_env` — remove every GIT_* variable from the process environment before collection,
     so no inherited redirect can point git at the wrong repository. Cheap, standing, and labelled
     as insurance against an unidentified vector rather than a fix for a measured one.
  2. the HEAD sentinel — snapshot HEAD before collection, assert it is unchanged at session finish
     (always) and after each test (only when PLC_SENTINEL_PINPOINT is set, to name the culprit on a
     re-run without paying a `git rev-parse` per test on every normal run).

Wired by `scripts/conftest.py`; the pytest hooks are defined here and imported into the conftest
namespace so pytest discovers them. The library functions take an explicit repo so they can be
unit-tested against throwaway fixtures (see test_repo_sentinel.py).
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

GIT_ENV_PREFIX = "GIT_"


def _clean_env() -> dict:
    """os.environ with every GIT_* key removed — so a git command we run to INSPECT a repo is
    itself immune to a redirect we are trying to detect."""
    return {k: v for k, v in os.environ.items() if not k.startswith(GIT_ENV_PREFIX)}


def strip_git_env(environ: dict | None = None) -> list[str]:
    """Delete every GIT_*-prefixed variable from `environ` (default: the live process environment)
    in place, and return the keys removed. Prefix match, not an enumerated list, so a redirecting
    variable git adds in the future is covered without a code change."""
    env = os.environ if environ is None else environ
    removed = [k for k in list(env) if k.startswith(GIT_ENV_PREFIX)]
    for k in removed:
        del env[k]
    return removed


def head_sha(repo: Path) -> str | None:
    """HEAD commit sha of `repo`, read with a GIT_*-free environment. Returns None when `repo` is
    not a git checkout or has no commit yet (an unborn branch)."""
    r = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, env=_clean_env(),
    )
    return r.stdout.strip() if r.returncode == 0 else None


def assert_head_unmoved(repo: Path, before: str | None, context: str) -> None:
    """Raise AssertionError if `repo`'s HEAD differs from `before`.

    `before=None` means the repo had no commit (or was not a checkout) at snapshot time; a sha
    appearing there is still a violation — a commit materialised where there was none. The message
    names the move, shows the offending commit, and hands back the exact `reset --soft` to undo it,
    because the incident is invisible to `git status` and a reader needs to be told where to look.
    """
    after = head_sha(repo)
    if after == before:
        return
    offending = ""
    if after is not None:
        show = subprocess.run(
            ["git", "-C", str(repo), "show", "--stat", "-s", "--format=%an <%ae>%n%s", after],
            capture_output=True, text=True, env=_clean_env(),
        )
        offending = show.stdout.strip()
    undo = f"git -C {repo} reset --soft {before}" if before else f"git -C {repo} update-ref -d HEAD"
    raise AssertionError(
        f"HEAD-MOVED: checkout {repo} HEAD moved during {context}: {before} -> {after}. "
        f"A test committed into the repository under test (invisible to `git status`). "
        f"Offending commit:\n{offending}\nUndo with: {undo}"
    )


# ---------------------------------------------------------------- pytest wiring ----

_SENTINEL: dict = {"root": None, "before": None, "armed": False}


def install_checkout_sentinel(checkout_root: Path) -> None:
    """Called once at conftest import (collection start). Strips GIT_* from the environment and
    snapshots the checkout's HEAD so the hooks below can compare against it."""
    strip_git_env()
    root = Path(checkout_root)
    _SENTINEL.update(root=root, before=head_sha(root), armed=True)


def check_checkout_sentinel(context: str) -> None:
    if _SENTINEL["armed"]:
        assert_head_unmoved(_SENTINEL["root"], _SENTINEL["before"], context)


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001 — pytest hook signature
    check_checkout_sentinel("the test session")


def pytest_runtest_teardown(item, nextitem):  # noqa: ARG001 — pytest hook signature
    # Per-test checking names the culprit test, but a `git rev-parse` per test is wasted work on
    # every normal run. Off by default; set PLC_SENTINEL_PINPOINT=1 to bisect to the offending test.
    if os.environ.get("PLC_SENTINEL_PINPOINT"):
        check_checkout_sentinel(f"test {item.nodeid}")
