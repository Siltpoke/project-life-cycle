"""Tests for the PR evidence gate — the reference doc + evidence-file schema."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_reference_doc_present_and_shaped():
    doc = (ROOT / "skills/project-lifecycle/references/pr-evidence.md").read_text()
    # the taxonomy names every surface the schema enumerates
    # (a real table row, not a loose substring: "data"/"docs"/"ui" appear in prose anyway)
    surfaces = {"ui", "behavior", "debug", "performance", "data", "api", "refactor", "security", "infra", "docs"}
    rows = set(re.findall(r"^\| `(\w+)` \|", doc, re.M))
    # (the schema's front-matter key table also has `| `key` |` rows, so check coverage, not equality)
    assert surfaces <= rows, f"taxonomy rows missing: {sorted(surfaces - rows)}"
    # presence-only disclaimer is stated verbatim (same honesty bar as the UI-mock check)
    assert "PRESENCE" in doc and "cannot verify" in doc
    # the three SKIP categories are the enum, named
    for cat in ["security-embargo", "hotfix", "no-observable-surface"]:
        assert cat in doc


# ---- Task 2: emit-time freshness recorder -------------------------------------------------
import hashlib  # noqa: E402
import json  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

EMIT = ROOT / "scripts/control/pr_evidence_emit.py"


def _run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, str(EMIT), *args, "--root", str(tmp_path)],
        capture_output=True, text=True,
    )


def _setup(tmp_path, sources=("src/a.sh",)):
    for s in sources:
        p = tmp_path / s
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"echo {s}\n")
    items = "\n".join(f"  - {s}" for s in sources)
    srcs = f"evidence_sources:\n{items}\n" if sources else "evidence_sources: []\n"
    ev = tmp_path / "docs/evidence/b1.md"
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text(f"```yaml\nphase: b1\nsurfaces: [behavior]\n{srcs}run: \"bash src/a.sh\"\n```\n\n## behavior\n")
    return ev


def _record(tmp_path, ev):
    return _run(tmp_path, "record", str(ev), "--phase", "b1", "--run", "bash src/a.sh")


def test_record_writes_sources_fingerprint(tmp_path):
    ev = _setup(tmp_path, ("src/a.sh", "src/b.sh"))
    res = _record(tmp_path, ev)
    assert res.returncode == 0, res.stderr
    lines = (tmp_path / ".claude/pr-evidence.tsv").read_text().splitlines()
    assert len(lines) == 1
    phase, run, blob = lines[0].split("\t")
    assert (phase, run) == ("b1", "bash src/a.sh")
    card = json.loads(blob)
    assert card["run"] == run
    assert set(card["sources"]) == {"src/a.sh", "src/b.sh"}
    assert card["sources"]["src/a.sh"] == hashlib.sha256((tmp_path / "src/a.sh").read_bytes()).hexdigest()


def test_empty_sources_is_refused(tmp_path):
    ev = _setup(tmp_path, ())
    res = _record(tmp_path, ev)
    assert res.returncode != 0
    assert not (tmp_path / ".claude/pr-evidence.tsv").exists()


def test_check_fresh_when_sources_unchanged(tmp_path):
    ev = _setup(tmp_path)
    assert _record(tmp_path, ev).returncode == 0
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 0 and res.stdout.strip() == "fresh"


def test_check_detects_stale_after_source_edit(tmp_path):
    ev = _setup(tmp_path)
    assert _record(tmp_path, ev).returncode == 0
    (tmp_path / "src/a.sh").write_text("echo changed\n")
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 1 and res.stdout.startswith("stale")


def test_check_stale_when_only_declared_run_changes(tmp_path):
    ev = _setup(tmp_path)
    assert _record(tmp_path, ev).returncode == 0
    assert _run(tmp_path, "check", str(ev), "--phase", "b1").stdout.strip() == "fresh"
    ev.write_text(ev.read_text().replace('run: "bash src/a.sh"', 'run: "bash src/a.sh --other"'))
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 1 and res.stdout.startswith("stale")


def test_record_refuses_run_not_matching_front_matter(tmp_path):
    ev = _setup(tmp_path)
    res = _run(tmp_path, "record", str(ev), "--phase", "b1", "--run", "something else")
    assert res.returncode != 0
    assert "bash src/a.sh" in res.stderr and "something else" in res.stderr
    assert not (tmp_path / ".claude/pr-evidence.tsv").exists()


def test_missing_source_is_refused(tmp_path):
    ev = _setup(tmp_path, ("src/a.sh", "src/b.sh"))
    (tmp_path / "src/b.sh").unlink()
    res = _record(tmp_path, ev)
    assert res.returncode != 0
    assert not (tmp_path / ".claude/pr-evidence.tsv").exists()


def test_phase_or_run_with_tab_or_newline_rejected(tmp_path):
    ev = _setup(tmp_path)
    for phase, run in (("b\t1", "r"), ("b\n1", "r"), ("b1", "r\tx"), ("b1", "r\nx")):
        res = _run(tmp_path, "record", str(ev), "--phase", phase, "--run", run)
        assert res.returncode != 0, (phase, run)
    assert not (tmp_path / ".claude/pr-evidence.tsv").exists()


def test_tab_check_isolated_from_run_guard(tmp_path):
    # run == front-matter run, so the run-mismatch guard passes; only the tab check can refuse.
    ev = _setup(tmp_path)
    for phase in ("b\t1", "b\n1"):
        res = _run(tmp_path, "record", str(ev), "--phase", phase, "--run", "bash src/a.sh")
        assert res.returncode != 0, repr(phase)
        assert "tab or newline" in res.stderr
    tabbed = "bash\tsrc/a.sh"
    ev.write_text(ev.read_text().replace('run: "bash src/a.sh"', f'run: "{tabbed}"'))
    res = _run(tmp_path, "record", str(ev), "--phase", "b1", "--run", tabbed)
    assert res.returncode != 0
    assert "tab or newline" in res.stderr
    assert not (tmp_path / ".claude/pr-evidence.tsv").exists()


def test_record_twice_replaces_only_that_phase(tmp_path):
    ev = _setup(tmp_path)
    base = ev.read_text()

    def rec(phase, run):
        ev.write_text(base.replace('run: "bash src/a.sh"', f'run: "{run}"'))
        assert _run(tmp_path, "record", str(ev), "--phase", phase, "--run", run).returncode == 0

    rec("b0", "r0")
    rec("b1", "old")
    rec("b1", "new")
    rows = [ln.split("\t") for ln in (tmp_path / ".claude/pr-evidence.tsv").read_text().splitlines()]
    assert sorted(r[0] for r in rows) == ["b0", "b1"]
    assert [r[1] for r in rows if r[0] == "b1"] == ["new"]
    assert [r[1] for r in rows if r[0] == "b0"] == ["r0"]


def test_check_without_record_or_with_malformed_line(tmp_path):
    ev = _setup(tmp_path)
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 1 and res.stdout.startswith("stale")
    tsv = tmp_path / ".claude/pr-evidence.tsv"
    tsv.parent.mkdir(parents=True, exist_ok=True)
    tsv.write_text("b1\tr\tnot-json\n")
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 1 and res.stdout.startswith("stale")
    tsv.write_text("b1\n")
    res = _run(tmp_path, "check", str(ev), "--phase", "b1")
    assert res.returncode == 1 and res.stdout.startswith("stale")


def test_parse_inline_and_shipped_template():
    sys.path.insert(0, str(ROOT / "scripts/control"))
    import pr_evidence_emit as pe

    assert pe.evidence_sources("phase: b1\nevidence_sources: [a.sh, 'b/c.sh']\nrun: x\n") == ["a.sh", "b/c.sh"]
    tpl = (ROOT / "skills/project-lifecycle/references/templates/evidence-file.md").read_text()
    assert pe.evidence_sources(tpl) == ["scripts/example.sh"]
    assert pe.evidence_sources("evidence_sources:\n  - a.sh  # why\n") == ["a.sh"]
    # only the front-matter (before the first `## ` heading) is scanned
    assert pe.evidence_sources("## behavior\nevidence_sources: [x]\n") == []


def test_recorded_sha_matches_system_shasum(tmp_path):
    import shutil

    ev = _setup(tmp_path)
    (tmp_path / "src/a.sh").write_bytes(b"line one\nline two \xff\n")
    assert _record(tmp_path, ev).returncode == 0
    card = json.loads((tmp_path / ".claude/pr-evidence.tsv").read_text().split("\t", 2)[2])
    cmd = ["sha256sum"] if shutil.which("sha256sum") else ["shasum", "-a", "256"]
    out = subprocess.run(cmd + [str(tmp_path / "src/a.sh")], capture_output=True, text=True, check=True)
    assert card["sources"]["src/a.sh"] == out.stdout.split()[0]


# ---- Task 3: close-gate invariant pr-evidence-carriers ------------------------------------
import os  # noqa: E402

INV = ROOT / "scripts/invariants/pr-evidence-carriers.sh"

_EV_OK = """```yaml
phase: b1
surfaces: [behavior]
evidence_sources:
  - src/a.sh
run: "bash src/a.sh"
```

## behavior

### before

exits 1

### expected

exits 0

### after

exits 0
"""


def _git(d, *a):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, check=True, env=env)


_JOURNAL = "docs/journal.d/2026-01-01-phase-b1-x.md"


def _inv_repo(tmp_path, armed=True, evidence=_EV_OK, record=True, journal=None, lag_journal=None,
              manifest_value="docs/evidence/{PHASE}.md"):
    d = tmp_path
    _git(d, "init", "-q", "-b", "main")
    (d / ".claude").mkdir()
    manifest = {"pr_evidence": manifest_value} if armed else {"other": 1}
    (d / ".claude/close-gate.json").write_text(json.dumps(manifest))
    (d / "src").mkdir()
    (d / "src/a.sh").write_text("echo a\n")
    (d / "docs/journal.d").mkdir(parents=True)
    (d / "docs/journal.d/base.md").write_text("base\n")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "base")
    base_sha = _git(d, "rev-parse", "HEAD").stdout.strip()
    if lag_journal is not None:
        # origin/main moves past the branch point; LOCAL main is left lagging at base_sha
        (d / _JOURNAL).write_text(lag_journal)
        _git(d, "add", "-A")
        _git(d, "commit", "-qm", "origin moves")
    _git(d, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(d, "checkout", "-qb", "feat/phase-b1")
    if lag_journal is not None:
        _git(d, "branch", "-f", "main", base_sha)
    if evidence is not None:
        (d / "docs/evidence").mkdir(parents=True)
        (d / "docs/evidence/b1.md").write_text(evidence)
    if journal is not None:
        (d / _JOURNAL).write_text(journal)
    if record and evidence is not None:
        r = _run(d, "record", str(d / "docs/evidence/b1.md"), "--phase", "b1", "--run", "bash src/a.sh")
        assert r.returncode == 0, r.stderr
    _git(d, "add", "-A")
    _git(d, "commit", "-q", "--allow-empty", "-m", "work")
    return d


def _inv(d, mode="phase", phase="b1", **env):
    e = {**os.environ, "PLC_GATE_MODE": mode, "PLC_GATE_PHASE": phase, **env}
    return subprocess.run(["/bin/bash", str(INV)], cwd=d, capture_output=True, text=True, env=e)


def test_red_when_owed_surface_missing_evidence(tmp_path):
    d = _inv_repo(tmp_path, evidence=None)
    r = _inv(d)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "docs/evidence/b1.md" in r.stdout


def test_red_when_declared_surface_section_incomplete(tmp_path):
    d = _inv_repo(tmp_path, evidence=_EV_OK.replace("### expected\n\nexits 0\n\n", ""))
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "expected" in r.stdout


def test_green_when_present_and_fresh(tmp_path):
    d = _inv_repo(tmp_path)
    r = _inv(d)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout


def test_stale_record_reds(tmp_path):
    d = _inv_repo(tmp_path)
    (d / "src/a.sh").write_text("echo CHANGED\n")
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "stale" in r.stdout and "src/a.sh" in r.stdout


def test_absent_recorded_source_reds(tmp_path):
    d = _inv_repo(tmp_path)
    (d / "src/a.sh").unlink()
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "absent" in r.stdout


def test_skip_security_embargo_honored(tmp_path):
    d = _inv_repo(tmp_path, evidence=None, journal="FACT\nSKIP: pr-evidence -- security-embargo\n")
    r = _inv(d)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "security-embargo" in r.stdout


def test_unknown_skip_category_reds(tmp_path):
    d = _inv_repo(tmp_path, evidence=None, journal="FACT\nSKIP: pr-evidence -- made-up\n")
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "made-up" in r.stdout


def test_unknown_skip_is_not_laundered_by_a_valid_one(tmp_path):
    d = _inv_repo(tmp_path, evidence=None,
                  journal="SKIP: pr-evidence -- made-up\nSKIP: pr-evidence -- hotfix\n")
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    # reds BECAUSE the unknown category is named, not merely because evidence is absent:
    # the valid `hotfix` must not launder the bad `made-up` (exit 1 alone could pass for the wrong reason)
    assert "made-up" in r.stdout


def test_unarmed_is_skipped_not_pass(tmp_path):
    d = _inv_repo(tmp_path, armed=False, evidence=None)
    r = _inv(d)
    assert r.returncode == 0, r.stdout
    assert "SKIPPED" in r.stdout and "PASS" not in r.stdout


def test_task_mode_is_noop(tmp_path):
    d = _inv_repo(tmp_path, evidence=None)
    r = _inv(d, mode="task")
    assert r.returncode == 0 and "phase-mode only" in r.stdout


def test_branch_behind_local_main_not_over_counted(tmp_path):
    # origin/main carries a phase-b1 journal with a bad SKIP that landed BEFORE the branch point; LOCAL
    # main lags behind it. merge-base vs local main would count that fragment as this branch's work
    # (red); merge-base vs origin/main correctly does not. Able-to-fail by construction: the fixture
    # makes local main differ from origin/main (asserted below), so a script that took its merge-base
    # from local main would count the bad SKIP and exit 1 here.
    d = _inv_repo(tmp_path, lag_journal="SKIP: pr-evidence -- made-up\n")
    assert _git(d, "rev-parse", "main").stdout != _git(d, "rev-parse", "origin/main").stdout
    r = _inv(d)
    assert r.returncode == 0, r.stdout + r.stderr


def test_waiver_only_read_from_this_phases_fragment(tmp_path):
    d = _inv_repo(tmp_path, evidence=None)
    (d / "docs/journal.d/2026-01-01-phase-b9-other.md").write_text("SKIP: pr-evidence -- hotfix\n")
    assert _inv(d).returncode == 1


def test_no_merge_base_complete_fresh_evidence_still_passes(tmp_path):
    # shallow-clone shape: no origin/main ref, but complete+fresh evidence must not be exit 3
    d = _inv_repo(tmp_path)
    _git(d, "update-ref", "-d", "refs/remotes/origin/main")
    r = _inv(d)
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_merge_base_waiver_degrades_loudly(tmp_path):
    d = _inv_repo(tmp_path, evidence=None, journal="SKIP: pr-evidence -- hotfix\n")
    _git(d, "update-ref", "-d", "refs/remotes/origin/main")
    r = _inv(d)
    assert r.returncode == 0 and "no merge-base" in r.stdout, r.stdout


def test_missing_tsv_file_is_red_not_cannot_run(tmp_path):
    d = _inv_repo(tmp_path, record=False)
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "no record" in r.stdout


def test_tsv_without_a_row_for_this_phase_is_red(tmp_path):
    d = _inv_repo(tmp_path)
    (d / ".claude/pr-evidence.tsv").write_text('other\tx\t{"run":"x","sources":{"src/a.sh":"00"}}\n')
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "no record" in r.stdout


def test_source_added_without_rerecord_reds(tmp_path):
    d = _inv_repo(tmp_path)
    (d / "src/b.sh").write_text("echo b\n")
    ev = d / "docs/evidence/b1.md"
    ev.write_text(ev.read_text().replace("  - src/a.sh\n", "  - src/a.sh\n  - src/b.sh\n"))
    r = _inv(d)
    assert r.returncode == 1, r.stdout
    assert "evidence_sources set changed" in r.stdout and "added: [src/b.sh" in r.stdout


def test_source_removed_without_rerecord_reds(tmp_path):
    d = _inv_repo(tmp_path)
    ev = d / "docs/evidence/b1.md"
    ev.write_text(ev.read_text().replace("  - src/a.sh\n", "  - src/a.sh\n  - src/z.sh\n"))
    (d / "src/z.sh").write_text("z\n")
    assert _run(d, "record", str(ev), "--phase", "b1", "--run", "bash src/a.sh").returncode == 0
    ev.write_text(ev.read_text().replace("  - src/z.sh\n", ""))
    r = _inv(d)
    assert r.returncode == 1 and "removed: [src/z.sh" in r.stdout, r.stdout


def test_false_and_null_pr_evidence_read_as_unarmed(tmp_path):
    for v in (False, None):
        sub = tmp_path / f"v{v!r}"
        sub.mkdir()
        d = _inv_repo(sub, evidence=None, manifest_value=v)
        r = _inv(d)
        assert r.returncode == 0 and "SKIPPED" in r.stdout, (v, r.stdout)


def test_empty_string_pr_evidence_is_cannot_run_not_skipped(tmp_path):
    d = _inv_repo(tmp_path, evidence=None, manifest_value="")
    r = _inv(d)
    assert r.returncode == 3 and "SKIPPED" not in r.stdout, r.stdout


def _gate_with_pr_evidence(tmp_path, value):
    import close_gate_lib as cgl

    manifest = {
        "phase_docs_glob": "docs/superpowers/specs/*-phase-{PHASE}-*",
        "plan_glob": "docs/superpowers/plans/*-phase-{PHASE}-*",
        "exempt_user_story": True,
        "pr_evidence": value,
    }
    files = {"scripts/invariants/pr-evidence-carriers.sh": INV.read_text()}
    repo = cgl.make_fixture_repo(tmp_path, manifest, files)
    return cgl.run_gate(repo, GATE.read_text(encoding="utf-8"), "phase", "other").stdout


def _pe_row(out):
    for ln in out.splitlines():
        if "pr-evidence" in ln and ln.lstrip().startswith(("✓", "✗")):
            return ln
    return ""


def _skipped(out):
    return next((ln for ln in out.splitlines() if "check-set" in ln and "skipped" in ln), "")


def test_gate_level_non_string_pr_evidence_is_red_not_skipped(tmp_path):
    # through scripts/close-gate.sh itself: pr_evidence:true must NOT read as unarmed
    out = _gate_with_pr_evidence(tmp_path, True)
    assert "18(pr-evidence)" not in _skipped(out), out
    row = _pe_row(out)
    assert row.lstrip().startswith("✗") and "CANNOT RUN" in row, out


def test_gate_level_empty_string_pr_evidence_is_red_not_skipped(tmp_path):
    out = _gate_with_pr_evidence(tmp_path, "")
    assert "18(pr-evidence)" not in _skipped(out), out
    assert _pe_row(out).lstrip().startswith("✗"), out


def test_gate_level_armed_missing_evidence_prints_a_red_row(tmp_path):
    # exit 1 from the script must render as a red row, not abort the gate silently (set -e regression)
    out = _gate_with_pr_evidence(tmp_path, "docs/evidence/{PHASE}.md")
    row = _pe_row(out)
    assert row.lstrip().startswith("✗") and "obligation unmet" in row, out


def test_gate_level_false_and_absent_are_skipped(tmp_path):
    (tmp_path / "a").mkdir()
    out = _gate_with_pr_evidence(tmp_path / "a", False)
    assert "18(pr-evidence)" in _skipped(out) and _pe_row(out) == "", out


def test_non_string_pr_evidence_is_cannot_run(tmp_path):
    d = _inv_repo(tmp_path, evidence=None, manifest_value=True)
    assert _inv(d).returncode == 3


def test_broken_read_is_exit_3(tmp_path):
    d = _inv_repo(tmp_path)
    tsv = d / ".claude/pr-evidence.tsv"
    tsv.chmod(0)
    try:
        r = _inv(d)
    finally:
        tsv.chmod(0o644)
    assert r.returncode == 3, r.stdout


def test_corrupt_record_is_exit_3(tmp_path):
    d = _inv_repo(tmp_path)
    (d / ".claude/pr-evidence.tsv").write_text("b1\tx\tnot-json\n")
    r = _inv(d)
    assert r.returncode == 3, r.stdout
    assert "corrupt" in r.stdout


# ---- Task 3 (fix): numbered check 18 in close-gate.sh --------------------------------------
GATE = ROOT / "scripts/close-gate.sh"


def test_gate_announces_check_18():
    # The arming key is spliced as a path template; check 18 is a numbered check, not an invariant.
    text = GATE.read_text()
    assert '"18(pr-evidence)"' in text


def test_pr_template_has_triplet_headings():
    tpl = (ROOT / ".github/pull_request_template.md").read_text()
    for h in ("before", "expected", "after"):
        assert re.search(rf"^#+\s*{h}\b", tpl, re.M | re.I), h
    assert "docs/evidence/" in tpl
    assert "SKIP: pr-evidence -- " in tpl
    for cat in ("security-embargo", "hotfix", "no-observable-surface"):
        assert cat in tpl


def test_check_on_missing_evidence_file_is_clean_exit_1(tmp_path):
    res = _run(tmp_path, "check", str(tmp_path / "docs/evidence/nope.md"), "--phase", "x")
    assert res.returncode == 1
    assert "evidence file not found" in res.stderr
    assert "Traceback" not in res.stderr + res.stdout
    assert len(res.stderr.strip().splitlines()) == 1


def test_record_on_missing_evidence_file_is_clean_refusal(tmp_path):
    res = _run(tmp_path, "record", str(tmp_path / "nope.md"), "--phase", "x", "--run", "r")
    assert res.returncode == 2
    assert "evidence file not found" in res.stderr
    assert "Traceback" not in res.stderr


import shutil  # noqa: E402,F401
import textwrap  # noqa: E402

WORKFLOW = ROOT / ".github/workflows/pr-evidence-required-check.yml"


def _workflow_script():
    text = WORKFLOW.read_text()
    body = text.split("        run: |\n", 1)[1]
    return textwrap.dedent(body)


def _skip_repo(tmp_path, journal_lines):
    def g(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    g("init", "-q")
    shutil.copytree(ROOT / "scripts/control", tmp_path / "scripts/control",
                    ignore=shutil.ignore_patterns("__pycache__"))
    g("add", "-A")
    g("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    j = tmp_path / "docs/journal.d/x.md"
    j.parent.mkdir(parents=True)
    j.write_text("\n".join(journal_lines) + "\n")
    g("add", "-A")
    g("commit", "-q", "-m", "head")
    head = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    return base, head


def _run_workflow(tmp_path, base, head):
    rt = tmp_path / "rt"
    rt.mkdir()
    return subprocess.run(["bash", "-c", _workflow_script()], cwd=tmp_path, capture_output=True, text=True,
                          env={**os.environ, "BASE_SHA": base, "HEAD_SHA": head, "RUNNER_TEMP": str(rt)})


def test_large_journal_diff_with_valid_skip_is_still_a_skip(tmp_path):
    # SKIP first, then ~400KB: grep -q exits early; a piped git diff would SIGPIPE under pipefail.
    lines = ["SKIP: pr-evidence -- hotfix"] + [f"filler line {i} " + "x" * 60 for i in range(6000)]
    base, head = _skip_repo(tmp_path, lines)
    res = _run_workflow(tmp_path, base, head)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "categorized SKIP" in res.stdout


def test_journal_diff_without_valid_skip_fails(tmp_path):
    lines = ["SKIP: pr-evidence -- hotfix-lazy"] + [f"filler {i}" for i in range(50)]
    base, head = _skip_repo(tmp_path, lines)
    res = _run_workflow(tmp_path, base, head)
    assert res.returncode == 1, res.stdout + res.stderr


def _bootstrap_repo(tmp_path):
    """BASE that carries no scripts/control -- the PR that first ADDS the recorder."""
    def g(*a):
        subprocess.run(["git", "-C", str(tmp_path), *a], capture_output=True, text=True, check=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    g("init", "-q")
    (tmp_path / "README.md").write_text("base\n")
    g("add", "-A")
    g("commit", "-q", "-m", "base")
    base = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    ev = tmp_path / "docs/evidence/x.md"
    ev.parent.mkdir(parents=True)
    ev.write_text("phase: x\n")
    g("add", "-A")
    g("commit", "-q", "-m", "head")
    head = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()
    return base, head


def test_bootstrap_passes_when_base_lacks_recorder(tmp_path):
    # The PR that first ADDS the recorder: BASE has no scripts/control/pr_evidence_emit.py to
    # pin, so nothing a PR could weaken yet -> pass as a bootstrap (see the workflow header).
    # Able-to-fail: delete the bootstrap branch and this falls through to `python3 "$checker"`
    # with checker absent -> non-zero -> this test reds.
    base, head = _bootstrap_repo(tmp_path)
    res = _run_workflow(tmp_path, base, head)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "BOOTSTRAP" in res.stdout
