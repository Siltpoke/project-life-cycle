import inspect
from pathlib import Path

import pytest

import cards
import proof_emit


def _write_evidence(tmp_path, inputs, set_):
    p = tmp_path / "last-test-run"
    p.write_text(f"# plc-gate-evidence inputs={inputs} set={set_}\nPASS\n")
    return p


def _hdr(m):
    return "# plc-gate-evidence inputs=abc set=phase\n"


def test_emit_proof_fresh_evidence_writes_pass(tmp_path):
    cards.init(tmp_path)
    req = cards.emit_requirement(tmp_path, "h")
    ev = _write_evidence(tmp_path, inputs="abc", set_="phase")
    pid = proof_emit.emit_proof(tmp_path, "h", ev, header_cmd=_hdr)
    assert pid == "PRF-h-1"
    card = cards.fetch_by_id(tmp_path, pid)
    assert card["outcome"] == "pass"
    assert {"rel": "proves", "id": req} in card["refs"]


def test_emit_proof_absent_evidence_refuses(tmp_path):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    with pytest.raises(proof_emit.ProofRefused):
        proof_emit.emit_proof(tmp_path, "h", tmp_path / "nope", header_cmd=lambda m: "x")
    assert cards.latest_live(tmp_path, "PRF-h-", "proves", "REQ-h-1") is None


def test_emit_proof_stale_evidence_refuses(tmp_path):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    ev = _write_evidence(tmp_path, inputs="OLD", set_="phase")
    with pytest.raises(proof_emit.ProofRefused):
        proof_emit.emit_proof(
            tmp_path, "h", ev,
            header_cmd=lambda m: "# plc-gate-evidence inputs=NEW set=phase\n",
        )
    assert cards.latest_live(tmp_path, "PRF-h-", "proves", "REQ-h-1") is None


def test_emit_proof_no_requirement_refuses(tmp_path):
    cards.init(tmp_path)
    ev = _write_evidence(tmp_path, inputs="abc", set_="phase")
    with pytest.raises(proof_emit.ProofRefused):
        proof_emit.emit_proof(tmp_path, "h", ev, header_cmd=_hdr)


def test_emit_proof_reemit_supersedes(tmp_path):
    cards.init(tmp_path)
    req = cards.emit_requirement(tmp_path, "h")
    ev = _write_evidence(tmp_path, inputs="abc", set_="phase")
    proof_emit.emit_proof(tmp_path, "h", ev, header_cmd=_hdr)
    pid = proof_emit.emit_proof(tmp_path, "h", ev, header_cmd=_hdr)
    assert pid == "PRF-h-2"
    assert {"rel": "supersedes", "id": "PRF-h-1"} in cards.fetch_by_id(tmp_path, pid)["refs"]
    assert cards.latest_live(tmp_path, "PRF-h-", "proves", req) == ("PRF-h-2", 2)


def test_emit_proof_has_no_outcome_parameter():
    assert "outcome" not in inspect.signature(proof_emit.emit_proof).parameters


def test_cli_missing_evidence_exits_2_no_card(tmp_path):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    rc = proof_emit.main(["proof", "h", "--root", str(tmp_path), "--evidence", str(tmp_path / "nope"), "--ac-evidence", str(tmp_path / "noac.json")])
    assert rc == 2
    assert cards.latest_live(tmp_path, "PRF-h-", "proves", "REQ-h-1") is None


def test_cli_stale_evidence_exits_2_no_card(tmp_path, monkeypatch):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    ev = _write_evidence(tmp_path, inputs="OLD", set_="phase")
    monkeypatch.setattr(
        proof_emit, "_shell_header_cmd",
        lambda mode: "# plc-gate-evidence inputs=NEW set=phase\n",
    )
    rc = proof_emit.main(["proof", "h", "--root", str(tmp_path), "--evidence", str(ev), "--ac-evidence", str(tmp_path / "noac.json")])
    assert rc == 2
    assert cards.latest_live(tmp_path, "PRF-h-", "proves", "REQ-h-1") is None


#  ---- slice 2: per-AC emission ----

def _write_ac_evidence(tmp_path, phase, criteria):
    import json
    p = tmp_path / "ac-evidence.json"
    p.write_text(json.dumps({"phase": phase, "criteria": criteria}))
    return p


def test_emit_proof_per_ac_pass_and_fail_distinct_outcomes(tmp_path):
    # two oracle ACs: one run exits 0, one exits 1 -> DIFFERENT outcomes (collapse guard).
    ev = _write_ac_evidence(tmp_path, "demo", [
        {"id": "demo:AC1", "status": "oracle", "run": "ac1-cmd"},
        {"id": "demo:AC2", "status": "oracle", "run": "ac2-cmd"},
    ])
    exits = {"ac1-cmd": 0, "ac2-cmd": 1}
    cards.init(tmp_path)
    res = proof_emit.emit_proof_per_ac(tmp_path, "spec-stem", ev, runner=lambda cmd: exits[cmd])
    assert res == [
        ("demo:AC1", "PRF-spec-stem-AC1-1", "pass"),
        ("demo:AC2", "PRF-spec-stem-AC2-1", "fail"),
    ]
    assert cards.fetch_by_id(tmp_path, "PRF-spec-stem-AC1-1")["outcome"] == "pass"
    assert cards.fetch_by_id(tmp_path, "PRF-spec-stem-AC2-1")["outcome"] == "fail"
    # requirement ref target is the RAW ac id, not the handle (finding 5)
    assert {"rel": "requirement-of", "id": "demo:AC1"} in cards.fetch_by_id(tmp_path, "REQ-spec-stem-AC1-1")["refs"]
    # proof refs its own requirement
    assert {"rel": "proves", "id": "REQ-spec-stem-AC1-1"} in cards.fetch_by_id(tmp_path, "PRF-spec-stem-AC1-1")["refs"]


def test_emit_proof_per_ac_records_run_on_card(tmp_path):
    # the proof card carries the exact `run` its outcome was derived from, so the
    # oracle can later read it stale when the command changes.
    ev = _write_ac_evidence(tmp_path, "demo", [
        {"id": "demo:AC1", "status": "oracle", "run": "pytest -k ac1"},
    ])
    cards.init(tmp_path)
    proof_emit.emit_proof_per_ac(tmp_path, "s", ev, runner=lambda cmd: 0)
    assert cards.fetch_by_id(tmp_path, "PRF-s-AC1-1")["run"] == "pytest -k ac1"


def test_emit_proof_per_ac_missing_run_writes_no_card(tmp_path):
    ev = _write_ac_evidence(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle"}])
    cards.init(tmp_path)
    res = proof_emit.emit_proof_per_ac(tmp_path, "s", ev, runner=lambda cmd: 0)
    assert res == [("demo:AC1", None, None)]
    assert cards.latest_live(tmp_path, "PRF-s-AC1-", "proves", "REQ-s-AC1-1") is None


def test_emit_proof_per_ac_reemit_supersedes(tmp_path):
    ev = _write_ac_evidence(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle", "run": "c"}])
    cards.init(tmp_path)
    proof_emit.emit_proof_per_ac(tmp_path, "s", ev, runner=lambda cmd: 0)
    res = proof_emit.emit_proof_per_ac(tmp_path, "s", ev, runner=lambda cmd: 1)
    assert res == [("demo:AC1", "PRF-s-AC1-2", "fail")]
    assert {"rel": "supersedes", "id": "PRF-s-AC1-1"} in cards.fetch_by_id(tmp_path, "PRF-s-AC1-2")["refs"]
    assert cards.latest_live(tmp_path, "PRF-s-AC1-", "proves", "REQ-s-AC1-1") == ("PRF-s-AC1-2", 2)


def test_emit_proof_per_ac_has_no_outcome_parameter():
    assert "outcome" not in inspect.signature(proof_emit.emit_proof_per_ac).parameters


def test_emit_proof_per_ac_real_runner_maps_exit_code(tmp_path):
    # REAL runner (finding 3): a real exit-0 command -> pass, a real exit-1 command -> fail.
    ev = _write_ac_evidence(tmp_path, "demo", [
        {"id": "demo:AC1", "status": "oracle", "run": "true"},
        {"id": "demo:AC2", "status": "oracle", "run": "false"},
    ])
    cards.init(tmp_path)
    res = proof_emit.emit_proof_per_ac(tmp_path, "s", ev)  # no runner -> real executor
    assert ("demo:AC1", "PRF-s-AC1-1", "pass") in res
    assert ("demo:AC2", "PRF-s-AC2-1", "fail") in res


def test_run_check_timeout_is_fail(tmp_path):
    # a command that outlives the timeout must read as fail, never hang the emitter (finding 4).
    assert proof_emit._run_check("sleep 5", timeout=0.2) != 0


def test_run_check_shell_operator_refused_not_masked(tmp_path):
    # review #1: `cd dir && false` would run only `cd` (exit 0) with shell=False -> false pass.
    # Refuse any shell operator rather than run the first token.
    assert proof_emit._run_check("cd /tmp && false") != 0
    assert proof_emit._run_check("true && false") != 0
    assert proof_emit._run_check("a | tee b") != 0
    assert proof_emit._run_check("echo $(false)") != 0


def test_run_check_unbalanced_quote_is_fail_not_crash(tmp_path):
    # review #2: shlex.split raises ValueError on an unbalanced quote -> must read 126, not crash.
    assert proof_emit._run_check('echo "x') == 126


def test_run_check_newline_refused_not_chained(tmp_path):
    # Secondary-review finding: shlex is posix and eats a newline as whitespace, so `echo ok\nfalse`
    # would split to `echo ok false` and the second command would never run -- the same exit-code
    # masking via whitespace instead of an operator. A control character in the command is refused.
    assert proof_emit._run_check("echo ok\nfalse") != 0
    assert proof_emit._run_check("true\rfalse") != 0
    assert proof_emit._run_check("true\tfalse") != 0


def test_cli_corrupt_ac_evidence_exits_2_no_crash(tmp_path):
    # review #3: a malformed ac-evidence must be refused loudly (exit 2), not crash the CLI.
    bad = tmp_path / "ac-evidence.json"
    bad.write_text('{"phase": "demo", "criteria": [{"id": "garbage", "status": "oracle"}]}')
    root = tmp_path / "cards"
    root.mkdir()
    rc = proof_emit.main(["proof", "s", "--root", str(root), "--ac-evidence", str(bad)])
    assert rc == 2


def test_cli_per_ac_emit_then_oracle_proven(tmp_path, capsys):
    # end-to-end CLI smoke: emit main auto-dispatches per-AC on oracle rows, oracle main reads it.
    import proof_oracle
    ev = _write_ac_evidence(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle", "run": "true"}])
    root = tmp_path / "cards"
    root.mkdir()
    assert proof_emit.main(["proof", "s", "--root", str(root), "--ac-evidence", str(ev)]) == 0
    assert proof_oracle.main([str(root), "s", "--ac-evidence", str(ev)]) == 0
    assert "proven: PRF-s-AC1-1" in capsys.readouterr().out


def test_emit_proof_real_header_cmd_integration(tmp_path):
    """Exercise the REAL default header_cmd (shells out to close-gate.sh evidence-header)."""
    gate = Path(proof_emit.__file__).resolve().parent.parent / "close-gate.sh"
    if not gate.is_file():
        pytest.skip(f"scripts/close-gate.sh not found at {gate}")
    try:
        header = proof_emit._shell_header_cmd("phase")
    except Exception as exc:  # stripped env: the gate cannot run
        pytest.skip(f"evidence-header unavailable: {exc}")
    m = proof_emit._INPUTS_RE.search(header)
    if not m:
        pytest.skip(f"evidence-header produced no parseable inputs=: {header!r}")
    fp = m.group(1)

    fresh_root = tmp_path / "fresh"
    fresh_root.mkdir()
    cards.init(fresh_root)
    req = cards.emit_requirement(fresh_root, "h")
    fresh = _write_evidence(tmp_path, inputs=fp, set_="phase")
    pid = proof_emit.emit_proof(fresh_root, "h", fresh)  # no header_cmd -> real default
    card = cards.fetch_by_id(fresh_root, pid)
    assert card["outcome"] == "pass"
    assert {"rel": "proves", "id": req} in card["refs"]

    stale_root = tmp_path / "stale"
    stale_root.mkdir()
    cards.init(stale_root)
    cards.emit_requirement(stale_root, "h")
    stale = _write_evidence(tmp_path, inputs="BOGUS" + fp, set_="phase")
    with pytest.raises(proof_emit.ProofRefused):
        proof_emit.emit_proof(stale_root, "h", stale)
    assert cards.latest_live(stale_root, "PRF-h-", "proves", "REQ-h-1") is None
