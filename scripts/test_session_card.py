from __future__ import annotations
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import session_card as sc  # noqa: E402


def test_pr_of_trailing_and_inline():
    assert sc.pr_of("docs: auto-maintain ritual (#605)") == 605
    assert sc.pr_of("fix #601 mid-sentence") == 601
    assert sc.pr_of("chore: no-pr-here") is None


def test_is_code_merge():
    assert sc.is_code_merge(["docs/STATUS.md", "RESUME.md"]) is False
    assert sc.is_code_merge(["src/resume/facts.ts"]) is True
    assert sc.is_code_merge(["docs/x.md", "package.json"]) is True
    assert sc.is_code_merge([".githooks/pre-commit"]) is True
    assert sc.is_code_merge(["docs/archive/src/old.md"]) is False
    assert sc.is_code_merge(["scripts/x.sh"]) is True


def test_find_merge_sha():
    log = "abc1234 fix: lockednext (#607)\ndef5678 feat: card (#606)"
    assert sc.find_merge_sha(log, 606) == "def5678"
    assert sc.find_merge_sha(log, 999) is None


def _m(pr: int) -> dict:
    return {"pr": pr, "subject": f"x (#{pr})"}


# --- SAVE-STATE ------------------------------------------------------------------
#
# The five tests that used to sit here pinned `classify_save_state(noted_max_pr, merges, is_code)`
# -- a PR-number counter compared against the last 8 subjects of `git log origin/main`. The redesign
# retired that as a staleness authority, so those tests are gone rather than adapted: they
# described the behaviour, not a contract worth keeping. What they got wrong: a RESUME with no `#N` at all
# returned `unknown`, and `commands/catchup.md` rendered that as "no checkpoint yet - clean start"
# over a correct, current handoff.
import handoff_reconcile as hr  # noqa: E402


def _rec(**kw):
    """A Reconciliation with the fields these tests care about and nothing else."""
    rows = kw.pop("rows", [])
    return hr.Reconciliation(rows=rows, **kw)


def test_classify_no_handoff_is_its_own_tier_and_is_the_only_clean_start():
    s = sc.classify_save_state(has_handoff=False, anchor=None, rec=None, files=None)
    assert s["tier"] == "no-handoff"
    assert s["unverified"] == []
    assert s["exit_code"] == 0


def test_classify_unverified_when_the_handoff_exists_but_carries_no_anchor():
    """AC4: this case used to share `unknown` with the one above."""
    s = sc.classify_save_state(has_handoff=True, anchor=None, rec=None, files=None)
    assert s["tier"] == "unverified"
    assert s["tier"] != "no-handoff", "the two situations have opposite truths"
    assert s["unverified"] and "snapshot" in s["unverified"][0]["cause"]
    assert s["exit_code"] == 4


def test_classify_fresh_when_the_upstream_has_not_moved():
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=0), files=None)
    assert s["tier"] == "fresh"


def test_classify_doc_behind_uses_the_cards_own_code_patterns():
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=3), files=["docs/a.md", "RESUME.md"])
    assert s["tier"] == "doc-behind"


def test_classify_code_behind_uses_the_cards_own_code_patterns():
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=3), files=["docs/a.md", "scripts/x.py"])
    assert s["tier"] == "code-behind"


def test_classify_unverified_when_the_code_question_could_not_be_answered():
    """`files=None` is "I could not look", and must not become the verdict "docs only"."""
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=3), files=None)
    assert s["tier"] == "unverified"


def _fake_run(mapping: dict):
    def run(args):
        key = " ".join(args)
        if key not in mapping:
            raise AssertionError(f"unexpected git {key}")
        return mapping[key]
    return run


def test_gather_git_facts():
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s":
            "docs: ritual (#605)\nperf: memoize (#601)\nchore: no-pr\n",
    })
    f = sc.gather_git_facts(run)
    assert f["branch"] == "main"
    assert f["clean"] is True
    assert f["merges"][0] == {"pr": 605, "subject": "docs: ritual (#605)"}
    assert f["merges"][2] == {"pr": None, "subject": "chore: no-pr"}


def test_gather_git_facts_dirty():
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "feat/x\n",
        "status --porcelain": " M scripts/a.py\n",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    assert sc.gather_git_facts(run)["clean"] is False


def test_resume_stacked_shape():
    md = (
        "# RESUME\n\n---\n\n"
        "## ⏳ CURRENT — 2026-07-17 — card work (#608 open)\n"
        "next: reconcile\n#607 merged, #608 open\n\n"
        "## ⏳ CURRENT — 2026-07-16 — older\n#602\n"
    )
    cp = sc.parse_newest_checkpoint(md)
    assert "2026-07-17" in cp["header"]
    assert cp["noted_max_pr"] == 608  # only the newest block scanned
    assert any("reconcile" in l for l in cp["lines"])


def test_resume_plc_single_state_shape():
    md = (
        "# RESUME — X1 invariants · DONE, awaiting merge\n\n"
        "**Branch:** hotfix/x1-cleanup → **PR #611**.\n\n"
        "## State: DONE, human merge pending\n3 commits, close-gate PASS.\n"
    )
    cp = sc.parse_newest_checkpoint(md)
    assert cp["noted_max_pr"] == 611
    assert "X1 invariants" in cp["header"]


def test_resume_absent():
    assert sc.parse_newest_checkpoint("") is None


def test_parse_status_wip_and_locked_next_filters_done_words():
    md = (
        "## 🎯 Now\n"
        "**Track (🔄 catchup card — feat/x)**: active work\n\n"
        "### Locked next\n"
        "1. **load test** — do it\n"
        "2. **retention drain SHIPPED** — already done\n"
        "3. **real installer** — pending\n"
        "## Next section\n"
    )
    s = sc.parse_status(md)
    assert s["wip"] == "🔄 catchup card — feat/x"
    assert s["locked_next"] == ["load test", "real installer"]  # SHIPPED filtered out


def test_parse_status_closed_track_is_not_wip():
    md = "## 🎯 Now\n**Track (old — CLOSED)**: done\n### Locked next\n## X\n"
    assert sc.parse_status(md)["wip"] == ""


def test_parse_status_empty_when_no_structure():
    s = sc.parse_status("# just a readme\nno ledger here\n")
    assert s == {"wip": "", "locked_next": []}


def test_parse_status_locked_next_survives_mid_body_divider():
    """Regression: a prior fix generalized the roadmap footer-bleed truncation
    into the shared _section() helper, which parse_status also uses. A
    STATUS.md's "### Locked next" body can contain a mid-content `---` divider
    (a plain visual separator, NOT a footer/EOF marker) with numbered items on
    BOTH sides of it. _section() must return the FULL body — truncating at the
    first `---` silently dropped every item after the divider."""
    md = (
        "## \U0001f3af Now\n"
        "**Track (\U0001f504 some track — feat/x)**: active work\n\n"
        "### Locked next\n"
        "1. **item one** — first\n"
        "2. **item two** — second\n\n"
        "---\n\n"
        "3. **item three** — third\n"
        "4. **item four** — fourth\n"
        "5. **item five** — fifth\n"
        "## Next section\n"
    )
    s = sc.parse_status(md)
    assert s["locked_next"] == [
        "item one", "item two", "item three", "item four", "item five",
    ]


def test_run_resume_locates_sibling_save_session(tmp_path):
    """_run_resume must locate save_session.py as session_card.py's SIBLING (not the
    caller's cwd), and pass cwd=root so save_session derives the right repo."""
    sibling = Path(sc.__file__).resolve().parent / "save_session.py"
    assert sibling.exists()  # save_session.py IS a real sibling in this repo
    result = sc._run_resume(tmp_path)
    assert "found" in result  # shells out for real; only assert the key exists


def test_read_digest_found(tmp_path):
    digest = tmp_path / "d.md"
    digest.write_text(
        "# Session: 2026-07-17\n**Project:** plc  **Branch:** main\n"
        "## Tasks\n- did A\n- did B\n## Files Modified\n- scripts/x.py\n"
        "## Tools Used\nRead, Edit, Bash\n## Stats\n- Total user messages: 4\n"
    )
    fake = lambda root: {"found": True, "path": str(digest), "project": "plc",
                         "stale": False, "stale_days": 0, "cross_project": False}
    d = sc.read_digest(tmp_path, runner=fake)
    assert d["tasks"] == ["did A", "did B"]
    assert d["files"] == ["scripts/x.py"]
    assert d["tools"] == "Read, Edit, Bash"
    assert d["stale"] is False


def test_read_digest_not_found():
    assert sc.read_digest(Path("/x"), runner=lambda root: {"found": False}) is None


def test_read_digest_cross_project_omitted():
    fake = lambda root: {"found": True, "path": "/x", "project": "other",
                         "cross_project": True, "stale": False, "stale_days": 0}
    assert sc.read_digest(Path("/x"), runner=fake) is None


def test_read_digest_stale_flag(tmp_path):
    digest = tmp_path / "d.md"
    digest.write_text("# Session\n## Tasks\n- x\n## Files Modified\n## Tools Used\n\n")
    fake = lambda root: {"found": True, "path": str(digest), "project": "plc",
                         "stale": True, "stale_days": 9, "cross_project": False}
    d = sc.read_digest(tmp_path, runner=fake)
    assert d["stale"] is True and d["stale_days"] == 9



# --- The returncode-aware runner the reconciliation needs --------------------------
SA = "a" * 40   # the anchor the handoff wrote
SB = "b" * 40   # origin/main
SH = "c" * 40   # the working tree's HEAD
MB = "d" * 40   # a merge base


def _fake_run_git(mapping: dict):
    def run_git(args, *, timeout=None):
        key = " ".join(args)
        if key not in mapping:
            raise AssertionError(f"unexpected git {key}")
        v = mapping[key]
        rc, out = v if isinstance(v, tuple) else (0, v)
        return hr.GitResult(rc, out, "")
    return run_git


def _in_git():
    return {"rev-parse --git-dir": (0, ".git")}


def test_gather_and_render_full(tmp_path, monkeypatch):
    (tmp_path / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-07-17 — card (#608 open)\n"
        "> snapshot: HEAD %s · feat/x · 2026-07-17T10:00:00Z\n"
        "next: reconcile\n#607 #608\n" % SA
    )
    (tmp_path / "STATUS.md").write_text(
        "## \U0001f3af Now\n**Track (\U0001f504 card — feat/x)**: go\n### Locked next\n1. **first** — x\n## z\n"
    )
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "feat/x\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: ritual (#609)\n",
    })
    run_git = _fake_run_git({
        **_in_git(),
        "rev-parse --verify --quiet %s^{commit}" % SA: (0, SA),
        "rev-parse --verify --quiet HEAD^{commit}": (0, SA),
        "rev-parse --verify --quiet origin/main^{commit}": (0, SB),
        "merge-base %s %s" % (SA, SB): (0, SA),
        "rev-list --count %s..%s" % (SA, SB): (0, "3"),
        "rev-list --count %s..%s" % (SA, SA): (0, "0"),
        "diff --name-only %s..%s" % (SA, SB): (0, "docs/a.md\nRESUME.md\n"),
    })
    fake_resume = lambda root: {"found": False}  # no digest in this repo
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=fake_resume, run_git=run_git)
    assert facts["status"]["wip"] == "\U0001f504 card — feat/x"
    # doc-behind now means: the UPSTREAM gained 3 commits since the fork point and none of them
    # match the card's code patterns. It is no longer derived from PR numbers at all.
    assert facts["save_state"]["tier"] == "doc-behind"
    blob = sc.render_facts_text(facts)
    assert "WIP: \U0001f504 card — feat/x" in blob
    assert "SAVE-STATE: doc-behind" in blob
    assert "ANCHOR: HEAD %s" % SA[:7] in blob
    assert "upstream" in blob and "ahead" in blob
    assert "remote" in blob and "not-attempted" in blob  # AC8: the offline limit is a ROW
    assert "SOURCES:" in blob  # sources_present map is printed


_CKPT = "## ⏳ CURRENT — 2026-07-17 — card (#608 open)\nnext: reconcile\n#607 #608\n"


def test_resume_under_docs_is_found(tmp_path):
    """A RESUME.md filed under docs/ used to be invisible here.

    The card then printed "no checkpoint yet — clean start", which is what a
    repo with no RESUME at all prints — so a misfiled file and a missing one
    were indistinguishable. STATUS and ROADMAP already had this rescue path.
    """
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "RESUME.md").write_text(_CKPT)
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False})
    assert facts["checkpoint"] is not None
    assert facts["sources_present"]["resume"] is True


def test_root_resume_outranks_a_docs_copy(tmp_path):
    """Root wins — the reverse of STATUS/ROADMAP, and that direction is load-bearing.

    context-floor.sh clears its block by reading `$CWD/RESUME.md` / `$TOP/RESUME.md`
    and never looks under docs/, and /handoff writes the root file. If docs/ won
    here, a stale copy there would outrank the file the rest of PLC maintains.
    """
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-01-01 — stale copy nobody updates\nnext: nothing\n#1\n"
    )
    (tmp_path / "RESUME.md").write_text(_CKPT)
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False})
    assert "card (#608 open)" in facts["checkpoint"]["header"]


def test_gather_bare_repo_degrades(tmp_path):
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False})
    assert facts["status"] == {"wip": "", "locked_next": []}
    assert facts["checkpoint"] is None
    assert facts["save_state"]["tier"] == "no-handoff"
    # The three CI keys are ADDITIVE. The pre-existing assertions above and
    # the five keys below stay byte-identical — this update is correct
    # rather than a regression, but only while the change
    # is an addition and not a rewrite.
    assert facts["sources_present"] == {
        "status": False, "resume": False, "digest": False, "roadmap": False,
        "roadmap_unparseable": False,
        "ci": False, "ci_unreadable": False, "ci_stale": False,
    }


def test_gather_bare_reads_roadmap_from_origin_main(tmp_path):
    # on-disk ROADMAP is the STALE debris; origin/main carries the current one.
    # A bare repo's on-disk docs are frozen; the card must read tracked docs from the ref.
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text(
        "**V** v\n**Now** STALE on-disk direction\n## \U0001f6e3 S\n")
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md":
            "**V** v\n**Now** CURRENT direction from origin/main\n## \U0001f6e3 S\n",
        "show origin/main:docs/STATUS.md": "",
        "show origin/main:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/main:docs/BACKLOG.md": "", "show origin/main:BACKLOG.md": "",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False}, bare=True)
    assert "CURRENT direction from origin/main" in facts["roadmap"]["current"]
    assert "STALE on-disk" not in facts["roadmap"]["current"]


def test_gather_bare_no_origin_degrades_not_crash(tmp_path):
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n", "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md": "", "show origin/main:ROADMAP.md": "",
        "show origin/main:docs/STATUS.md": "", "show origin/main:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/main:docs/BACKLOG.md": "", "show origin/main:BACKLOG.md": "",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False}, bare=True)
    assert facts["sources_present"]["roadmap"] is False  # degrades, no crash


def test_gather_bare_roadmap_root_fallback(tmp_path):
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n", "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md": "",   # not under docs/ on the ref
        "show origin/main:ROADMAP.md": "**V** v\n**Now** root copy\n## \U0001f6e3 S\n",
        "show origin/main:docs/STATUS.md": "", "show origin/main:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/main:docs/BACKLOG.md": "", "show origin/main:BACKLOG.md": "",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False}, bare=True)
    assert "root copy" in facts["roadmap"]["current"]


def test_station_facts_override_parses_active_from_ref_text(tmp_path):
    # bare mode: on-disk ROADMAP's active is readability-line; the ref text's is ci-line.
    # _station_facts must parse the ref text (via stdin), not the frozen on-disk file —
    # this is what makes the card's `doing` come from origin/main rather than the debris.
    rm = (
        "## \U0001f9ed plan\n<!-- plc-station-plan v1 -->\n"
        "### %s\n- binds-to: **X**\n- depends-on: none\n- steps:\n  - s1 a\n\n"
        "## \U0001f6a6 active\n<!-- plc-station-active v1 -->\n- %s\n"
    )
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text(rm % ("readability-line", "readability-line"))
    out = sc._station_facts(tmp_path, roadmap_text=rm % ("ci-line", "ci-line"))
    assert out["active"] == ["ci-line"]


def test_gather_bare_save_state_is_bare_not_code_behind(tmp_path):
    (tmp_path / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-11-19 — x\n"
        "> snapshot: HEAD %s · main · 2026-11-19T10:00:00Z\n#1\n" % SA)
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n", "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md": "", "show origin/main:ROADMAP.md": "",
        "show origin/main:docs/STATUS.md": "", "show origin/main:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/main:docs/BACKLOG.md": "", "show origin/main:BACKLOG.md": "",
    })
    # run_git mapping has NO reconcile keys on purpose: bare must short-circuit BEFORE reconcile.
    run_git = _fake_run_git({**_in_git()})
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False},
                                 run_git=run_git, bare=True)
    assert facts["save_state"]["tier"] == "bare"
    assert facts["save_state"]["exit_code"] == 0
    assert "SAVE-STATE: bare" in sc.render_facts_text(facts)


def test_gather_bare_gloss_names_resolved_default_branch(tmp_path):
    """On a bare master-named repo the bare gloss must name origin/master, not origin/main.

    POSITIVE CONTROL: the `from origin/main not in blob` assertion turns red if the gloss ever
    re-hardcodes the branch name in the rendered string.
    """
    (tmp_path / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-11-19 — x\n"
        "> snapshot: HEAD %s · master · 2026-11-19T10:00:00Z\n#1\n" % SA)
    run = _fake_run({
        "symbolic-ref --short refs/remotes/origin/HEAD": "origin/master\n",
        "rev-parse --abbrev-ref HEAD": "master\n", "status --porcelain": "",
        "log origin/master --oneline -8 --pretty=%s": "\n",
        "show origin/master:docs/ROADMAP.md": "", "show origin/master:ROADMAP.md": "",
        "show origin/master:docs/STATUS.md": "", "show origin/master:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/master:docs/BACKLOG.md": "", "show origin/master:BACKLOG.md": "",
    })
    run_git = _fake_run_git({**_in_git()})
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False},
                                 run_git=run_git, bare=True)
    assert facts["default_branch"] == "master"
    blob = sc.render_facts_text(facts)
    assert "from origin/master" in blob
    assert "from origin/main" not in blob


def test_gather_bare_without_handoff_stays_no_handoff(tmp_path):
    # the bare tier replaces only the upstream-comparison tiers; a real absence still wins.
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n", "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md": "", "show origin/main:ROADMAP.md": "",
        "show origin/main:docs/STATUS.md": "", "show origin/main:STATUS.md": "",
        # The card also reads BACKLOG.md from the ref; absent here.
        "show origin/main:docs/BACKLOG.md": "", "show origin/main:BACKLOG.md": "",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False}, bare=True)
    assert facts["save_state"]["tier"] == "no-handoff"


def test_gather_code_behind_via_the_upstream_range(tmp_path):
    """Exercises the real range lookup end to end, not a stubbed is_code predicate.

    Renamed from `..._via_files_of_pr`: the reconciliation asks `git diff --name-only <merge-base>..<origin/main>`
    once, instead of resolving each unrecorded PR to a merge sha and listing that commit's files.
    The per-PR path still exists for the card's "Recently shipped" row, which is a different
    consumer -- it is not dead code, and this test no longer covers it.
    """
    (tmp_path / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-07-17 — x (#608)\n"
        "> snapshot: HEAD %s · feat/x · 2026-07-17T10:00:00Z\n#608\n" % SA
    )
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "feat/x\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "feat: engine (#610)\n",
    })
    run_git = _fake_run_git({
        **_in_git(),
        "rev-parse --verify --quiet %s^{commit}" % SA: (0, SA),
        "rev-parse --verify --quiet HEAD^{commit}": (0, SA),
        "rev-parse --verify --quiet origin/main^{commit}": (0, SB),
        "merge-base %s %s" % (SA, SB): (0, MB),
        "rev-list --count %s..%s" % (MB, SB): (0, "2"),
        "rev-list --count %s..%s" % (MB, SA): (0, "1"),
        "diff --name-only %s..%s" % (MB, SB): (0, "docs/x.md\nsrc/engine.py\n"),
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False},
                                 run_git=run_git)
    assert facts["save_state"]["tier"] == "code-behind"
    assert facts["save_state"]["has_code"] is True
    # the anchor is on an unmerged branch, so the upstream row is DIVERGED -- the normal shape
    # in this repo, and the one the first draft of the design had no tier for
    up = [r for r in facts["save_state"]["rows"] if r.check == "upstream"][0]
    assert up.outcome == "diverged"
    assert (up.subject_advance, up.anchor_only) == (2, 1)


def test_the_observed_stale_checkout_case_names_the_checkout_comparison(tmp_path):
    """AC3, as an oracle over the exact shape that was observed.

    The handoff's anchor equalled `origin/main`; the working tree sat behind it; the
    card printed `SAVE-STATE: fresh` and said nothing at all about the checkout. `fresh` was
    correct by the old definition -- the comparison was ABSENT, not wrong -- which is why this
    test asserts the ROW, not the tier.
    """
    (tmp_path / "RESUME.md").write_text(
        "# RESUME\n> snapshot: HEAD %s · main · 2026-01-02T03:04:05Z\n" % SB
    )
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#32261)\n",
    })
    run_git = _fake_run_git({
        **_in_git(),
        "rev-parse --verify --quiet %s^{commit}" % SB: (0, SB),
        "rev-parse --verify --quiet HEAD^{commit}": (0, SH),
        "rev-parse --verify --quiet origin/main^{commit}": (0, SB),
        "merge-base %s %s" % (SB, SH): (0, SH),
        "rev-list --count %s..%s" % (SH, SH): (0, "0"),
        "rev-list --count %s..%s" % (SH, SB): (0, "4"),
        "diff --name-only %s..%s" % (SB, SB): (0, ""),
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False},
                                 run_git=run_git)
    assert facts["save_state"]["tier"] == "fresh", "the upstream really has not moved"
    blob = sc.render_facts_text(facts)
    checkout = [l for l in blob.split("\n") if l.strip().startswith("checkout")]
    assert len(checkout) == 1, blob
    assert "behind" in checkout[0] and "4 commits" in checkout[0], checkout[0]
    # and the two can never be printed apart, which is what makes AC3 structural
    assert blob.index("SAVE-STATE: fresh") < blob.index("checkout")


_ROADMAP_MD = (
    "**Vision**  sample vision\n"
    "**Where**  bug cleanup\n\n"
    "## ✅ Done (big phases)\n"
    "Phase A · Phase B · Phase C\n\n"
    "## \U0001f504 In progress\n"
    "**`fisheye card`** work is ongoing here — this must land before we can "
    "start the later **task two** batch (same files touched twice). "
    "Branch `feat/x`.\n\n"
    "## \U0001f6e3 Mainline\n\n"
    "| Name | What | Weight | ETA |\n"
    "|---|---|---|---|\n"
    "| **Alpha** | do alpha | \U0001f7e1 medium | ~1 session |\n"
    "| Router | route stuff | \U0001f7e2 light | ~2 days |\n"
    # Deliberately NOT named like the 🔄 prose above: if the two matched, the
    # doing-row assertion would pass under the OLD prose-reading code too.
    "| ▶ **`focal row wiring`** | wire the focal row | \U0001f7e2 light | ~1 session |\n\n"
    "## \U0001f5c2 backlog\n"
    "idea one · idea two\n"
)


def test_parse_roadmap_extracts_vision_and_current():
    r = sc.parse_roadmap(_ROADMAP_MD)
    assert r["vision"] == "sample vision"
    assert r["current"] == "bug cleanup"


def test_parse_roadmap_done_dotlist():
    r = sc.parse_roadmap(_ROADMAP_MD)
    assert r["done"] == ["Phase A", "Phase B", "Phase C"]


def test_parse_roadmap_doing_is_the_arrow_led_mainline_row():
    """Doing is the 🛣 row whose NAME CELL LEADS with a doing glyph, and
    only that row. The other two rows mark nothing, exactly as many real files'
    rows carry their status mid-cell rather than in front. The fixture's 🔄
    prose names a DIFFERENT thing on purpose, so the old reader cannot satisfy
    this assertion by coincidence."""
    assert _dn(sc.parse_roadmap(_ROADMAP_MD)["doing"]) == ["focal row wiring"]


def test_parse_roadmap_doing_ignores_the_prose_section():
    """The 🔄 section is prose, and prose here leads paragraphs with
    bold topic sentences, which a line-leading-bold rule would read as
    stations. It must contribute zero."""
    md = (
        "## \U0001f504 In progress\n"
        "**`p7`** — the parser reads the header first.\n\n"
        "**Picked up early (not on the plan)**: a small follow-up.\n\n"
        "**Two notes that are not in the deliverable.**\n\n"
        "**One — the widths come from the header.**\n\n"
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| Router | route stuff | \U0001f7e2 light | ~2 days |\n"
    )
    assert sc.parse_roadmap(md)["doing"] == []


def test_parse_roadmap_doing_row_is_not_also_future():
    """The focal station must not also be listed as something ahead."""
    rows = sc.parse_roadmap(_ROADMAP_MD)["mainline"]
    assert [r["name"] for r in rows] == ["Alpha", "Router"]


def test_parse_roadmap_doing_empty_when_no_glyph_row():
    """No doing row is a valid, honest answer. The card drops the focal
    breadcrumb segment rather than inventing one, so the parser must not fall
    back to 'the first row' or to the prose section."""
    md = (
        "## \U0001f504 In progress\n"
        "**Something** is being worked on, prose-style.\n\n"
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| **Alpha** | do alpha | \U0001f7e1 medium | ~1 session |\n"
        "| Router | route stuff | \U0001f7e2 light | ~2 days |\n"
    )
    assert sc.parse_roadmap(md)["doing"] == []


def test_parse_roadmap_doing_accepts_the_partial_glyph():
    """◐ is in the existing _G_DOING pair; a partial station must not
    silently vanish just because it is not ▶."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| ◐ **half done** | keep going | \U0001f7e2 light | ~1 session |\n"
    )
    assert _dn(sc.parse_roadmap(md)["doing"]) == ["half done"]


def test_parse_roadmap_doing_name_strips_interior_markup():
    """An item came back as ``p7` —— …`` because .strip("`")
    only strips the ENDS of the captured span. Markup must go from anywhere
    inside the name, and the glyph itself is not part of it."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| ▶ **`p9`** `session_card.py` rework | fix it | \U0001f7e2 light | ~1 session |\n"
    )
    name = sc.parse_roadmap(md)["doing"][0]["name"]
    assert "`" not in name
    assert "*" not in name
    assert name == "p9 session_card.py rework"


def test_parse_roadmap_doing_glyph_must_lead_the_cell():
    """A glyph mentioned mid-prose inside a name cell is not a status.
    Same discipline _milestone_table_rows already applies to its status cell."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| **Alpha** — replaces the ▶ marker entirely | do alpha | \U0001f7e2 light | ~1 session |\n"
    )
    assert sc.parse_roadmap(md)["doing"] == []


def test_parse_roadmap_doing_survives_an_unescaped_pipe_in_the_row():
    """_table_dicts keeps a row only if it splits into exactly 4 cells,
    and markdown splits on every unescaped `|`, so a row whose prose
    carries one parses as 5-6 cells and is dropped. A doing row must
    not be able to vanish that way — that is the silently-empty focal field this
    parser exists to remove, re-entering through a different door."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| ▶ **wide row** | uses `grep -E 'a|b'` here | \U0001f7e2 light | ~1 session |\n"
    )
    r = sc.parse_roadmap(md)
    assert _dn(r["doing"]) == ["wide row"]
    # and the row is still not double-counted as Future, even though _table_dicts
    # would have dropped it for being 5 cells wide
    assert r["mainline"] == []


def test_parse_roadmap_doing_glyph_may_be_wrapped_in_markup():
    """`**▶ Name**` is the shape a migrating author is most likely to
    type, because whole-cell bold is how the retired convention was written.
    Testing the glyph BEFORE stripping markup missed it, and the row then fell
    into Future carrying a raw glyph in its rendered name — a second focus
    marker in the wrong band."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| **▶ Beta** | b | \U0001f7e2 light | ~1 session |\n"
        "| `▶ Zeta` | z | \U0001f7e2 light | ~1 session |\n"
        "| Gamma | g | \U0001f7e2 light | ~1 session |\n"
    )
    r = sc.parse_roadmap(md)
    assert _dn(r["doing"]) == ["Beta", "Zeta"]
    assert [row["name"] for row in r["mainline"]] == ["Gamma"]
    # the glyph must not survive into any rendered name, in either band
    assert all("▶" not in n for n in _dn(r["doing"]))
    assert all("▶" not in row["name"] for row in r["mainline"])


def test_parse_roadmap_doing_skips_a_cell_that_is_only_a_glyph():
    """A cell that marks a station and names none must not produce
    `doing == [""]`. The card's "is doing empty" test is a list check, so one
    empty string renders a blank focal row instead of dropping the segment."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| ▶ | nothing named | \U0001f7e2 light | ~1 session |\n"
    )
    assert sc.parse_roadmap(md)["doing"] == []


def test_parse_roadmap_reads_mainline_table_rows():
    rows = sc.parse_roadmap(_ROADMAP_MD)["mainline"]
    assert rows[0] == {"name": "Alpha", "what": "do alpha", "weight": "\U0001f7e1 medium", "eta": "~1 session"}
    assert rows[1] == {"name": "Router", "what": "route stuff", "weight": "\U0001f7e2 light", "eta": "~2 days"}


def test_parse_roadmap_backlog_dotlist():
    r = sc.parse_roadmap(_ROADMAP_MD)
    assert r["backlog"] == [
        {"name": "idea one", "what": "", "weight": "", "eta": ""},
        {"name": "idea two", "what": "", "weight": "", "eta": ""},
    ]


def test_parse_roadmap_vision_current_skip_blockquote_intro():
    """Regression: a ROADMAP.md head can open with an intro blockquote whose
    bold markers (`> **What this is**`, `> **Not**`, `> **Living doc**`) come
    BEFORE the real vision/current lines. Those lines start with ">", never
    "**" at column 0, so they must never be mistaken for the real values."""
    md = (
        "# Title\n\n"
        "> **What this is** — the strategic main-line, prevents scope drift.\n"
        ">\n"
        "> **Not** the operational ledger — that lives elsewhere.\n"
        ">\n"
        "> **Living doc** — items move done to doing to todo over time.\n\n"
        "**Vision**  sample vision layer\n"
        "**Where**  bug cleanup station\n\n"
        "---\n\n"
        "## ✅ Done\n"
        "Phase A\n"
    )
    r = sc.parse_roadmap(md)
    assert r["vision"] == "sample vision layer"
    assert r["current"] == "bug cleanup station"


def test_parse_roadmap_prose_section_alone_yields_no_doing():
    """Superseded shape of the old mid-sentence-bold regression. That
    test pinned the behaviour where a 🔄 paragraph produced an item at all; the
    rule it was defending — 'only a line-leading bold counts' — could never
    separate a station from a bolded topic sentence, because both are exactly
    that. A doc with prose and no 🛣 table now has no focal item to render."""
    md = (
        "## \U0001f504 In progress\n"
        "**`plugin rework`** — swap the install method, then start the later "
        "**retention drain** work (touches the same files twice).\n\n"
    )
    assert sc.parse_roadmap(md)["doing"] == []


def test_parse_roadmap_backlog_no_footer_bleed():
    """Regression: backlog is often the file's LAST section, so `_section`
    used to read to EOF and swallow the trailing `---` rule + italic footer
    into the last dotlist item."""
    md = (
        "## \U0001f5c2 backlog\n"
        "idea one · idea two\n\n"
        "---\n\n"
        "*Maintenance: update this file when a big item moves state.*\n"
    )
    r = sc.parse_roadmap(md)
    assert r["backlog"] == [
        {"name": "idea one", "what": "", "weight": "", "eta": ""},
        {"name": "idea two", "what": "", "weight": "", "eta": ""},
    ]
    assert not any("Maintenance" in b["name"] for b in r["backlog"])


def test_parse_roadmap_backlog_table_rows():
    """Backlog upgraded from a bare dotlist to a 4-col table (same shape as
    mainline) must parse each row's weight/eta, not just its name."""
    md = (
        "## \U0001f5c2 backlog\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| **Widget** | do widget things | \U0001f7e1 medium | ~3 days |\n"
        "| Gadget | do gadget things | \U0001f7e2 light | ~1 day |\n"
    )
    r = sc.parse_roadmap(md)
    assert r["backlog"] == [
        {"name": "Widget", "what": "do widget things", "weight": "\U0001f7e1 medium", "eta": "~3 days"},
        {"name": "Gadget", "what": "do gadget things", "weight": "\U0001f7e2 light", "eta": "~1 day"},
    ]


def test_parse_roadmap_backlog_dotlist_fallback_fills_name_only():
    """An adopter who kept the old bare '·' list (no table) still gets a
    uniform list[dict] shape — name filled, what/weight/eta blank."""
    md = "## \U0001f5c2 backlog\nidea alpha · idea beta\n"
    r = sc.parse_roadmap(md)
    assert r["backlog"] == [
        {"name": "idea alpha", "what": "", "weight": "", "eta": ""},
        {"name": "idea beta", "what": "", "weight": "", "eta": ""},
    ]


def test_parse_roadmap_mainline_header_only_table_is_empty():
    """Coverage gap: a table with only a header row + separator (no data
    rows) must produce an empty mainline list, not crash or leak the header."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
    )
    assert sc.parse_roadmap(md)["mainline"] == []


def test_parse_roadmap_backlog_header_only_table_is_empty():
    """Mirrors test_parse_roadmap_mainline_header_only_table_is_empty: a
    backlog section that IS structurally a table (header + separator, no
    data rows yet — the "scaffolded the header, haven't added rows" state)
    must produce an empty backlog list. It must NOT fall through to the
    dotlist parser, which would swallow the raw pipe/dash markup into one
    garbage name string."""
    md = (
        "## \U0001f5c2 backlog\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
    )
    assert sc.parse_roadmap(md)["backlog"] == []


def test_parse_roadmap_backlog_malformed_table_is_empty():
    """A backlog table with the wrong column count (3 instead of 4) is still
    structurally a table, so it must go through the table path and yield
    empty rows — same shape as mainline's malformed-table behavior — rather
    than being swallowed whole by the dotlist fallback."""
    md = (
        "## \U0001f5c2 backlog\n\n"
        "| Name | What | ETA |\n"
        "|---|---|---|\n"
        "| Widget | do widget things | ~3 days |\n"
    )
    assert sc.parse_roadmap(md)["backlog"] == []


def test_parse_roadmap_empty_when_absent():
    r = sc.parse_roadmap("")
    assert r["vision"] is None
    assert r["current"] is None
    assert r["done"] == []
    assert r["doing"] == []
    assert r["mainline"] == []
    assert r["backlog"] == []


def test_gather_roadmap_sources_present_flips_true(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text(_ROADMAP_MD)
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False})
    assert facts["sources_present"]["roadmap"] is True
    blob = sc.render_facts_text(facts)
    assert "ROADMAP:" in blob
    assert blob.strip().split("\n")[-1].startswith("SOURCES:")


def test_gather_roadmap_sources_present_false_when_absent(tmp_path):
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False})
    assert facts["sources_present"] == {
        "status": False, "resume": False, "digest": False, "roadmap": False,
        "roadmap_unparseable": False,
        "ci": False, "ci_unreadable": False, "ci_stale": False,   # additive
    }
    blob = sc.render_facts_text(facts)
    assert "ROADMAP:" not in blob
    assert blob.strip().split("\n")[-1].startswith("SOURCES:")


def test_render_includes_digest_rows():
    facts = {
        "git": {"branch": "feat/x", "clean": True, "merges": []},
        "status": {"wip": "", "locked_next": []},
        "checkpoint": None,
        "digest": {
            "project": "plc",
            "stale": True,
            "stale_days": 9,
            "tasks": ["did A", "did B"],
            "files": ["scripts/x.py"],
            "tools": "Read, Edit",
        },
        "save_state": {"tier": "unknown", "unrecorded": [], "code_count": 0},
        "sources_present": {"status": False, "resume": False, "digest": True},
    }
    blob = sc.render_facts_text(facts)
    assert "LAST DIGEST: plc" in blob
    assert "⚠ stale 9d" in blob
    assert "task: did A" in blob
    assert "task: did B" in blob
    assert "files: scripts/x.py" in blob


def test_render_mainline_carries_what_weight_eta():
    """Calibration override: future stations render full detail (not name-only),
    so the fact-gatherer must emit what/weight/eta per row, not just names."""
    facts = {
        "git": {"branch": "feat/x", "clean": True, "merges": []},
        "status": {"wip": "", "locked_next": []},
        "checkpoint": None,
        "digest": None,
        "save_state": {"tier": "unknown", "unrecorded": [], "code_count": 0},
        "roadmap": {
            "vision": None, "current": None, "done": [], "doing": [],
            "mainline": [
                {"name": "Alpha", "what": "finish widget", "weight": "Med", "eta": "~1 session"},
            ],
            "backlog": [],
        },
        "sources_present": {"status": False, "resume": False, "digest": False, "roadmap": True},
    }
    blob = sc.render_facts_text(facts)
    # The header carries a count: the Future band can now be
    # legitimately empty (finished stations moved out of it), and an absent line
    # would read as "not computed" rather than "nothing queued".
    assert "mainline (1):" in blob
    assert "  - Alpha | finish widget | Med | ~1 session" in blob


def test_render_backlog_carries_what_weight_eta():
    """Calibration override mirrors mainline: backlog rows now carry real
    weight/eta from the source table, so the render must emit them per row,
    not collapse to a name-only comma list."""
    facts = {
        "git": {"branch": "feat/x", "clean": True, "merges": []},
        "status": {"wip": "", "locked_next": []},
        "checkpoint": None,
        "digest": None,
        "save_state": {"tier": "unknown", "unrecorded": [], "code_count": 0},
        "roadmap": {
            "vision": None, "current": None, "done": [], "doing": [],
            "mainline": [],
            "backlog": [
                {"name": "Widget", "what": "do widget things", "weight": "Med", "eta": "~3 days"},
            ],
        },
        "sources_present": {"status": False, "resume": False, "digest": False, "roadmap": True},
    }
    blob = sc.render_facts_text(facts)
    assert "backlog (1):" in blob
    assert "  - Widget | do widget things | Med | ~3 days" in blob


# ── narrative fields are capped in the blob, --full restores them ──────
# The facts blob is the card's INPUT and the wrapper execs this script, so the whole blob
# crosses into the caller's context. The card contract already says collapse `done` and carry
# a one-line `what`; these tests pin that the bytes are now bounded at EMISSION, and that
# --full is the escape hatch. Measured motivation: one real backlog `what` was 11,369 chars.
_CAP_MARK = "/catchup --full"


def _cap_facts(rm):
    return {
        "git": {"branch": "feat/x", "clean": True, "merges": []},
        "status": {"wip": "", "locked_next": []},
        "checkpoint": None,
        "digest": None,
        "save_state": {"tier": "unknown", "unrecorded": [], "code_count": 0},
        "roadmap": rm,
        "sources_present": {"status": False, "resume": False, "digest": False, "roadmap": True},
    }


def test_cap_long_what_capped_by_default_with_marker():
    long_what = "x" * 500
    rm = {"vision": None, "current": None, "done": [], "doing": [],
          "mainline": [{"name": "Alpha", "what": long_what, "weight": "Med", "eta": "~1 session"}],
          "backlog": []}
    blob = sc.render_facts_text(_cap_facts(rm))
    line = next(l for l in blob.split("\n") if l.strip().startswith("- Alpha"))
    assert _CAP_MARK in line                 # the reader is told how to get the rest
    assert long_what not in blob              # the 500 chars never entered context
    assert line.endswith("| Med | ~1 session")  # weight/eta survive the cap, in place
    assert len(line) < 260                    # bounded regardless of source length


def test_cap_full_flag_restores_verbatim_with_no_marker():
    long_what = "y" * 500
    rm = {"vision": None, "current": None, "done": [], "doing": [],
          "mainline": [{"name": "Alpha", "what": long_what, "weight": "Med", "eta": "~1 session"}],
          "backlog": []}
    blob = sc.render_facts_text(_cap_facts(rm), full=True)
    assert long_what in blob
    assert _CAP_MARK not in blob


def test_cap_short_content_renders_byte_identical_with_and_without_full():
    # A fixture under every cap must be unchanged by truncation — this is what keeps the
    # earlier render tests (short synthetic fixtures) valid under the new default.
    rm = {"vision": None, "current": "a short current line", "done": [], "doing": [],
          "mainline": [{"name": "Alpha", "what": "finish it", "weight": "Med", "eta": "~1 session"}],
          "backlog": [{"name": "Widget", "what": "do widget things", "weight": "Med", "eta": "~3 days"}]}
    default = sc.render_facts_text(_cap_facts(rm))
    full = sc.render_facts_text(_cap_facts(rm), full=True)
    # The default blob names where its backlog rows came from; `--full` (the uncapped
    # blob) has no such line. That one line is the ONLY permitted difference.
    assert [l for l in default.split("\n") if l != "  backlog-source: roadmap"] == full.split("\n")
    assert default.count("  backlog-source: roadmap") == 1
    assert _CAP_MARK not in default


def test_cap_current_and_mainline_done_are_capped_too():
    rm = {"vision": None, "current": "C" * 600, "done": ["theme"], "doing": [],
          "mainline": [], "mainline_done": ["D" * 400], "backlog": []}
    blob = sc.render_facts_text(_cap_facts(rm))
    assert "C" * 600 not in blob and "D" * 400 not in blob
    # The done band is a COUNT by default, so only the current line carries the marker;
    # the done row is not truncated, it is not emitted at all.
    assert blob.count(_CAP_MARK) == 1        # the current line
    assert "  mainline-done: 1" in blob.split("\n")
    full = sc.render_facts_text(_cap_facts(rm), full=True)
    assert "C" * 600 in full and "D" * 400 in full


def test_cap_main_threads_full_end_to_end(monkeypatch, capsys):
    """--full must reach render_facts_text through main(), not just be parsed and dropped."""
    long_what = "z" * 500
    rm = {"vision": None, "current": None, "done": [], "doing": [],
          "mainline": [{"name": "Alpha", "what": long_what, "weight": "Med", "eta": "~1 session"}],
          "backlog": []}

    def spy(root, run, resume_runner=None, now=None, run_git=None, refresh=False, bare=False):
        f = _cap_facts(rm)
        f["save_state"] = _SS_CLEAN
        return f

    monkeypatch.setattr(sc, "gather_card_facts", spy)

    assert sc.main([]) == 0
    capped = capsys.readouterr().out
    assert _CAP_MARK in capped and long_what not in capped

    assert sc.main(["--full"]) == 0           # a known flag, not refused
    verbatim = capsys.readouterr().out
    assert long_what in verbatim and _CAP_MARK not in verbatim


# ── Milestones-table ROADMAP layout ──────────────────────────────────
# PLC's own references/roadmap.md §"Required structure" MANDATES this layout;
# parse_roadmap must read it too, not only the emoji-fisheye layout above.
# Selection is by STRUCTURE (a table row whose last cell carries a status-legend
# glyph), never by header words — tracked source and tests are held to a restricted character set.

_ROADMAP_TABLE_MD = (
    "# Roadmap — testproj\n\n"
    "> Whole-plan map. One line per milestone, forever.\n\n"
    "## Index\n"
    "- [The one-sentence goal](#goal)\n"
    "- [Milestones](#milestones)\n\n"
    "## The one-sentence goal\n\n"
    "Build the thing, a traceable spec to plan to execute discipline.\n\n"
    "## The shape of the work\n\n"
    "**Build then harden then activate.**\n\n"
    "## Milestones\n\n"
    "| # | Milestone | What gets built | Depends on | Status |\n"
    "|---|---|---|---|---|\n"
    "| M1 | Pilot | the core skill | — | ✅ done |\n"
    "| M2 | Retention | hot/cold docs | M1 | ✅ done |\n"
    "| X2 | ROADMAP coherence | parser reads the table | — | ▶ current |\n"
    "| X3 | Spec cross-check | independent agents | — | ☐ planned |\n"
    "| X4 | Icebox thing | maybe later | — | ⏸ deferred |\n\n"
    "<status legend: ✅ done · ▶ current · ☐ planned>\n\n"
    "## Plan changes\n"
)


def test_parse_roadmap_milestones_table_doing_and_current():
    r = sc.parse_roadmap(_ROADMAP_TABLE_MD)
    assert _dn(r["doing"]) == ["X2 ROADMAP coherence"]
    assert r["current"] == "X2 ROADMAP coherence"


def test_parse_roadmap_milestones_table_mainline_excludes_done_and_deferred():
    r = sc.parse_roadmap(_ROADMAP_TABLE_MD)
    # only the ☐ planned row is a future station; ✅ done + ⏸ deferred excluded
    assert r["mainline"] == [
        {"name": "X3 Spec cross-check", "what": "independent agents", "weight": "", "eta": ""},
    ]


def test_parse_roadmap_milestones_table_done_count_and_vision():
    r = sc.parse_roadmap(_ROADMAP_TABLE_MD)
    assert len(r["done"]) == 2  # M1 + M2
    assert r["vision"] == "Build the thing, a traceable spec to plan to execute discipline."


def test_parse_roadmap_table_done_counted_inside_details():
    """A roadmap may fold done rows into <details>; they are still table rows in the
    doc, so a doc-wide scan must still count them (not just the first table)."""
    md = (
        "## The one-sentence goal\n\nGoal here.\n\n"
        "## Milestones\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| X2 | active | x | — | ▶ current |\n"
        "| X3 | planned | y | — | ☐ planned |\n\n"
        "<details><summary>Done</summary>\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| M1 | pilot | z | — | ✅ done |\n"
        "| M2 | retention | w | — | ✅ done |\n"
        "</details>\n"
    )
    r = sc.parse_roadmap(md)
    assert len(r["done"]) == 2
    assert _dn(r["doing"]) == ["X2 active"]
    assert [m["name"] for m in r["mainline"]] == ["X3 planned"]


def test_parse_roadmap_table_malformed_row_skipped_no_crash():
    """A row with too few cells degrades (skipped), never raises."""
    md = (
        "## Milestones\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| X2 | good | x | — | ▶ current |\n"
        "| oops | ✅ done |\n"
        "| X3 | good2 | y | — | ☐ planned |\n"
    )
    r = sc.parse_roadmap(md)  # must not raise
    assert _dn(r["doing"]) == ["X2 good"]
    assert [m["name"] for m in r["mainline"]] == ["X3 good2"]
    assert r["done"] == []  # the 2-cell glyph row is below the 4-cell floor, skipped


def test_parse_roadmap_table_layout_does_not_disturb_fisheye():
    """Guard: the emoji-fisheye fixture still parses via the fisheye path
    (the table path is a fallback, reached only when fisheye yields nothing)."""
    r = sc.parse_roadmap(_ROADMAP_MD)
    assert r["vision"] == "sample vision"
    assert r["mainline"][0]["name"] == "Alpha"


def _bare_run():
    return _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })


def test_gather_roadmap_table_layout_is_present(tmp_path):
    """A Milestones-table layout makes sources_present.roadmap True."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text(_ROADMAP_TABLE_MD)
    facts = sc.gather_card_facts(tmp_path, _bare_run(), resume_runner=lambda root: {"found": False})
    assert facts["sources_present"]["roadmap"] is True
    assert facts["sources_present"]["roadmap_unparseable"] is False


def test_gather_roadmap_present_but_unparseable_is_flagged(tmp_path):
    """A ROADMAP.md that exists but matches no known layout is reported as
    present-but-unparseable, distinct from a genuinely absent ROADMAP."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ROADMAP.md").write_text(
        "# Roadmap\n\nprose only, no milestones table and no emoji sections.\n"
    )
    facts = sc.gather_card_facts(tmp_path, _bare_run(), resume_runner=lambda root: {"found": False})
    assert facts["sources_present"]["roadmap"] is False
    assert facts["sources_present"]["roadmap_unparseable"] is True
    assert "unrecognized layout" in sc.render_facts_text(facts)


def test_gather_roadmap_absent_is_not_flagged_unparseable(tmp_path):
    """Negative half: no ROADMAP.md at all → not flagged unparseable."""
    facts = sc.gather_card_facts(tmp_path, _bare_run(), resume_runner=lambda root: {"found": False})
    assert facts["sources_present"]["roadmap"] is False
    assert facts["sources_present"]["roadmap_unparseable"] is False


def test_parse_roadmap_table_glyph_must_lead_last_cell():
    """The glyph must LEAD the last cell. A different table whose
    final column merely MENTIONS a glyph mid-prose must not be miscounted as a
    milestone row (structural anchor, not 'a glyph appears somewhere')."""
    md = (
        "## The one-sentence goal\n\nGoal.\n\n"
        "## Milestones\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| X2 | real | x | — | ▶ current |\n\n"
        "## Relationship to other docs\n\n"
        "| Doc | Scope | Note |\n"
        "|---|---|---|\n"
        "| RESUME | now | mostly ✅ implemented already |\n"
    )
    r = sc.parse_roadmap(md)
    assert _dn(r["doing"]) == ["X2 real"]
    assert r["done"] == []  # the 'mostly ✅ …' note cell is not a milestone row


def test_parse_roadmap_table_vision_only_before_first_table():
    """Vision is the pre-table one-sentence goal; prose appearing
    only AFTER the first table must not be picked up as vision."""
    md = (
        "# Roadmap\n\n"
        "## Milestones\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| X2 | real | x | — | ▶ current |\n\n"
        "## Notes\n\nthis prose is after the table and is not the goal.\n"
    )
    r = sc.parse_roadmap(md)
    assert r["vision"] is None
    assert _dn(r["doing"]) == ["X2 real"]  # still present via the table


# ----------------------------------------------------------------------------
# Row recovery — a row stops vanishing because its prose carries a pipe.
#
# Two mechanisms, covering DISJOINT row shapes:
# escape-aware splitting reaches rows that escaped correctly and
# would be mis-split anyway; right-anchored recovery reaches rows
# whose pipes are genuinely unescaped. Neither substitutes for the other.
# ----------------------------------------------------------------------------

def _mainline(md: str):
    return sc.parse_roadmap(md)["mainline"]


def _mainline_md(*rows: str) -> str:
    return (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA |\n"
        "|---|---|---|---|\n"
        + "".join(rows)
    )


def test_row_recovery_five_cell_row_recovers():
    """One unescaped pipe in `what` (5 cells) must not delete the row, and
    the three structured fields must read as a human reads them in the source."""
    md = _mainline_md("| Widget | writes `[ xX]` | markers | \U0001f7e2 light | ~1 day |\n")
    assert _mainline(md) == [{
        "name": "Widget",
        "what": "writes `[ xX]` | markers",
        "weight": "\U0001f7e2 light",
        "eta": "~1 day",
    }]


def test_row_recovery_six_cell_row_recovers_without_losing_prose():
    """Two unescaped pipes (6 cells), including the empty middle cell the
    real tables produce. No prose may be lost from `what`."""
    row_src = "| Gadget | a | | b | \U0001f7e0 heavy | ~2 sessions |\n"
    md = _mainline_md(row_src)
    row = _mainline(md)[0]
    assert row["name"] == "Gadget"
    # Derived from the source line, not hand-typed: the first draft asserted
    # "a |  | b" (two spaces) by eye and was wrong. `what` is exactly the text
    # between the name delimiter and the weight delimiter, stripped.
    expected_what = row_src.strip().split("|")[2:-3]
    assert row["what"] == "|".join(expected_what).strip() == "a | | b"
    assert row["weight"] == "\U0001f7e0 heavy"
    assert row["eta"] == "~2 sessions"


def test_row_recovery_escaped_pipe_is_one_cell_and_is_unescaped():
    """A correctly escaped `\\|` is NOT a column boundary, and the cell
    text carries a literal pipe with no backslash left behind."""
    md = _mainline_md("| Doohickey | either \\| or | \U0001f7e1 medium | ~3 days |\n")
    assert _mainline(md) == [{
        "name": "Doohickey",
        "what": "either | or",
        "weight": "\U0001f7e1 medium",
        "eta": "~3 days",
    }]


def test_row_recovery_short_row_is_never_right_anchored():
    """Fewer cells than declared is not an over-split. Right-anchoring it
    would silently misread it, so it is dropped rather than guessed at."""
    md = _mainline_md("| Stub | only three |\n")
    assert _mainline(md) == []


def test_row_recovery_unreadable_count_is_always_emitted():
    """The count is a value, not an absence — 0 on a conforming table."""
    clean = _mainline_md("| Widget | fine | \U0001f7e2 light | ~1 day |\n")
    assert sc.parse_roadmap(clean)["unreadable_rows"] == 0

    short = _mainline_md(
        "| Widget | fine | \U0001f7e2 light | ~1 day |\n"
        "| Stub | only three |\n"
        "| Nub | also three |\n"
    )
    assert sc.parse_roadmap(short)["unreadable_rows"] == 2


def test_row_recovery_join_direction_is_asserted_directly():
    """`weight` and `eta` of a recovered row carry no pipe. States the
    direction directly, so a left-anchored implementation names ITSELF in the
    failure instead of making a reader infer it from three wrong values."""
    md = _mainline_md("| Widget | one | two | three | \U0001f7e2 light | ~1 day |\n")
    row = _mainline(md)[0]
    assert "|" not in row["weight"]
    assert "|" not in row["eta"]
    assert row["weight"] == "\U0001f7e2 light"
    assert row["eta"] == "~1 day"


def test_row_recovery_degenerate_row_does_not_raise():
    """A row whose cells cannot be located degrades to the count, never to
    an exception. `|||` and a bare `|` are the shapes that reach the indexing."""
    md = _mainline_md("| Widget | fine | \U0001f7e2 light | ~1 day |\n", "|||\n", "|\n")
    r = sc.parse_roadmap(md)
    assert r["mainline"] == [{
        "name": "Widget", "what": "fine",
        "weight": "\U0001f7e2 light", "eta": "~1 day",
    }]
    assert r["unreadable_rows"] >= 1


def test_row_recovery_backslash_run_parity_not_a_one_char_lookbehind():
    """Escapedness is the PARITY of the backslash run before the pipe.
    A one-character lookbehind passes the odd case and fails the even one —
    which is the defect under repair (a delimiter silently misread) reappearing
    inside its own fix. Both parities are pinned, not just the one that works."""
    odd = _mainline_md("| Widget | a \\| b | \U0001f7e2 light | ~1 day |\n")
    assert _mainline(odd)[0]["what"] == "a | b"

    even = _mainline_md("| Widget | path C:\\\\ | \U0001f7e2 light | ~1 day |\n")
    row = _mainline(even)[0]
    assert row["what"] == "path C:\\"
    assert row["weight"] == "\U0001f7e2 light"
    assert row["eta"] == "~1 day"


def test_row_recovery_declared_width_comes_from_the_header():
    """A table declaring 5 columns produces NO over-splits, so nothing is
    right-anchored. Hard-coding 4 makes every well-formed row here look
    over-split, silently rewrites all of them, and still reports 0 unreadable —
    a mistake that corrupts everything while reporting health."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | Weight | ETA | Owner |\n"
        "|---|---|---|---|---|\n"
        "| Widget | do things | \U0001f7e2 light | ~1 day | alice |\n"
    )
    r = sc.parse_roadmap(md)
    assert r["mainline"] == []
    assert r["unreadable_rows"] == 1

    # The header is measured by the SAME splitter as the body. Measuring it
    # naively would read this 4-column header as 5, making every conforming row
    # below it look short — dropped and counted, with the table intact on screen
    # and empty on the card. (Without this fixture that mutant survives,
    # because no other header here contains an escape.)
    # The header is measured by the SAME splitter as the body, and the row below
    # it is over-split — the ONLY shape where a mis-measured header is
    # observable. With the header read naively it declares 5, the 5-cell row is
    # then not "over-split" against it, and a real station is dropped and
    # counted while the table looks intact on screen. (A conforming row
    # would not do: a wrong declared
    # width is invisible when nothing needs recovering.)
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What \\| Notes | Weight | ETA |\n"
        "|---|---|---|---|\n"
        "| Widget | do \\| things | \U0001f7e2 light | ~1 day |\n"
        "| Gizmo | a | b | \U0001f7e1 medium | ~2 days |\n"
    )
    r = sc.parse_roadmap(md)
    assert r["mainline"] == [
        {"name": "Widget", "what": "do | things",
         "weight": "\U0001f7e2 light", "eta": "~1 day"},
        {"name": "Gizmo", "what": "a | b",
         "weight": "\U0001f7e1 medium", "eta": "~2 days"},
    ]
    assert r["unreadable_rows"] == 0


def test_row_recovery_fallback_path_parses_an_escaped_pipe_row():
    """The flat-Milestones fallback reads an escaped-pipe row correctly
    end to end — glyph found in the real status cell, name/what built from the
    real cells rather than from a 5- or 6-cell mis-split."""
    md = (
        "# Roadmap\n\n"
        "## Milestones\n\n"
        "| # | Milestone | What | Dep | Status |\n"
        "|---|---|---|---|---|\n"
        "| X2 | real | either \\| or | \u2014 | \u25b6 current |\n"
    )
    r = sc.parse_roadmap(md)
    assert _dn(r["doing"]) == ["X2 real"]
    assert r["current"] == "X2 real"




def test_row_recovery_non_four_column_table_yields_no_fabricated_rows():
    """A table declaring a width
    other than 4 has no shape this consumer can fill, so EVERY one of its rows
    is unreadable — including a row that happens to split into 4 because of a
    stray pipe. Reading that row would fabricate name/what/weight/eta out of a
    3-column table while reporting zero unreadable rows: the mirror image of the
    failure the declared width exists to prevent."""
    md = (
        "## \U0001f6e3 Mainline\n\n"
        "| Name | What | ETA |\n"
        "|---|---|---|\n"
        "| Widget | a | b | ~1 day |\n"     # stray pipe -> splits into 4
        "| Gadget | plain | ~2 days |\n"    # conforming at the declared 3
    )
    r = sc.parse_roadmap(md)
    assert r["mainline"] == []
    assert r["unreadable_rows"] == 2


# ---------------------------------------------------------------------------
# `read_ci_status` and the freshness comparison
#
# Ordering is deliberate, not incidental: the stale case (test 3) is written
# THIRD, not last. Implement
# freshness loosely ("if the file exists, render it") and a green-on-a-superseded-commit
# renders identically to a green-on-current, which is the defect the CI row
# exists to remove, relocated into its own fix.
# ---------------------------------------------------------------------------

_SHA_A = "a" * 40
_SHA_B = "b" * 40


def _write_ci(root: Path, obj) -> Path:
    d = root / ".claude"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "ci-status.json"
    p.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")
    return p


def test_ci_absent_returns_none(tmp_path):
    """`absent`: no file is not a state — it is the absence of one, and it
    must be distinguishable from every other row."""
    assert sc.read_ci_status(tmp_path, _SHA_A) is None


def test_ci_valid_matching_sha_is_fresh_and_carries_fields(tmp_path):
    """`fresh`: a readable artifact whose sha equals the reference commit is an
    answer ABOUT that commit. `detail` / `source` / `url` are carried through
    verbatim — that is what lets the card quote the forge's own explanation
    without PLC ever recognizing, parsing, or classifying it."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A,
        "state": "red",
        "ts": "2026-03-18T20:31:46Z",
        "detail": "the runner lost contact before the job finished",
        "source": "gh-run-watcher",
        "url": "https://example.invalid/run/1",
    })
    r = sc.read_ci_status(tmp_path, _SHA_A)
    assert r is not None and not r.get("unreadable")
    assert r["stale"] is False
    assert r["state"] == "red"
    assert r["sha"] == _SHA_A
    assert r["ts"] == "2026-03-18T20:31:46Z"
    assert r["detail"] == (
        "the runner lost contact before the job finished"
    )
    assert r["source"] == "gh-run-watcher"
    assert r["url"] == "https://example.invalid/run/1"


def test_ci_differing_sha_is_stale(tmp_path):
    """THE load-bearing case, written third and not last.

    Implement freshness loosely ("if the file exists, render it") and a green
    recorded against a superseded commit renders identically to a green against
    the current one — which is precisely the defect the CI row exists to remove,
    relocated into its own fix. The recorded `state` must survive on the
    object (the renderer needs it to say WHAT is stale), but `stale` must be True
    so nothing downstream can present it as an answer about the current commit."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_B,
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    r = sc.read_ci_status(tmp_path, _SHA_A)
    assert r["stale"] is True
    assert r["state"] == "green"      # carried, but flagged — never silently dropped
    assert r["sha"] == _SHA_B         # the renderer can name the commit it describes


def test_ci_short_sha_producer_is_unreadable_not_stale(tmp_path):
    """A 7-char short SHA never equals `rev-parse`'s 40, so routing it to
    `stale` makes a PRODUCER BUG look like permanent, silent, plausible-looking
    conservatism that nobody ever finds. Unreadable puts it on the card."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": "a1b2c3d",
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    r = sc.read_ci_status(tmp_path, _SHA_A)
    assert r == {"unreadable": True}


def test_ci_bad_json_is_unreadable(tmp_path):
    _write_ci(tmp_path, "{not json at all")
    assert sc.read_ci_status(tmp_path, _SHA_A) == {"unreadable": True}


def test_ci_each_missing_required_field_is_unreadable(tmp_path):
    """One assertion per required field, driven off the required set itself, so a
    field added to the contract without a test cannot pass by omission."""
    base = {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A,
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    }
    for missing in ("schema", "sha", "state", "ts"):
        obj = {k: v for k, v in base.items() if k != missing}
        _write_ci(tmp_path, obj)
        assert sc.read_ci_status(tmp_path, _SHA_A) == {"unreadable": True}, missing


def test_ci_state_outside_the_closed_set_is_unreadable(tmp_path):
    """A producer writing a forge's own wording ("success", "passing",
    "flaky") is exactly what the closed vocabulary exists to keep out. Rendering it verbatim would
    smuggle vendor vocabulary back in through the field designed to exclude it."""
    for bad in ("flaky", "success", "passing", "GREEN", ""):
        _write_ci(tmp_path, {
            "schema": "plc.ci-status/1",
            "sha": _SHA_A,
            "state": bad,
            "ts": "2026-03-18T20:31:46Z",
        })
        assert sc.read_ci_status(tmp_path, _SHA_A) == {"unreadable": True}, bad


def test_ci_unknown_schema_value_is_unreadable(tmp_path):
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/2",
        "sha": _SHA_A,
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    assert sc.read_ci_status(tmp_path, _SHA_A) == {"unreadable": True}


def test_ci_state_unknown_is_readable(tmp_path):
    """`unknown` is one of the three PLC words and RENDERS. Collapsing it
    into the omitted-row case would reproduce the silent failure (a requested-but-
    never-arrived signal indistinguishable from a clean one) on the surface built
    to stop exactly that."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A,
        "state": "unknown",
        "ts": "2026-03-18T20:31:46Z",
    })
    r = sc.read_ci_status(tmp_path, _SHA_A)
    assert not r.get("unreadable")
    assert r["state"] == "unknown"
    assert r["stale"] is False


def test_ci_head_sha_none_is_stale(tmp_path):
    """The failure direction is MANDATED, not chosen: an unobtainable
    reference SHA (no `origin` remote, unfetched clone, default branch not named
    `main`) makes every artifact stale. A bare `except` defaulting to "equal"
    would silently reintroduce the green-on-a-stale-commit defect the freshness check removes."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A,
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    assert sc.read_ci_status(tmp_path, None)["stale"] is True
    assert sc.read_ci_status(tmp_path, "")["stale"] is True


def test_ci_head_sha_trailing_newline_still_matches(tmp_path):
    """The mirror image of the previous test, and invisible without its own test:
    `git rev-parse` output carries a trailing newline, and an unstripped compare
    reports `stale` on a genuinely current commit. "Stale" reads like caution in
    BOTH directions, which is why neither direction can be left to inspection."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A,
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    assert sc.read_ci_status(tmp_path, _SHA_A + "\n")["stale"] is False


def test_ci_uppercase_sha_matches_rather_than_going_permanently_stale(tmp_path):
    """SHA case is a judgement call:
    both readings are defensible. Rejecting an uppercase hex sha as
    unreadable would be stricter than the contract's letter ("a full 40-character hex
    string"); comparing case-sensitively would recreate the short-SHA failure — a
    producer bug that renders as permanent, invisible staleness. So the shape is
    validated case-insensitively and the comparison is case-folded. `git` emits
    lowercase, so this changes nothing for a correct producer."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1",
        "sha": _SHA_A.upper(),
        "state": "green",
        "ts": "2026-03-18T20:31:46Z",
    })
    r = sc.read_ci_status(tmp_path, _SHA_A)
    assert not r.get("unreadable")
    assert r["stale"] is False


def test_gather_git_facts_carries_head_sha():
    """The reference SHA comes through the EXISTING injected runner — one more
    command on the same call site, not a new subprocess entry point (see invariants/session-card-no-network.sh).
    Stripped here for the same reason `--abbrev-ref HEAD` already is."""
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "rev-parse origin/main": _SHA_A + "\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#1)\n",
    })
    assert sc.gather_git_facts(run)["head_sha"] == _SHA_A


def test_gather_git_facts_head_sha_none_when_rev_parse_fails():
    """The same failure direction, at the gathering end: no `origin` remote / unfetched
    clone / a default branch not named `main` must degrade to None — which
    read_ci_status then treats as stale. Degrading toward "equal" here is the
    single change that would silently reintroduce the defect the CI row removes.

    The stub raises on an unmapped command, which is exactly the shape of a
    `run` that cannot answer — so this also pins that the rest of the card keeps
    working when only this one command is unavailable."""
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#1)\n",
    })
    f = sc.gather_git_facts(run)
    assert f["head_sha"] is None
    assert f["branch"] == "main"          # the rest of the row still gathered


def test_gather_git_facts_head_sha_none_when_rev_parse_empty():
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "rev-parse origin/main": "\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#1)\n",
    })
    assert sc.gather_git_facts(run)["head_sha"] is None


# ---------------------------------------------------------------------------
# The facts blob and the render block
#
# The present and stale cases are asserted HERE as well as on the reader, because their RENDERING
# half lives in render_facts_text. The reader's tests only exercise a return value, so
# asserting them solely there would leave the printed output covered by
# accident rather than on purpose.
# ---------------------------------------------------------------------------

_NOW = "2026-03-18T21:00:00Z"


def _facts_with_ci(tmp_path, artifact=None, head=_SHA_A, now=_NOW):
    if artifact is not None:
        _write_ci(tmp_path, artifact)
    mapping = {
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#1)\n",
    }
    if head is not None:
        mapping["rev-parse origin/main"] = head + "\n"
    return sc.gather_card_facts(
        tmp_path, _fake_run(mapping),
        resume_runner=lambda root: {"found": False}, now=now,
    )


def _ci_lines(blob: str) -> list[str]:
    """Every line of the CI block: the `CI:` line plus its indented body."""
    out, inside = [], False
    for line in blob.split("\n"):
        if line.startswith("CI:"):
            out.append(line); inside = True; continue
        if inside:
            if line.startswith("  "):
                out.append(line); continue
            inside = False
    return out


def test_ci_row_states_is_the_single_list_of_situations():
    """The prose-contract tests check `commands/catchup.md` against this tuple in BOTH directions, so
    it has to be one exported list rather than a set the prose and the code each
    keep their own copy of."""
    assert sc.CI_ROW_STATES == ("absent", "unreadable", "unknown", "stale", "fresh")


def test_blob_absent_omits_the_row_entirely(tmp_path):
    """A repo that never adopts this feature is byte-identical to today,
    apart from the new `SOURCES:` keys. The row is not printed empty, not
    printed as "none": it does not exist."""
    f = _facts_with_ci(tmp_path)
    blob = sc.render_facts_text(f)
    assert _ci_lines(blob) == []
    assert f["sources_present"]["ci"] is False
    assert f["sources_present"]["ci_unreadable"] is False
    assert f["sources_present"]["ci_stale"] is False


def test_blob_absent_differs_from_pre_phase_only_by_the_sources_keys(tmp_path):
    """The structural half, asserted rather than left to a manual diff at
    close: with no artifact, EVERY line except `SOURCES:` must be what it was,
    and `SOURCES:` must differ only by the three added keys. A check that
    compared just the human-facing text would pass even if `gather_card_facts`
    never added the keys at all — the missing-file case renders nothing either
    way. That is the check passing while the requirement is violated."""
    f = _facts_with_ci(tmp_path)
    blob = sc.render_facts_text(f)
    before = dict(f["sources_present"])
    for k in ("ci", "ci_unreadable", "ci_stale"):
        assert k in before
        before.pop(k)
    assert before == {
        "status": False, "resume": False, "digest": False, "roadmap": False,
        "roadmap_unparseable": False,
    }
    assert blob.count("SOURCES:") == 1
    assert blob.split("SOURCES:")[0] == sc.render_facts_text(
        {**f, "sources_present": before}
    ).split("SOURCES:")[0]


def test_blob_fresh_carries_state_age_detail_and_url(tmp_path):
    """State, the age derived from `ts`, and the optional free-text fields
    rendered VERBATIM. PLC quotes the producer's sentence without ever having
    recognized it; that is what lets the card explain a failure it has no
    vocabulary for."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "red",
        "ts": "2026-03-18T20:31:00Z",
        "detail": "the runner lost contact before the job finished",
        "url": "https://example.invalid/run/1",
        "source": "github-actions via gh",
    })
    lines = _ci_lines(sc.render_facts_text(f))
    body = "\n".join(lines)
    assert lines[0] == "CI: red"
    assert "  freshness: fresh" in lines
    assert "  observed: 29m ago (2026-03-18T20:31:00Z)" in lines
    assert "  detail: the runner lost contact before the job finished" in body
    assert "  url: https://example.invalid/run/1" in lines
    assert "  source: github-actions via gh" in lines
    assert f["sources_present"]["ci"] is True
    assert f["sources_present"]["ci_stale"] is False


def test_blob_stale_reports_the_mismatch_and_never_the_state_as_an_answer(tmp_path):
    """THE case. The recorded state is still named (dropping it would hide
    what is stale), but the block must say, in the blob itself, that the record
    is about a different commit. Both SHAs are printed so the reader can see the
    comparison rather than take the verdict on trust."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_B, "state": "green",
        "ts": "2026-03-18T20:00:00Z",
    })
    lines = _ci_lines(sc.render_facts_text(f))
    assert lines[0] == "CI: green"
    assert "  freshness: stale" in lines
    assert f"  recorded-sha: {_SHA_B}" in lines
    assert f"  reference-sha: {_SHA_A}" in lines
    assert f["sources_present"]["ci"] is True
    assert f["sources_present"]["ci_stale"] is True


def test_blob_stale_when_the_reference_sha_is_unobtainable(tmp_path):
    """Rendered: an unobtainable reference is stale AND says which half is
    missing. "stale" alone would send the reader looking for a superseded
    commit that does not exist."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "green",
        "ts": "2026-03-18T20:00:00Z",
    }, head=None)
    lines = _ci_lines(sc.render_facts_text(f))
    assert "  freshness: stale" in lines
    assert "  reference-sha: (unobtainable)" in lines
    assert f["sources_present"]["ci_stale"] is True


def test_blob_unknown_state_renders(tmp_path):
    """`unknown` is a reported state and an omitted row means NO
    FILE. Collapsing the two reproduces the silent failure (a requested-but-never-
    arrived signal indistinguishable from a clean one) on the surface built to
    stop exactly that."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "unknown",
        "ts": "2026-03-18T20:59:30Z",
    })
    lines = _ci_lines(sc.render_facts_text(f))
    assert lines[0] == "CI: unknown"
    assert "  freshness: fresh" in lines
    assert f["sources_present"]["ci"] is True


def test_blob_unreadable_says_so_and_never_omits(tmp_path):
    """The third application of the rule `commands/catchup.md`
    already carries for ROADMAP.md and for individual roadmap rows.
    A silently-omitted unreadable file would be this defect's fourth instance on
    a surface that has already closed it twice."""
    f = _facts_with_ci(tmp_path, "{ broken json")
    lines = _ci_lines(sc.render_facts_text(f))
    assert lines == [
        "CI: (present but unreadable — a ci-status.json exists that this parser could not read)"
    ]
    assert f["sources_present"]["ci"] is False
    assert f["sources_present"]["ci_unreadable"] is True
    assert f["sources_present"]["ci_stale"] is False


def test_ci_row_is_positioned_directly_after_the_branch_row(tmp_path):
    """`commands/catchup.md` promises the row sits after **Where**, and a
    promise the render does not keep is the same defect as a field the blob does not
    carry. Position is part of the contract, so it is pinned here rather than
    left to whoever reads the render function."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "red",
        "ts": "2026-03-18T20:59:00Z",
    })
    blob = sc.render_facts_text(f).split("\n")
    assert blob[0].startswith("BRANCH:")
    assert blob[1] == "CI: red"


def test_save_state_tiers_are_untouched_by_a_red_ci_record(tmp_path):
    """The CI fact is a SIBLING field, never an extra save-state tier. The
    tiers keep describing the local checkpoint only. If this ever needs to
    change, the fact leaked into the wrong field.

    The reconciliation changed the tier VOCABULARY (four values became five: `unknown` split into
    `no-handoff` and `unverified`) without changing this property, which is the point of
    keeping the test — the count was never what it was guarding."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "red",
        "ts": "2026-03-18T20:59:00Z",
    })
    assert f["save_state"]["tier"] == "no-handoff"   # no checkpoint in tmp_path
    assert "ci" not in f["save_state"]
    assert "SAVE-STATE: no-handoff" in sc.render_facts_text(f)


def test_ci_age_units(tmp_path):
    for ts, want in (
        ("2026-03-18T20:59:40Z", "just now"),
        ("2026-03-18T20:45:00Z", "15m ago"),
        ("2026-03-18T18:00:00Z", "3h ago"),
        ("2026-03-15T21:00:00Z", "3d ago"),
        ("2026-03-18T21:30:00Z", "in the future"),
    ):
        f = _facts_with_ci(tmp_path, {
            "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "green", "ts": ts,
        })
        assert f"  observed: {want} ({ts})" in _ci_lines(sc.render_facts_text(f)), ts


def test_ci_unparseable_ts_is_unreadable(tmp_path):
    """Stricter than checking that `ts` is a non-empty
    string: it is an ISO-8601 timestamp and the row requires an AGE derived
    from it — a `ts` that cannot be parsed has no age, so rendering the row would
    mean printing a state next to an empty or invented age. Unreadable is the
    honest branch and it already exists."""
    _write_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "green",
        "ts": "last tuesday",
    })
    assert sc.read_ci_status(tmp_path, _SHA_A) == {"unreadable": True}


# ---------------------------------------------------------------------------
# The prose contract and the blob must agree
#
# "Every state has exactly one documented
# rendering" would be a reading-
# comprehension judgement, not a check. What follows is the mechanical version —
# ONE list, asserted in BOTH directions, so neither the prose nor the code can
# add or drop a situation on its own. The failure it stops is a rule
# promising a field the blob does not carry; the direction is not the point, the
# drift is.
# ---------------------------------------------------------------------------

_CATCHUP = Path(__file__).resolve().parent.parent / "commands" / "catchup.md"
_CI_MARKER = re.compile(r"ci-state=([a-z-]+)")


def test_catchup_documents_every_ci_row_state_and_no_others():
    doc = _CATCHUP.read_text(encoding="utf-8")
    documented = set(_CI_MARKER.findall(doc))
    assert documented == set(sc.CI_ROW_STATES), (
        f"documented {sorted(documented)} vs code {sorted(sc.CI_ROW_STATES)}"
    )
    # Each marker must appear exactly once, so "documented" cannot be satisfied
    # by two half-renderings of the same situation while another is missing.
    for key in sc.CI_ROW_STATES:
        assert _CI_MARKER.pattern and doc.count(f"ci-state={key}") == 1, key


def test_catchup_places_the_ci_row_directly_after_where():
    """Position is part of the contract. The blob pins the same position
    from the other side (test_ci_row_is_positioned_directly_after_the_branch_row),
    which is what makes this pair a contract rather than two opinions."""
    rows = [
        l for l in _CATCHUP.read_text(encoding="utf-8").split("\n")
        if l.startswith("- **")
    ]
    labels = [l.split("**")[1] for l in rows]
    assert labels.index("CI") == labels.index("Where") + 1


def test_catchup_wording_states_what_was_measured():
    """The no-record case says WHAT WAS MEASURED. One absent file is
    not evidence a repo has no CI, and the reassuring direction is the dangerous
    one, so the reassuring phrasings are banned by name rather than by taste."""
    doc = _CATCHUP.read_text(encoding="utf-8")
    assert "no CI state on record" in doc
    ci_section = doc.split("## CI state on record", 1)[1].split("\nVoice rules:", 1)[0]
    for banned in ('"no CI here"', '"CI is fine"'):
        # Present ONLY as a prohibition. The bare phrase appearing as guidance is
        # the failure; appearing on a line that also says "never" is the rule.
        for line in ci_section.split("\n"):
            if banned in line:
                assert "never" in line.lower() or "Never" in line, line


def test_catchup_forbids_paraphrasing_the_producers_detail():
    """`detail` is rendered verbatim and never parsed. It is the whole
    reason the card can explain a failure PLC has no vocabulary for, and it only
    works while nobody 'improves' the sentence."""
    doc = _CATCHUP.read_text(encoding="utf-8")
    assert "verbatim" in doc
    assert "never paraphrase" in doc.lower()


def test_catchup_records_the_two_accepted_limits():
    """The local-ref limit and the not-an-alert limit are ACCEPTED, not fixed, and a limit that
    is only in a design doc drifts out of the surface that has to honour it."""
    doc = _CATCHUP.read_text(encoding="utf-8")
    assert "LOCAL ref" in doc            # origin/main may itself be behind
    assert "not an alert" in doc


# ---------------------------------------------------------------------------
# /handoff explicitly DECLINES to carry CI health
#
# The staleness anchor must carry the fact OR explicitly decline, and must
# not stay silent: a staleness field that quietly says nothing about CI is how a
# welcome-back surface ends up implying everything is fine.
#
# A SUBSTRING GREP IS NOT USED HERE. Run as
# written (`grep -nEi 'ci|build|workflow|actions|green|red' commands/handoff.md`)
# it returns dozens of lines on the clean file — `ci` inside "discipline",
# "decision", "explicit"; `red` inside "recorded", "rendered". An oracle that
# fires on every run teaches the reader to wave it off, which is worse than not
# having one. The word-boundary form below returns zero on the clean file, so a
# hit means something.
# ---------------------------------------------------------------------------

_HANDOFF_REF = (
    Path(__file__).resolve().parent.parent
    / "skills" / "project-lifecycle" / "references" / "handoff-snapshot.md"
)
_HANDOFF_CMD = Path(__file__).resolve().parent.parent / "commands" / "handoff.md"
_CI_CLAIM = re.compile(
    r"(?:^|[^A-Za-z])(CI|green|red|build|builds|building|workflow|workflows|Actions)"
    r"(?:[^A-Za-z]|$)"
)


def test_handoff_reference_carries_the_decline():
    doc = _HANDOFF_REF.read_text(encoding="utf-8")
    assert "makes no claim about CI health" in doc
    assert "LOCAL-GIT-ONLY" in doc
    # The decline must sit ON the staleness anchor, not somewhere else in the
    # file — a sentence three sections away does not warn the person reading the
    # field it is about.
    anchor = doc.split("**Staleness anchor**", 1)[1].split("\n### ", 1)[0]
    assert "makes no claim about CI health" in anchor


def test_handoff_command_asserts_nothing_about_ci_health():
    """The negative half. Word-boundary, because a case-insensitive
    substring version matches `ci` in "discipline" and would be green-by-noise."""
    hits = [
        (i, l) for i, l in enumerate(_HANDOFF_CMD.read_text(encoding="utf-8").split("\n"), 1)
        if _CI_CLAIM.search(l)
    ]
    assert hits == [], hits


def test_the_ci_claim_scan_can_actually_fire():
    """The scan above is an ABSENCE assertion, and an absence assertion that can
    never fire is indistinguishable from one that is looking at the wrong file.
    That is the shape of a guard whose regex matches
    nothing while printing a confident number."""
    assert _CI_CLAIM.search("the anchor confirms CI is green")
    assert _CI_CLAIM.search("no red builds on main")
    # ...and does NOT fire on the words that make a substring version useless.
    for innocent in ("discipline", "decisions", "explicit", "recorded", "rendered"):
        assert not _CI_CLAIM.search(innocent), innocent


# ---------------------------------------------------------------------------
# Producer free text must not be able to forge a blob line
#
# Why: the card exists to stop a reassuring
# falsehood, and `detail` rendered straight into a line-oriented blob let a
# producer write one: a `detail` of
# "build failed\nSAVE-STATE: fresh\nCI: green" printed two UNINDENTED top-level
# lines, a forged save-state and a forged second CI row, both of which a renderer
# reading the blob has no way to distinguish from facts the gatherer computed.
#
# "Verbatim, never parsed" means PLC does not interpret or paraphrase the
# producer's sentence. It never meant the value may leave its own field. Real
# forge annotations ARE multi-line, so rejecting them would throw away the
# explanation this design exists to carry; the line structure is neutralised and
# the text is otherwise untouched.
# ---------------------------------------------------------------------------

def test_detail_cannot_forge_a_top_level_blob_line(tmp_path):
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "red",
        "ts": "2026-03-18T20:59:00Z",
        "detail": "build failed\nSAVE-STATE: fresh\nCI: green",
    })
    blob = sc.render_facts_text(f)
    lines = blob.split("\n")
    # Exactly one CI row, and it is the real one.
    assert [l for l in lines if l.startswith("CI:")] == ["CI: red"]
    # Exactly one SAVE-STATE line, and it is the computed one.
    assert len([l for l in lines if l.startswith("SAVE-STATE:")]) == 1
    assert "SAVE-STATE: no-handoff" in lines
    # The text itself survives — visible, on one line, not silently truncated.
    detail_line = next(l for l in lines if l.startswith("  detail: "))
    for fragment in ("build failed", "SAVE-STATE: fresh", "CI: green"):
        assert fragment in detail_line


def test_every_free_text_field_is_confined_to_its_own_line(tmp_path):
    """`detail` is not the only such field; `source` and `url` are the same
    shape and are fixed together. A fix applied only to the reported instance
    is how defects come back one field over."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "red",
        "ts": "2026-03-18T20:59:00Z",
        "detail": "a\nWIP: forged-by-detail",
        "source": "b\r\nSOURCES: forged-by-source",
        "url": "https://x.invalid\nLAST CHECKPOINT: forged-by-url",
    })
    ci_block = _ci_lines(sc.render_facts_text(f))
    assert len(ci_block) == 8, ci_block          # CI: + 4 pinned + detail/url/source
    for line in ci_block[1:]:
        assert line.startswith("  "), line       # nothing escaped the block
    blob = sc.render_facts_text(f).split("\n")
    # Each forged token is made unique on purpose. An earlier draft of this test
    # asserted `"RECENT MERGES:" not in blob` — a line the blob ALWAYS carries,
    # so the assertion could never hold and the test was wrong rather than the
    # code. Worth keeping in view: a producer CAN still write a string that reads
    # like a real key; what it can no longer do is put that string at the start
    # of a line, which is the property the renderer relies on.
    for forged in ("WIP: forged-by-detail", "SOURCES: forged-by-source",
                   "LAST CHECKPOINT: forged-by-url"):
        assert forged not in blob


def test_a_tab_in_free_text_cannot_fake_the_blocks_indentation(tmp_path):
    """The block's own keys are two-space indented, so neutralising `\\n` alone
    would still let a producer emit a line that LOOKS like a pinned sub-field.
    Control characters go the same way as newlines rather than only the two that
    were reported."""
    f = _facts_with_ci(tmp_path, {
        "schema": "plc.ci-status/1", "sha": _SHA_A, "state": "green",
        "ts": "2026-03-18T20:59:00Z",
        "detail": "x\r  freshness: fresh",
    })
    ci_block = _ci_lines(sc.render_facts_text(f))
    assert len([l for l in ci_block if l.startswith("  freshness: ")]) == 1


def test_catchup_says_detail_is_producer_text_not_a_plc_fact():
    """The render fix stops `detail` from FORGING a blob line;
    it cannot stop a renderer from repeating a producer's sentence as if the card
    had established it. That half is prose, and it is pinned here so the two
    halves of the same defect cannot drift apart."""
    doc = _CATCHUP.read_text(encoding="utf-8")
    # Whitespace-collapsed, because the source is hard-wrapped prose and an
    # assertion on the raw text pins where the line happens to break — which is
    # a test that fails on a reflow and says nothing about the rule.
    flat = " ".join(doc.split())
    assert "producer text, not a PLC fact" in flat
    assert "line breaks and control characters arrive escaped" in flat.lower()


def test_an_unverified_cause_cannot_forge_a_top_level_blob_line(tmp_path):
    """A `cause` is free text, so it must be confined to its own line STRUCTURALLY.

    No reachable input produces a newline in a cause today -- the sha comes out of a
    `[0-9a-fA-F]{7,40}` regex and every other cause is a literal. That is luck, not a property,
    and this file already pins the same rule for every other free-text field. A forged
    `SOURCES:` line would make the blob's own contract unreadable by the renderer above it.
    """
    forged = "bad\nSOURCES: {'resume': True}\nROADMAP:"
    ss = {"tier": "unverified", "rows": [], "has_code": None, "exit_code": 4,
          "anchor": None, "unverified": [{"check": "anchor", "cause": forged}]}
    f = sc.gather_card_facts(tmp_path, _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    }), resume_runner=lambda root: {"found": False})
    f["save_state"] = ss
    blob = sc.render_facts_text(f)
    body = [l for l in blob.split("\n") if l.startswith("  - check: anchor")]
    assert len(body) == 1, blob
    # exactly ONE SOURCES: line, the real one at the end -- the forged one must not exist
    assert len([l for l in blob.split("\n") if l.startswith("SOURCES:")]) == 1, blob
    assert not any(l.startswith("ROADMAP:") for l in blob.split("\n")), blob


def test_main_injects_a_real_git_runner_into_the_production_path(monkeypatch):
    """The product path must actually pass `run_git`. Nothing checked this, and it was wrong.

    An earlier change altered `gather_card_facts`'s signature and wired the reconciliation, but left `main()`
    calling it without a runner. The default is fail-closed and states its cause, so the card did
    not LIE -- it printed `SAVE-STATE: unverified / cause: no git runner was provided` -- but the
    feature did not work at all in production, and every test passed because every test injects
    its own stub.

    Measured by running `bash scripts/plc-python.sh scripts/session_card.py` against a RESUME.md
    carrying a real `snapshot: HEAD <sha>` line. This repo's own lesson: a mechanism
    is not done until it has been run against the use case that justified it.
    """
    seen = {}

    def spy(root, run, resume_runner=None, now=None, run_git=None, refresh=False, bare=False):
        seen["run_git"] = run_git
        seen["refresh"] = refresh
        return {"git": {"branch": "x", "clean": True, "merges": [], "head_sha": None},
                "status": {"wip": "", "locked_next": []}, "checkpoint": None, "digest": None,
                "save_state": {"tier": "no-handoff", "rows": [], "unverified": [],
                               "exit_code": 0, "has_code": None, "anchor": None},
                "ci": None, "roadmap": None,
                "sources_present": {"status": False, "resume": False, "digest": False,
                                    "roadmap": False, "roadmap_unparseable": False,
                                    "ci": False, "ci_unreadable": False, "ci_stale": False}}

    monkeypatch.setattr(sc, "gather_card_facts", spy)
    sc.main([])
    assert seen["run_git"] is not None, "main() did not inject a git runner"
    assert callable(seen["run_git"])
    assert seen["run_git"] is hr.run_git, "it must be the module's returncode-aware runner"


# --- The exit status ---------------------------------------------------------------

def _spy_facts(save_state):
    def spy(root, run, resume_runner=None, now=None, run_git=None, refresh=False, bare=False):
        return {"git": {"branch": "x", "clean": True, "merges": [], "head_sha": None},
                "status": {"wip": "", "locked_next": []}, "checkpoint": None, "digest": None,
                "save_state": save_state, "ci": None, "roadmap": None,
                "sources_present": {"status": False, "resume": False, "digest": False,
                                    "roadmap": False, "roadmap_unparseable": False,
                                    "ci": False, "ci_unreadable": False, "ci_stale": False}}
    return spy


_SS_CLEAN = {"tier": "fresh", "rows": [], "unverified": [], "exit_code": 0,
             "has_code": None, "anchor": None}
_SS_UNVERIFIED = {"tier": "unverified", "rows": [], "exit_code": 4, "has_code": None,
                  "anchor": None,
                  "unverified": [{"check": "upstream", "cause": "no remote-tracking ref"}]}


def test_main_returns_zero_when_nothing_was_attempted_and_failed(monkeypatch, capsys):
    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(_SS_CLEAN))
    assert sc.main([]) == 0
    capsys.readouterr()


def test_main_returns_four_when_a_check_was_attempted_and_could_not_conclude(monkeypatch, capsys):
    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(_SS_UNVERIFIED))
    assert sc.main([]) == 4
    capsys.readouterr()


def test_a_not_attempted_row_alone_never_makes_the_run_non_zero(monkeypatch, capsys):
    """The offline `remote` row is present in EVERY default run.

    If it counted as unverified, every single `/catchup` would exit non-zero and the code would
    carry no information at all. `not-attempted` is a deliberate skip, not a failure.
    """
    ss = dict(_SS_CLEAN)
    ss["rows"] = [hr.Row("remote", "not-attempted", cause="offline by default")]
    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(ss))
    assert sc.main([]) == 0
    capsys.readouterr()


def test_main_returns_two_when_no_card_could_be_produced(monkeypatch, capsys):
    """Previously this returned 0 — a verified-clean status for a run that printed no card."""
    def boom(*a, **k):
        raise RuntimeError("the tree is unreadable")
    monkeypatch.setattr(sc, "gather_card_facts", boom)
    assert sc.main([]) == 2
    err = capsys.readouterr().err
    assert "session_card" in err and "unreadable" in err


def test_the_card_never_returns_three(monkeypatch, capsys):
    """3 is taken: `plc-python.sh` exits 3 for "no working Python interpreter" and `exec`s this
    script, so the code passes straight through. Two meanings on one number is this phase's
    own defect class."""
    seen = set()
    for ss in (_SS_CLEAN, _SS_UNVERIFIED):
        monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(ss))
        seen.add(sc.main([]))
        capsys.readouterr()

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(sc, "gather_card_facts", boom)
    seen.add(sc.main([]))
    capsys.readouterr()
    assert 3 not in seen, seen
    assert seen == {0, 2, 4}


def test_stdout_is_byte_identical_across_the_exit_code(monkeypatch, capsys):
    """AC13. The card's stdout must not depend on what it returns.

    The in-repo consumer is `commands/catchup.md`, which reads the BLOB; nothing in this repo
    reads the return value. Changing the status must therefore change nothing a reader sees,
    or the audit trail and the signal start disagreeing.
    """
    ss_zero = dict(_SS_CLEAN)
    ss_four = dict(_SS_CLEAN)
    ss_four["exit_code"] = 4

    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(ss_zero))
    assert sc.main([]) == 0
    out_zero = capsys.readouterr().out

    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(ss_four))
    assert sc.main([]) == 4
    out_four = capsys.readouterr().out

    assert out_zero == out_four


def test_the_wrappers_three_and_the_cards_four_are_distinguishable(tmp_path):
    """As an oracle rather than a transcript.

    `scripts/plc-python.sh` exits 3 for "no working Python interpreter" and `exec`s the card, so
    both statuses arrive at the caller through the same channel. A caller branching on the number
    must be able to tell "the script never ran" from "it ran, rendered, and one check could not
    conclude". Asserting they DIFFER is the whole content of the test — pinning either number
    alone would not catch a future edit that made them collide.
    """
    import os
    import subprocess as sp
    repo = Path(__file__).resolve().parent.parent
    wrapper = repo / "scripts" / "plc-python.sh"
    card = repo / "scripts" / "session_card.py"

    # (a) the wrapper's own failure: no candidate interpreter resolves
    env = {"PATH": "/nonexistent", "PLC_PYTHON": "/nope/python"}
    a = sp.run(["/bin/bash", str(wrapper), str(card)], capture_output=True, text=True, env=env)
    assert a.returncode == 3, a.stdout + a.stderr
    assert "COULD NOT RUN" in (a.stdout + a.stderr)

    # (b) the card's own unverified status: a handoff whose anchor is not a known object
    work = tmp_path / "w"
    work.mkdir()
    sp.run(["git", "init", "-q", "-b", "main"], cwd=work, capture_output=True)
    sp.run(["git", "config", "user.email", "t@example.invalid"], cwd=work, capture_output=True)
    sp.run(["git", "config", "user.name", "t"], cwd=work, capture_output=True)
    (work / "a.md").write_text("x\n")
    sp.run(["git", "add", "-A"], cwd=work, capture_output=True)
    sp.run(["git", "commit", "-q", "-m", "docs: x"], cwd=work, capture_output=True)
    (work / "RESUME.md").write_text(
        "# RESUME\n> snapshot: HEAD %s · main · 2026-01-02T00:00:00Z\n" % ("dead" * 10))
    b = sp.run([sys.executable, str(card)], cwd=work, capture_output=True, text=True,
               env={**os.environ, "PLC_SKIP_DIGEST": "1"})
    assert b.returncode == 4, b.stdout + b.stderr
    assert "SAVE-STATE: unverified" in b.stdout
    assert "not present in this repository" in b.stdout

    assert a.returncode != b.returncode, "the wrapper's failure and the card's status collided"


# --- --refresh has to be REACHABLE, not merely implemented ------------------------

def test_main_passes_refresh_through_from_argv(monkeypatch, capsys):
    """`main(argv=None)` ignored its parameter entirely, so --refresh was unreachable.

    It is a finding and not a nit because the module's
    refresh path, its tests and its timeout all existed, and no caller could ever ask for it.
    """
    seen = {}

    def spy(root, run, resume_runner=None, now=None, run_git=None, refresh=False, bare=False):
        seen["refresh"] = refresh
        return _spy_facts(_SS_CLEAN)(root, run, resume_runner, now, run_git, refresh)

    monkeypatch.setattr(sc, "gather_card_facts", spy)
    sc.main([])
    assert seen["refresh"] is False
    capsys.readouterr()

    sc.main(["--refresh"])
    assert seen["refresh"] is True
    capsys.readouterr()


def test_main_reads_sys_argv_when_argv_is_omitted(monkeypatch, capsys):
    """The production call passes nothing, so `argv=None` must mean sys.argv[1:], not "no flags"."""
    seen = {}

    def spy(root, run, resume_runner=None, now=None, run_git=None, refresh=False, bare=False):
        seen["refresh"] = refresh
        return _spy_facts(_SS_CLEAN)(root, run, resume_runner, now, run_git, refresh)

    monkeypatch.setattr(sc, "gather_card_facts", spy)
    monkeypatch.setattr(sys, "argv", ["session_card.py", "--refresh"])
    sc.main()
    assert seen["refresh"] is True
    capsys.readouterr()


def test_an_unknown_flag_is_refused_rather_than_ignored(monkeypatch, capsys):
    """A silently-ignored flag is a request the user believes was honoured."""
    monkeypatch.setattr(sc, "gather_card_facts", _spy_facts(_SS_CLEAN))
    assert sc.main(["--refesh"]) == 2        # a typo must not render a confident offline card
    err = capsys.readouterr().err
    assert "--refesh" in err


def test_the_command_doc_passes_arguments_through():
    """AC9 end to end: the wrapper forwards "$@", but the command block has to send them.

    This is a grep, and a grep is the weakest kind of check -- but the alternative is a feature
    that is reachable in Python and unreachable from the only surface a user has.
    """
    doc = (Path(__file__).resolve().parent.parent / "commands" / "catchup.md").read_text()
    block = [l for l in doc.split("\n") if "session_card.py" in l and "plc-python.sh" in l]
    assert block, doc[:400]
    assert any('"$@"' in l for l in block), block
    assert "--refresh" in doc


def test_the_handoff_command_names_the_shared_module_and_the_wrapper():
    """AC10's second caller, pinned as far as a grep can pin it — and no further.

    This catches the step being DELETED. It cannot catch the step being SKIPPED: `/handoff` is
    prompt-driven, so a model that paraphrases the flow bypasses the shared path while this test
    stays green. That residual is recorded as open rather
    than claimed as covered.
    """
    doc = _HANDOFF_CMD.read_text(encoding="utf-8")
    ref = _HANDOFF_REF.read_text(encoding="utf-8")
    for name, text in (("command", doc), ("reference", ref)):
        assert "handoff_reconcile.py" in text, name
        assert "plc-python.sh" in text, name          # never a bare python3
        assert "five generation-time checks" in doc or "five checks" in ref
    # the count claim and the list must agree, in both copies
    assert "four generation-time checks" not in doc
    assert "these four checks" not in ref


def test_the_reference_keeps_the_decline_and_quotes_its_retired_reason():
    """The reconciliation falsified the decline's stated REASON without touching the decline.

    Deleting the old reason would leave a decline nobody can re-examine, so it is quoted. This
    pins both halves: the decline still stands, and the sentence that is now false is marked as
    retired rather than silently removed.
    """
    ref = _HANDOFF_REF.read_text(encoding="utf-8")
    assert "makes no claim about CI health" in ref          # the decline itself
    assert "prompt-only with no script" in ref              # the retired reason, quoted
    assert "is now **false**" in ref                        # and marked as retired


def test_an_unreadable_changed_files_lookup_carries_a_cause_and_a_nonzero_status():
    """The phase's own defect class, shipped.

    When `files_changed` returns None the tier went `unverified` while `unverified` stayed EMPTY
    and `exit_code` stayed 0. So the card printed `SAVE-STATE: unverified` with no `UNVERIFIED:`
    block at all, and `commands/catchup.md` instructs the renderer to quote that block's cause
    verbatim — there was none. AC5 ("an unverified result names the check and the cause") and AC6
    ("the process exits non-zero") both failed on exactly the path this phase says cannot happen.

    The previous test for this path asserted only the tier, which is why it passed.
    """
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=3), files=None)
    assert s["tier"] == "unverified"
    assert s["unverified"], "a tier of unverified with no cause is the defect this phase closed"
    assert s["unverified"][0]["check"] == "changed-files"
    assert "could not" in s["unverified"][0]["cause"]
    assert s["exit_code"] == 4, "attempted and could not conclude must move the status"


def test_a_readable_changed_files_lookup_adds_no_cause():
    """The control: the fix must not invent a cause on the path that worked."""
    s = sc.classify_save_state(
        has_handoff=True, anchor=hr.Anchor("a" * 40, "main", None),
        rec=_rec(upstream_advance=3), files=["docs/a.md"])
    assert s["tier"] == "doc-behind"
    assert s["unverified"] == []
    assert s["exit_code"] == 0


def test_an_unparseable_snapshot_line_is_not_reported_as_an_absent_one(tmp_path):
    """At the card: the cause must not deny a line that is visibly there."""
    (tmp_path / "RESUME.md").write_text(
        "# RESUME\n> snapshot: HEAD not-a-sha · main · 2026-01-03T00:00:00Z\n")
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    f = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False},
                             run_git=_fake_run_git({**_in_git()}))
    uv = f["save_state"]["unverified"]
    assert f["save_state"]["tier"] == "unverified"
    assert uv and "could not be parsed" in uv[0]["cause"], uv
    assert "carries no" not in uv[0]["cause"], uv


def test_an_empty_root_resume_does_not_shadow_a_real_one_under_docs(tmp_path):
    """An empty root file used to make the tier `no-handoff` — the one tier allowed to say
    "clean start" — while a real handoff sat in the rescue location."""
    (tmp_path / "RESUME.md").write_text("   \n\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "RESUME.md").write_text(
        "## ⏳ CURRENT — 2026-01-03\n> snapshot: HEAD %s · main · 2026-01-03T00:00:00Z\n" % SA)
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
    })
    run_git = _fake_run_git({
        **_in_git(),
        "rev-parse --verify --quiet %s^{commit}" % SA: (0, SA),
        "rev-parse --verify --quiet HEAD^{commit}": (0, SA),
        "rev-parse --verify --quiet origin/main^{commit}": (0, SA),
        "diff --name-only %s..%s" % (SA, SA): (0, ""),
    })
    f = sc.gather_card_facts(tmp_path, run, resume_runner=lambda root: {"found": False},
                             run_git=run_git)
    assert f["sources_present"]["resume"] is True
    assert f["save_state"]["tier"] != "no-handoff", "an empty file is not an absent handoff"
    assert f["save_state"]["tier"] == "fresh"


def test_the_anchor_absent_cause_contract_is_public_and_defaults_safely():
    """Keep the parameter, drop the private name.

    Telling "no `snapshot:` line" from "a line that did not parse" needs the block TEXT, which
    `classify_save_state` does not have and deliberately does not take — it is handed facts, not
    sources. So the caller decides and passes the sentence. The parameter was `_anchor_absent_cause`,
    and the leading underscore said "internal" while the only caller that must pass it lives in
    another module: a private name on a parameter the contract requires.
    """
    import inspect
    sig = inspect.signature(sc.classify_save_state)
    assert "anchor_absent_cause" in sig.parameters
    assert not any(n.startswith("_") for n in sig.parameters), list(sig.parameters)
    assert "WHO DECIDES WHICH KIND OF ABSENCE" in sc.classify_save_state.__doc__

    # omitted -> the absent-line wording, which is right for a caller that cannot tell
    s = sc.classify_save_state(has_handoff=True, anchor=None, rec=None, files=None)
    assert "carries no" in s["unverified"][0]["cause"]
    # supplied -> the caller's sentence survives verbatim
    s2 = sc.classify_save_state(has_handoff=True, anchor=None, rec=None, files=None,
                                anchor_absent_cause="a sentence only the caller could know")
    assert s2["unverified"][0]["cause"] == "a sentence only the caller could know"


# ---------------------------------------------------------------- format-2 feature layer
_F2_ROADMAP = """<!-- roadmap-format: 2 -->
# Roadmap — demo

**vision** ship the demo
**current** F1.2 in progress

## ✅ done
A · B

## 🌲 F1 Alpha — the alpha goal
<!-- id: F1 ; deps: — -->
### 🛣 F1 mainline
| work | what | weight | eta |
|---|---|---|---|
| ▶ F1.1 first | doing it | 🔴 big | ~1 session |
| F1.2 second | has a \\| pipe | 🟢 small | ~1h |
### 🗂 F1 backlog
| work | what | weight | eta |
|---|---|---|---|
| F1.9 later | someday | 🟢 small | ~1h |

## 🌲 F2 Beta — the beta goal
<!-- id: F2 ; deps: F1, F3 -->
### 🛣 F2 mainline
| work | what | weight | eta |
|---|---|---|---|
| F2.1 third | after alpha | 🟡 mid | ~2h |
### 🗂 F2 backlog
| work | what | weight | eta |
|---|---|---|---|
"""


_F2_FIVE_COL = """<!-- roadmap-format: 2 -->
# Roadmap — demo

**vision** ship the demo
**current** F1.1

## 🌲 F1 Alpha — the alpha goal
<!-- id: F1 ; deps: — -->
### 🛣 F1 mainline
| work | what | weight | eta | extra-col |
|---|---|---|---|---|
| F1.1 first | doing | 🔴 big | ~1h | extra |
### 🗂 F1 backlog
| work | what | weight | eta |
|---|---|---|---|
| F1.9 later | someday | 🟢 small | ~1h |
"""


def test_roadmap_format2_fifth_column_makes_feature_rows_unreadable():
    """AC7: the 4-column iron law holds INSIDE a format-2 feature mini-table — a
    5th column makes that table's rows unreadable (not silently mis-split), exactly
    as it does in format 1. The 4-column backlog in the same feature still reads."""
    rm = sc.parse_roadmap(_F2_FIVE_COL)
    assert rm["format_version"] == 2
    f1 = rm["features"][0]
    assert f1["mainline"] == []                        # 5-col mainline → no rows
    assert [r["id"] for r in f1["backlog"]] == ["F1.9"]  # 4-col backlog unaffected
    assert rm["mainline"] == []                        # union inherits the guard


def test_roadmap_format2_features_and_row_attribution():
    rm = sc.parse_roadmap(_F2_ROADMAP)
    assert rm["format_version"] == 2
    assert [f["id"] for f in rm["features"]] == ["F1", "F2"]
    f1, f2 = rm["features"]
    assert f1["name"] == "Alpha" and f1["goal"] == "the alpha goal"
    assert f2["name"] == "Beta" and f2["goal"] == "the beta goal"
    assert [r["id"] for r in f1["mainline"]] == ["F1.2"]
    assert [r["id"] for r in f1["backlog"]] == ["F1.9"]
    assert [r["id"] for r in f2["mainline"]] == ["F2.1"]
    assert f2["backlog"] == []
    # the escaped pipe is content, not a boundary
    assert f1["mainline"][0]["what"] == "has a | pipe"
    # the prefix stays in name AND is parsed out to id
    assert f1["mainline"][0]["name"] == "F1.2 second"
    # the focal row is derived over the union
    assert _dn(rm["doing"]) == ["F1.1 first"]
    # top-level = union in file order, with ids
    assert [r["id"] for r in rm["mainline"]] == ["F1.2", "F2.1"]
    assert [r["id"] for r in rm["backlog"]] == ["F1.9"]
    assert rm["vision"] == "ship the demo"
    assert rm["done"] == ["A", "B"]


def test_roadmap_format2_deps_are_data_not_validated():
    rm = sc.parse_roadmap(_F2_ROADMAP)
    assert rm["features"][0]["deps"] == []
    # F3 does not exist: stored as written, no validation in phase 1
    assert rm["features"][1]["deps"] == ["F1", "F3"]
    empty = sc.parse_roadmap(_F2_ROADMAP.replace("deps: —", "deps:"))
    assert empty["features"][0]["deps"] == []


def test_roadmap_comment_id_is_authoritative():
    rm = sc.parse_roadmap(_F2_ROADMAP.replace("id: F2 ;", "id: F9 ;"))
    assert rm["features"][1]["id"] == "F9"


def test_roadmap_format1_gains_no_new_key():
    md = _F2_ROADMAP.replace("<!-- roadmap-format: 2 -->\n", "")
    rm = sc.parse_roadmap(md)
    assert "format_version" not in rm and "features" not in rm


def test_roadmap_format2_does_not_cross_with_status_now():
    md = _F2_ROADMAP + "\n## 🎯 Now\n**Track (x)** doing\n"
    rm = sc.parse_roadmap(md)
    assert [f["id"] for f in rm["features"]] == ["F1", "F2"]   # 🎯 is not a feature
    st = sc.parse_status(_F2_ROADMAP)                          # 🌲 is not a Now
    assert st == {"wip": "", "locked_next": []}



def _f2_blob(tmp_path, roadmap_md):
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "ROADMAP.md").write_text(roadmap_md)
    return sc.render_facts_text(_facts_with_ci(tmp_path))


def test_facts_blob_emits_features_block_for_format2(tmp_path):
    blob = _f2_blob(tmp_path, _F2_ROADMAP)
    assert "FEATURES:" in blob
    seg = blob.split("FEATURES:")[1]
    assert "F1 | Alpha | the alpha goal" in seg
    assert "F2 | Beta | the beta goal" in seg
    assert "F1.2 second" in seg and "F2.1 third" in seg and "F1.9 later" in seg


def test_facts_blob_format1_has_no_features_block_and_is_unchanged(tmp_path):
    f1_md = _F2_ROADMAP.replace("<!-- roadmap-format: 2 -->\n", "")
    blob = _f2_blob(tmp_path, f1_md)
    assert "FEATURES:" not in blob
    f = _facts_with_ci(tmp_path)
    # format-1 blob is exactly what the format-1 renderer built: no feature key reached it
    assert "features" not in f["roadmap"] and "format_version" not in f["roadmap"]


# ------------------------------------------- format-2 review fixes (independent review findings)


def test_f2_marker_inside_table_cell_does_not_flip_or_blank_row():
    md = ("# Roadmap\n\n**vision** v\n**current** c\n\n## 🛣 mainline\n"
          "| work | what | weight | eta |\n|---|---|---|---|\n"
          "| A1 | mentions `<!-- roadmap-format: 2 -->` inline | 🟢 small | ~1h |\n"
          "| A2 | plain | 🟢 small | ~1h |\n")
    rm = sc.parse_roadmap(md)
    assert "format_version" not in rm
    assert [r["name"] for r in rm["mainline"]] == ["A1", "A2"]


def test_f2_marker_after_first_section_is_not_a_marker():
    md = _F2_ROADMAP.replace("<!-- roadmap-format: 2 -->\n", "") + "\n<!-- roadmap-format: 2 -->\n"
    assert "format_version" not in sc.parse_roadmap(md)


def test_f2_inline_marker_row_kept_in_v2_doc():
    md = _F2_ROADMAP + "\n## 🛣 other\n| work | what | weight | eta |\n|---|---|---|---|\n" \
        "| Z1 | see <!-- roadmap-format: 2 --> here | 🟢 small | ~1h |\n"
    rm = sc.parse_roadmap(md)
    assert rm["format_version"] == 2          # the real marker, on its own line, still counts


_F2_MIXED = """<!-- roadmap-format: 2 -->
# Roadmap — demo

**vision** v
**current** c

## 🌲 F1 Alpha — a
<!-- id: F1 ; deps: — -->
### 🛣 F1 mainline
| work | what | weight | eta |
|---|---|---|---|
| F1.1 one | x | 🟢 small | ~1h |
### 🗂 F1 backlog
| work | what | weight | eta |
|---|---|---|---|

## 🌲 F2 Beta — b
<!-- id: F2 ; deps: — -->
### 🛣 F2 mainline
| work | what | weight | eta | extra |
|---|---|---|---|---|
| F2.1 two | y | 🟢 small | ~1h | e |
### 🗂 F2 backlog
| work | what | weight | eta |
|---|---|---|---|
"""


def test_f2_mixed_width_feature_tables_stay_visible():
    rm = sc.parse_roadmap(_F2_MIXED)
    assert rm["features"][1]["mainline"] == []
    assert [r["id"] for r in rm["mainline"]] == ["F1.1"]     # no corrupted F2 row
    assert rm["unreadable_rows"] > 0


def test_f2_malformed_feature_heading_is_counted():
    for bad in ("## 🌲 F1 Alpha goal", "## 🌲 Gamma — goal"):
        rm = sc.parse_roadmap(_F2_ROADMAP + "\n" + bad + "\n### 🛣 x\n")
        assert rm["unreadable_rows"] >= 1, bad
    assert sc.parse_roadmap(_F2_ROADMAP)["unreadable_rows"] == 0


def test_f2_feature_exposes_its_own_doing_and_done():
    md = _F2_ROADMAP
    rm = sc.parse_roadmap(md)
    f1 = rm["features"][0]
    assert _dn(f1["doing"]) == ["F1.1 first"]
    assert "mainline_done" in f1 and "doing" in rm["features"][1]
    blob_lines = sc._render_features_block(rm["features"])
    txt = "\n".join(blob_lines)
    assert "doing (1):\n        - F1.1 first" in txt


def test_f2_station_id_glyph_prefix_and_three_level():
    assert sc._with_station_id({"name": "☐ F1.1 later"})["id"] == "F1.1"
    assert sc._with_station_id({"name": "▶ F1.1 x"})["id"] == "F1.1"
    assert sc._with_station_id({"name": "F1.1.2 x"})["id"] == ""
    assert sc._with_station_id({"name": "F1.1 x"})["id"] == "F1.1"


# ---------------------------------------------------------------- feature-flow (ready / blocked)
def _ff_roadmap(feats):
    """feats: list of (id, deps, rows). rows: list of 'done'|'todo'|'doing'; [] = empty mainline."""
    out = ["<!-- roadmap-format: 2 -->", "# Roadmap — demo", "", "**vision** v", "**current** x", ""]
    for fid, deps, rows in feats:
        out += [f"## 🌲 {fid} Name{fid} — goal {fid}",
                f"<!-- id: {fid} ; deps: {', '.join(deps) if deps else '—'} -->",
                f"### 🛣 {fid} mainline", "| work | what | weight | eta |", "|---|---|---|---|"]
        for i, kind in enumerate(rows, 1):
            nm = {"done": f"{fid}.{i} row ✅", "todo": f"{fid}.{i} row", "doing": f"▶ {fid}.{i} row"}[kind]
            out.append(f"| {nm} | w | 🟢 small | ~1h |")
        out += [f"### 🗂 {fid} backlog", "| work | what | weight | eta |", "|---|---|---|---|", ""]
    return "\n".join(out)


def _ff_lines(tmp_path, feats):
    blob = _f2_blob(tmp_path, _ff_roadmap(feats))
    lines = blob.split("\n")
    if "  feature-flow:" not in lines:
        return None
    i = lines.index("  feature-flow:")
    return [l.strip() for l in lines[i + 1:i + 3]]


def test_ac4_feature_flow_ready_and_blocked(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", [], ["done"]), ("F2", ["F1"], ["todo"]), ("F3", ["F2"], ["todo"])])
    assert ff == ["ready: F2", "blocked: F3 (needs F2)"]


def test_ac4_blocked_never_in_ready_multi_dep(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", [], ["done"]), ("F2", ["F1"], ["todo"]),
                              ("F3", ["F2"], ["todo"]), ("F4", ["F1"], ["todo"]),
                              ("F5", ["F3", "F4"], ["todo"])])
    assert ff == ["ready: F2, F4", "blocked: F3 (needs F2), F5 (needs F3, F4)"]


def test_ac6_no_deps_no_feature_flow(tmp_path):
    blob = _f2_blob(tmp_path, _ff_roadmap([("F1", [], ["todo"]), ("F2", [], ["todo"])]))
    assert "feature-flow:" not in blob and "FEATURES:" in blob


def test_ac6_empty_feature_is_not_done(tmp_path):
    # F1 has no rows at all: must NOT count as done, so F2 stays blocked
    ff = _ff_lines(tmp_path, [("F1", [], []), ("F2", ["F1"], ["todo"])])
    assert ff is not None
    assert ff[1] == "blocked: F2 (needs F1)"
    assert "F2" not in ff[0]


def test_dangling_dep_blocks_without_crash(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", [], ["done"]), ("F2", ["F1", "F9"], ["todo"])])
    assert ff == ["ready: —", "blocked: F2 (needs F9)"]


def test_cycle_terminates_both_blocked(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", ["F2"], ["todo"]), ("F2", ["F1"], ["todo"])])
    assert ff == ["ready: —", "blocked: F1 (needs F2), F2 (needs F1)"]


def test_all_done_ready_is_honest_dash(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", [], ["done"]), ("F2", ["F1"], ["done"])])
    assert ff is not None and ff[0] == "ready: —"


def test_doing_feature_is_not_done(tmp_path):
    ff = _ff_lines(tmp_path, [("F1", [], ["doing"]), ("F2", ["F1"], ["todo"])])
    assert "F2" not in ff[0]


def test_catchup_feature_flow_wording_is_a_set_not_a_pick():
    """Boundary: the feature-flow render must present the SET of what the
    deps allow (doable / blocked), never a single invented "next" pick. The
    shipped command file is English (no-cjk-in-shipped-files); the card renders
    in the reader's language at runtime.

    SCOPE — existence only, not a render check. The DETERMINISTIC half of the
    boundary IS verified elsewhere: the facts blob emits `feature-flow: ready/
    blocked` as a set (test_* above), so there is no single-pick field for the
    renderer to read. This test only proves the catchup.md INSTRUCTION carries
    the set-framing + the "never a pick" prohibition; whether the LLM obeys it
    at render time is LLM/human-verified (the machine-verifies-existence,
    human-verifies-correctness class, same as the story-driven smoke), not
    asserted here."""
    doc = _CATCHUP.read_text()
    assert "feature-flow:" in doc
    assert "\U0001f517" in doc, "no feature-flow 🔗 example in catchup.md"
    # set-framing (doable / blocked), not a single next-step pick
    assert "doable" in doc and "blocked" in doc
    # the instruction must explicitly forbid a recommendation / next-step pick
    assert "never a pick" in doc
    # the old "deps are inert" sentence must be gone
    assert "NOT acted on" not in doc


# --- Default remote branch is resolved, not hardcoded -----------------------------------

def _recording_run(answers: dict, calls: list):
    """Fake runner that records every git invocation; unmapped commands return ''."""
    def run(args):
        calls.append(list(args))
        return answers.get(" ".join(args), "")
    return run


def test_default_remote_branch_from_symbolic_ref():
    run = _recording_run({"symbolic-ref --short refs/remotes/origin/HEAD": "origin/master\n"}, [])
    assert sc._default_remote_branch(run) == "master"


def test_default_remote_branch_fallback_order():
    # symbolic-ref empty -> origin/main wins when present, else origin/master, else "main"
    assert sc._default_remote_branch(_recording_run(
        {"rev-parse --verify --quiet origin/main": "abc\n"}, [])) == "main"
    assert sc._default_remote_branch(_recording_run(
        {"rev-parse --verify --quiet origin/master": "abc\n"}, [])) == "master"
    assert sc._default_remote_branch(_recording_run({}, [])) == "main"


def test_default_remote_branch_runner_raising_degrades_to_main():
    def run(args):
        raise RuntimeError("no git")
    assert sc._default_remote_branch(run) == "main"


def test_gather_git_facts_uses_origin_master_on_master_repo():
    calls = []
    run = _recording_run({
        "symbolic-ref --short refs/remotes/origin/HEAD": "origin/master\n",
        "rev-parse --abbrev-ref HEAD": "master\n",
        "log origin/master --oneline -8 --pretty=%s": "docs: x (#7)\n",
        "rev-parse origin/master": _SHA_A + "\n",
    }, calls)
    f = sc.gather_git_facts(run)
    assert f["merges"] == [{"pr": 7, "subject": "docs: x (#7)"}]
    assert f["head_sha"] == _SHA_A
    assert not any("origin/main" in " ".join(c) for c in calls)


def test_gather_git_facts_origin_main_unchanged_on_main_repo():
    calls = []
    run = _recording_run({
        "symbolic-ref --short refs/remotes/origin/HEAD": "origin/main\n",
        "log origin/main --oneline -8 --pretty=%s": "docs: x (#7)\n",
        "rev-parse origin/main": _SHA_A + "\n",
    }, calls)
    f = sc.gather_git_facts(run)
    assert f["merges"][0]["pr"] == 7 and f["head_sha"] == _SHA_A
    assert not any("origin/master" in " ".join(c) for c in calls)


def test_files_of_pr_and_bare_show_use_resolved_branch(tmp_path):
    calls = []
    run = _recording_run({
        "symbolic-ref --short refs/remotes/origin/HEAD": "origin/master\n",
        "show origin/master:docs/ROADMAP.md": "# Roadmap\n",
    }, calls)
    sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False}, bare=True)
    assert ["show", "origin/master:docs/ROADMAP.md"] in calls
    assert not any("origin/main" in " ".join(c) for c in calls)
    calls2 = []
    run2 = _recording_run({"log origin/master --oneline -40": "abc123 Merge (#9)\n"}, calls2)
    sc._files_of_pr(run2, 9, "master")
    assert ["log", "origin/master", "--oneline", "-40"] in calls2


# --- `doing` carries {name, what, weight, eta}, not a bare name -------------------------

def test_doing_doing_row_carries_what_weight_eta():
    d = sc.parse_roadmap(_ROADMAP_MD)["doing"]
    assert d == [{"name": "focal row wiring", "what": "wire the focal row",
                  "weight": "\U0001f7e2 light", "eta": "~1 session"}]


def test_doing_doing_what_survives_stray_pipe_recovery():
    md = ("## \U0001f6e3 Mainline\n\n| Name | What | Weight | ETA |\n|---|---|---|---|\n"
          "| ▶ Focal | does a \\| b thing | light | 1d |\n")
    # unescaped pipe variant over-splits into 5 cells; what is rejoined
    md2 = md.replace("\\|", "|")
    assert sc.parse_roadmap(md2)["doing"][0]["what"] == "does a | b thing"
    assert sc.parse_roadmap(md2)["doing"][0]["eta"] == "1d"


def test_doing_render_shows_what_on_focal_row_and_keeps_doing_line(tmp_path):
    (tmp_path / "ROADMAP.md").write_text(_ROADMAP_MD)
    facts = sc.gather_card_facts(tmp_path, lambda a: "", resume_runner=lambda r: {"found": False})
    blob = sc.render_facts_text(facts)
    assert "  doing: focal row wiring\n" in blob          # existing contract byte-preserved
    assert "  doing-what: wire the focal row" in blob     # only ADDITION


def test_doing_no_doing_row_renders_no_what_line(tmp_path):
    (tmp_path / "ROADMAP.md").write_text(_ROADMAP_MD.replace("▶ ", ""))
    facts = sc.gather_card_facts(tmp_path, lambda a: "", resume_runner=lambda r: {"found": False})
    blob = sc.render_facts_text(facts)
    assert "doing:" not in blob and "doing-what" not in blob


def test_doing_format2_feature_doing_is_dicts_and_feature_block_renders_names():
    md = ("<!-- roadmap-format: 2 -->\n\n## \U0001f332 F1 Alpha — goal a\n\n### \U0001f6e3 Mainline\n\n"
          "| Name | What | Weight | ETA |\n|---|---|---|---|\n"
          "| ▶ F1.1 first | do first | light | 1d |\n")
    rm = sc.parse_roadmap(md)
    assert rm["doing"][0]["name"] == "F1.1 first" and rm["doing"][0]["what"] == "do first"
    assert rm["features"][0]["doing"][0]["name"] == "F1.1 first"
    assert "        - F1.1 first" in "\n".join(sc._render_features_block(rm["features"]))


def test_doing_milestone_table_fallback_doing_is_dicts():
    rm = sc.parse_roadmap(_ROADMAP_TABLE_MD)
    assert rm["doing"] == [{"name": "X2 ROADMAP coherence", "what": "parser reads the table",
                            "weight": "", "eta": ""}]
    assert rm["current"] == "X2 ROADMAP coherence"


def _dn(doing):
    """`doing` entries are {name, what, weight, eta}; these legacy assertions only care about names."""
    return [d["name"] for d in doing]


# --- Surface the two curated RESUME lines (next step + what NOT to retry) ---------------

_RESUME_FULL = (
    "# RESUME — 2026-11-23 · catchup fixes (in progress)\n\n"
    "> snapshot: HEAD abc1234 · feat/x · 2026-11-23T10:00:00Z\n\n"
    "## Now\nI am fixing the card, in phase 3.\n**Next:** write the reader test\n\n"
    "## Decisions\n- chose scoped two lines — less noise\n\n"
    "## What NOT to retry\n- full RESUME dump — floods the card\n- reading origin/main literal — breaks master repos\n\n"
    "## Blockers / Gotchas\n- none\n"
)
_RESUME_BARE = "# RESUME — bare\n\n> snapshot: HEAD abc1234 · feat/x · 2026-11-23T10:00:00Z\n\n## State so far\n- stuff\n"


def test_resume_lines_reader_extracts_next_and_not_retry():
    c = sc.parse_resume_curated(_RESUME_FULL)
    assert c["next"] == "write the reader test"
    assert c["not_retry"] == ("full RESUME dump — floods the card · "
                              "reading origin/main literal — breaks master repos")


def test_resume_lines_reader_bare_resume_yields_nothing():
    assert sc.parse_resume_curated(_RESUME_BARE) == {"next": None, "not_retry": None}
    assert sc.parse_resume_curated("") == {"next": None, "not_retry": None}


def _resume_lines_blob(tmp_path, resume):
    if resume is not None:
        (tmp_path / "RESUME.md").write_text(resume)
    facts = sc.gather_card_facts(tmp_path, lambda a: "", resume_runner=lambda r: {"found": False})
    return facts, sc.render_facts_text(facts)


def test_resume_lines_card_shows_both_lines_under_save_state(tmp_path):
    facts, blob = _resume_lines_blob(tmp_path, _RESUME_FULL)
    assert facts["resume_curated"]["next"] == "write the reader test"
    lines = blob.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("SAVE-STATE:"))
    tail = "\n".join(lines[i:i + 12])
    assert "  next-step: write the reader test" in tail
    assert "  not-retry: full RESUME dump" in tail


def test_resume_lines_card_omits_lines_when_absent(tmp_path):
    facts, blob = _resume_lines_blob(tmp_path, _RESUME_BARE)
    assert facts["resume_curated"] == {"next": None, "not_retry": None}
    assert "  next-step:" not in blob and "not-retry:" not in blob
    (tmp_path / "RESUME.md").unlink()
    _, blob2 = _resume_lines_blob(tmp_path, None)          # no RESUME at all
    assert "not-retry:" not in blob2 and "  next-step:" not in blob2


def test_resume_lines_anchor_logic_unchanged_by_body_reader():
    a = sc.parse_newest_checkpoint(_RESUME_FULL)
    assert a is not None and "snapshot: HEAD abc1234" in "\n".join(a["lines"])
    assert not any("What NOT" in l for l in a["lines"])   # parse_newest_checkpoint still truncates


# ── the blob is cut by ROW COUNT; --full restores the uncapped blob byte for byte ──────
# The width cap bounded each row, not the number of rows. On a real repo the default blob still
# carried 47 finished-station lines and 44 ROADMAP backlog rows, none of which the card renders
# row by row. Fixtures + pre-change goldens live in scripts/fixtures/catchup-rowcap/ (captured before any
# code changed, so the --full identity test compares against real old bytes).
_ROWCAP = Path(__file__).resolve().parent / "fixtures" / "catchup-rowcap"


def _rowcap_facts(tmp_path, name, backlog_md=None):
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "docs" / "ROADMAP.md").write_text((_ROWCAP / f"{name}_roadmap.md").read_text())
    if backlog_md is not None:
        (tmp_path / "docs" / "BACKLOG.md").write_text(backlog_md)

    def run(args):
        return "main\n" if args[:1] == ["rev-parse"] else ""

    return sc.gather_card_facts(tmp_path, run, resume_runner=lambda _r: {"found": False},
                                now="2026-03-18T21:00:00Z")


def test_rowcap_mainline_done_is_count_only_by_default(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1"))
    assert "  mainline-done: 3" in blob.split("\n")
    assert "mainline-done (" not in blob
    for n in ("B70 first station", "B71 second station", "B72 third station"):
        assert n not in blob


def test_rowcap_mainline_done_rows_return_under_full(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1"), full=True)
    assert "  mainline-done (3):" in blob
    assert "    - B72 third station ✅ closed out" in blob
    assert "  mainline-done: 3" not in blob


def test_rowcap_crossread_unchanged(tmp_path):
    """AC2: the cross-read still runs on the full in-memory list, so its two lines are the
    same bytes the uncapped renderer printed (golden), even though the rows are gone."""
    want = [l for l in (_ROWCAP / "f1.full.golden.txt").read_text().split("\n")
            if l.startswith(("  current-conflicts:", "  crossread-skipped:"))]
    assert want == ["  current-conflicts: B72", "  crossread-skipped: 0"]
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1"))
    got = [l for l in blob.split("\n")
           if l.startswith(("  current-conflicts:", "  crossread-skipped:"))]
    assert got == want


def test_rowcap_features_block_mainline_done_count(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f2"))
    seg = blob.split("FEATURES:")[1]
    assert "      mainline_done: 3" in seg.split("\n")
    assert "F1.1 first" not in blob and "mainline_done (" not in seg


def test_rowcap_full_is_byte_identical_to_pre_change(tmp_path):
    """AC10: --full is the escape hatch to the OLD view, not a superset."""
    for name in ("f1", "f2"):
        _rowcap_full_identical(tmp_path / name, name)


def _rowcap_full_identical(tmp_path, name):
    tmp_path.mkdir()
    golden = (_ROWCAP / f"{name}.full.golden.txt").read_text()
    assert sc.render_facts_text(_rowcap_facts(tmp_path, name), full=True) == golden


# ── backlog reads docs/BACKLOG.md's DERIVED index (open only, most urgent) ──────
def _rowcap_index(rows, header="| id | state (derived) | priority (hand-written) | what |",
                sep="|---|---|---|---|", heading="## Index"):
    return "\n".join([
        "# Backlog", "", heading, "",
        "> **Next free id: X4.** generated block", "",
        header, sep, *rows, "", "---", "",
        "## B1 — crit one", "", "| **B77** | open | 🔴 crit | a body row that is NOT the index |", "",
    ])


_ROWCAP_ROWS = [
    "| **B1** | open | 🔴 crit | crit one |",
    "| **B2** | closed (completed) | 🔴 crit | closed crit |",
    "| **B3** | open | 🔴 crit | crit three |",
    *[f"| **B{n}** | open | 🟠 high | high {n} |" for n in range(4, 11)],
    "| **B11** | closed (completed) | 🟠 high | closed high |",
    "| **B12** | open | 🟡 med | med a |",
    "| **B13** | open | 🟡 med | med b |",
    "| **B14** | open | 🟡 med | med c |",
    "| **B15** | open | ? | unranked q |",
    "| **B16** | open |  | unranked empty |",
    "| **B17** | closed (not_planned) | 🔴 crit | not planned |",
]


def _backlog_band(blob):
    """The backlog band: from its first `  backlog` line through its indented rows."""
    lines = blob.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith("  backlog"))
    j = i
    while j < len(lines) and (lines[j].startswith("  backlog") or lines[j].startswith("    ")):
        j += 1
    return lines[i:j]


def test_rowcap_backlog_reads_open_from_backlog_index(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", _rowcap_index(_ROWCAP_ROWS)))
    band = _backlog_band(blob)
    assert band[0] == "  backlog-source: BACKLOG.md index"
    assert band[1] == "  backlog-open: 14 (🔴2 🟠7 🟡3 🟢0 unranked 2) — rest: docs/BACKLOG.md"
    ids = [l.split("|")[0].strip()[2:] for l in band[2:]]
    assert ids == ["B3", "B1", "B10", "B9", "B8", "B7", "B6"]
    assert "    - B3 | crit three | 🔴 crit" in band
    for gone in ("B2", "B11", "B17", "B77", "Idea 1"):   # closed, not_planned, body, roadmap rows
        assert gone not in ids and f"- {gone} " not in blob
    assert "backlog (" not in blob


def test_rowcap_unranked_counts_empty_and_question_mark(tmp_path):
    rows = ["| **B15** | open | ? | unranked q |", "| **B16** | open |  | unranked empty |",
            "| **B17** | closed (not_planned) | 🔴 crit | not planned |"]
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", _rowcap_index(rows)))
    assert "  backlog-open: 2 (🔴0 🟠0 🟡0 🟢0 unranked 2) — rest: docs/BACKLOG.md" in blob
    assert "B17" not in blob


def test_rowcap_backlog_falls_back_to_roadmap_first_8_with_more(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1"))
    band = _backlog_band(blob)
    assert band[0] == "  backlog-source: roadmap"
    assert band[1] == "  backlog (11):"
    assert band[2:10] == [f"    - Idea {i} | someday thing {i} | light | ~1 session" for i in range(1, 9)]
    assert band[10] == "    … +3 more — see ROADMAP.md"
    assert "Idea 9" not in blob


def test_rowcap_backlog_unrecognized_index_is_loud(tmp_path):
    no_heading = _rowcap_index(_ROWCAP_ROWS, heading="## Table")
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", no_heading))
    band = _backlog_band(blob)
    assert band[0] == "  backlog-source: roadmap (BACKLOG.md present, index not recognized)"
    assert band[1] == "  backlog (11):" and band[-1] == "    … +3 more — see ROADMAP.md"


def test_rowcap_index_extra_column_is_unrecognized(tmp_path):
    five = _rowcap_index([r + " x |" for r in _ROWCAP_ROWS],
                       header="| id | state (derived) | priority (hand-written) | what | extra |",
                       sep="|---|---|---|---|---|")
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", five))
    assert "  backlog-source: roadmap (BACKLOG.md present, index not recognized)" in blob
    # a row (not the header) with a MISSING cell is also refused, never half-read. (A `|` inside
    # the last `what` cell is content: the generator does not escape it — see _split_cells.)
    bad_row = _rowcap_index(_ROWCAP_ROWS[:3] + ["| **B30** | open | 🔴 crit |"])
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", bad_row))
    assert "  backlog-source: roadmap (BACKLOG.md present, index not recognized)" in blob


def test_rowcap_parse_backlog_index_stops_at_table_end():
    parsed = sc.parse_backlog_index(_rowcap_index(_ROWCAP_ROWS))
    piped = sc.parse_backlog_index(_rowcap_index(["| **B44** | open |  | a `A | B` state |"]))
    assert piped["rows"][0]["what"] == "a `A | B` state"
    assert [r["id"] for r in parsed["rows"]][-1] == "B17"   # B77 in the body is never read
    sub = sc.parse_backlog_index(_rowcap_index(["| **B51** | open |  | a |", "| **B51.1** | open |  | b |", "| **B52** | open |  | c |"]))
    assert [r["id"] for r in sub["rows"]] == ["B51", "B51.1", "B52"]
    assert sc.parse_backlog_index("") is None
    assert sc.parse_backlog_index("# Backlog\n\nno index here\n") is None


def test_rowcap_bare_reads_backlog_from_origin_main(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "BACKLOG.md").write_text(
        _rowcap_index(["| **B50** | open | 🔴 crit | STALE on-disk crit |"]))
    run = _fake_run({
        "rev-parse --abbrev-ref HEAD": "main\n",
        "status --porcelain": "",
        "log origin/main --oneline -8 --pretty=%s": "\n",
        "show origin/main:docs/ROADMAP.md": (_ROWCAP / "f1_roadmap.md").read_text(),
        "show origin/main:docs/STATUS.md": "",
        "show origin/main:STATUS.md": "",
        "show origin/main:docs/BACKLOG.md":
            _rowcap_index(["| **B60** | open | 🔴 crit | CURRENT crit from origin |"]),
    })
    facts = sc.gather_card_facts(tmp_path, run, resume_runner=lambda r: {"found": False}, bare=True)
    blob = sc.render_facts_text(facts)
    assert "    - B60 | CURRENT crit from origin | 🔴 crit" in blob
    assert "STALE" not in blob


def test_rowcap_features_block_backlog_capped(tmp_path):
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f2"))
    seg = blob.split("FEATURES:")[1].split("feature-flow:")[0]
    lines = seg.split("\n")
    i = lines.index("      backlog (10):")
    assert lines[i + 1:i + 9] == [
        f"        - F1.{n} later {n} | someday {n} | 🟢 small | ~1h" for n in range(10, 18)]
    assert lines[i + 9] == "        … +2 more — see ROADMAP.md"
    assert "F1.18" not in seg


def test_rowcap_full_ignores_backlog_index(tmp_path):
    """AC10 with a BACKLOG.md present: --full is the uncapped blob, which never read it."""
    golden = (_ROWCAP / "f1.full.golden.txt").read_text()
    f = _rowcap_facts(tmp_path, "f1", _rowcap_index(_ROWCAP_ROWS))
    assert sc.render_facts_text(f, full=True) == golden


def test_rowcap_damaged_row_mid_table_is_unrecognized_not_half_read(tmp_path):
    """Final review finding 1: a damaged row inside the table must not end it quietly. Before the
    fix the parser stopped at the damaged row and returned the rows above it as the whole index."""
    rows = _ROWCAP_ROWS[:1] + ["| B2 | open | 🔴 crit | id not bolded |"] + _ROWCAP_ROWS[2:]
    assert sc.parse_backlog_index(_rowcap_index(rows)) is None
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", _rowcap_index(rows)))
    assert "  backlog-source: roadmap (BACKLOG.md present, index not recognized)" in blob


def test_rowcap_unknown_state_is_counted_visibly(tmp_path):
    """Final review finding 2: a state that is neither `open` nor `closed (…)` is not dropped."""
    rows = _ROWCAP_ROWS[:3] + ["| **B40** | in-progress | 🔴 crit | half done |",
                             "| **B41** | blocked | 🟠 high | waiting |"]
    blob = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", _rowcap_index(rows)))
    assert "  backlog-open: 2 (🔴2 🟠0 🟡0 🟢0 unranked 0) — rest: docs/BACKLOG.md" in blob
    assert ("  backlog-other-state: 2 (neither open nor closed: blocked, in-progress)"
            " — see docs/BACKLOG.md") in blob
    clean = sc.render_facts_text(_rowcap_facts(tmp_path, "f1", _rowcap_index(_ROWCAP_ROWS)))
    assert "backlog-other-state" not in clean
