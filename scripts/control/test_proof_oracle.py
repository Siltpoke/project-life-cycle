import json

import cards
import proof_oracle


def _prf(handle, n, outcome, req_id, extra_refs=()):
    return {
        "id": f"PRF-{handle}-{n}",
        "kind": "proof",
        "body": f"proof: {handle}",
        "refs": [{"rel": "proves", "id": req_id}, *extra_refs],
        "outcome": outcome,
        "provenance": "ai-recorded",
    }


def _seed(root, handle, proof_outcome):
    cards.init(root)
    req = cards.emit_requirement(root, handle)
    cards.write_card(root, _prf(handle, 1, proof_outcome, req))
    return req


def _supersede_proof(root, handle, new_outcome):
    req = f"REQ-{handle}-1"
    new = _prf(handle, 2, new_outcome, req,
               extra_refs=[{"rel": "supersedes", "id": f"PRF-{handle}-1"}])
    cards.supersede(root, f"PRF-{handle}-1", new)


def test_verdict_proven_when_live_passing_proof(tmp_path):
    _seed(tmp_path, "h", proof_outcome="pass")
    assert proof_oracle.verdict(tmp_path, "h") == ("proven", "PRF-h-1")


def test_verdict_not_yet_when_no_proof(tmp_path):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    assert proof_oracle.verdict(tmp_path, "h") == ("not-yet", "no proof card")


def test_verdict_not_yet_when_proof_outcome_fail(tmp_path):
    _seed(tmp_path, "h", proof_outcome="fail")
    assert proof_oracle.verdict(tmp_path, "h") == ("not-yet", "proof PRF-h-1 not passing")


def test_verdict_not_yet_when_no_requirement(tmp_path):
    cards.init(tmp_path)
    assert proof_oracle.verdict(tmp_path, "h") == ("not-yet", "no requirement card")


def test_verdict_resolves_live_proof_not_superseded(tmp_path):
    _seed(tmp_path, "h", proof_outcome="pass")
    _supersede_proof(tmp_path, "h", new_outcome="fail")
    assert proof_oracle.verdict(tmp_path, "h") == ("not-yet", "proof PRF-h-2 not passing")


def test_main_exits_zero_on_not_yet(tmp_path, capsys):
    cards.init(tmp_path)
    assert proof_oracle.main([str(tmp_path), "h", "--ac-evidence", str(tmp_path / "noac.json")]) == 0
    assert capsys.readouterr().out.startswith("not-yet:")


def test_main_exits_zero_on_proven(tmp_path, capsys):
    _seed(tmp_path, "h", proof_outcome="pass")
    assert proof_oracle.main([str(tmp_path), "h", "--ac-evidence", str(tmp_path / "noac.json")]) == 0
    assert capsys.readouterr().out.strip() == "proven: PRF-h-1"


def test_main_usage_error_returns_two(tmp_path, capsys):
    assert proof_oracle.main([]) == 2
    assert proof_oracle.main([str(tmp_path)]) == 2
    assert proof_oracle.main([str(tmp_path), "h", "extra"]) == 2


def test_main_runtime_error_is_not_yet_exit_zero(tmp_path, capsys, monkeypatch):
    def boom(root, handle):
        raise RuntimeError("index corrupt")
    monkeypatch.setattr(proof_oracle, "verdict", boom)
    assert proof_oracle.main([str(tmp_path), "h", "--ac-evidence", str(tmp_path / "noac.json")]) == 0
    out = capsys.readouterr().out
    assert out.startswith("not-yet: oracle error")
    assert "proven" not in out


def test_main_corrupt_index_is_not_yet_exit_zero(tmp_path, capsys):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")
    (tmp_path / "index.json").write_text("{not json")
    assert proof_oracle.main([str(tmp_path), "h", "--ac-evidence", str(tmp_path / "noac.json")]) == 0
    assert capsys.readouterr().out.startswith("not-yet: oracle error")


#  ---- slice 2: per-AC verdict ----

def _ac_ev(tmp_path, phase, specs):
    """specs: list of (k, run_or_None)."""
    criteria = []
    for k, run in specs:
        row = {"id": f"{phase}:AC{k}", "status": "oracle"}
        if run is not None:
            row["run"] = run
        criteria.append(row)
    p = tmp_path / "ac-evidence.json"
    p.write_text(json.dumps({"phase": phase, "criteria": criteria}))
    return p


def _seed_ac_proof(root, handle, phase, k, outcome, run="__omit__"):
    """Seed a REQ+PRF pair. `run` is the freshness anchor stored on the proof card:
    pass a matching run (default "c{k}", mirroring _ac_ev) so the proof reads fresh; pass
    `run=None` to seed an older card with NO run field (the stale-by-absence case)."""
    ac_id = f"{phase}:AC{k}"
    req = cards.write_card(root, {
        "id": f"REQ-{handle}-AC{k}-1", "kind": "requirement", "body": "r",
        "refs": [{"rel": "requirement-of", "id": ac_id}], "provenance": "ai-recorded"})
    prf = {
        "id": f"PRF-{handle}-AC{k}-1", "kind": "proof", "body": "p",
        "refs": [{"rel": "proves", "id": req}], "outcome": outcome, "provenance": "ai-recorded"}
    if run == "__omit__":
        run = f"c{k}"
    if run is not None:
        prf["run"] = run
    cards.write_card(root, prf)


def test_per_ac_proven_when_every_ac_has_passing_proof(tmp_path):
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "c1"), (2, "c2")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass")
    _seed_ac_proof(tmp_path, "s", "demo", 2, "pass")
    assert proof_oracle.verdict_per_ac(tmp_path, "s", ev) == (
        "proven", [("demo:AC1", "PRF-s-AC1-1"), ("demo:AC2", "PRF-s-AC2-1")])


def test_per_ac_not_yet_when_one_proof_missing(tmp_path):
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "c1"), (2, "c2")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass")
    # AC2 has its requirement but no proof yet (the real emit flow always emits the req first).
    cards.write_card(tmp_path, {
        "id": "REQ-s-AC2-1", "kind": "requirement", "body": "r",
        "refs": [{"rel": "requirement-of", "id": "demo:AC2"}], "provenance": "ai-recorded"})
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert ("demo:AC2", "no proof card") in items


def test_per_ac_not_yet_when_one_proof_fails(tmp_path):
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "c1")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "fail")
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "proof PRF-s-AC1-1 not passing")]


def test_per_ac_not_yet_when_run_removed_despite_stale_pass_card(tmp_path):
    # finding 2: the row lost its `run`, but a passing proof card still exists -> not-yet.
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, None)])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass")
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "no run command")]


def test_per_ac_not_yet_when_proof_superseded_to_fail(tmp_path):
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "c1")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass")
    cards.supersede(tmp_path, "PRF-s-AC1-1", {
        "id": "PRF-s-AC1-2", "kind": "proof", "body": "p",
        "refs": [{"rel": "proves", "id": "REQ-s-AC1-1"},
                 {"rel": "supersedes", "id": "PRF-s-AC1-1"}],
        "outcome": "fail", "provenance": "ai-recorded"})
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "proof PRF-s-AC1-2 not passing")]


def test_main_dispatches_per_ac_when_oracle_rows_exist(tmp_path, capsys):
    cards.init(tmp_path)
    _ac_ev(tmp_path, "demo", [(1, "c1")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass")
    rc = proof_oracle.main([str(tmp_path), "s", "--ac-evidence", str(tmp_path / "ac-evidence.json")])
    assert rc == 0
    assert capsys.readouterr().out.startswith("proven:")


def test_main_falls_back_to_per_phase_without_oracle_rows(tmp_path, capsys):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "s")
    # no ac-evidence file -> per-phase verdict (slice 1), not-yet because no proof.
    rc = proof_oracle.main([str(tmp_path), "s", "--ac-evidence", str(tmp_path / "nope.json")])
    assert rc == 0
    assert capsys.readouterr().out.startswith("not-yet:")


#  ---- freshness binding -- a pass is read not-yet once its run no longer matches ----

def test_per_ac_proven_when_run_matches_current(tmp_path):
    # Explicit freshness-positive: the proof's recorded run == the current run -> proven.
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "pytest -k ac1")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass", run="pytest -k ac1")
    assert proof_oracle.verdict_per_ac(tmp_path, "s", ev) == (
        "proven", [("demo:AC1", "PRF-s-AC1-1")])


def test_per_ac_not_yet_when_run_changed_since_proof(tmp_path):
    # THE freshness case: a passing proof whose run was edited after the proof reads stale.
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "pytest -k ac1_v2")])  # command edited
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass", run="pytest -k ac1_v1")  # proof of the OLD command
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "proof PRF-s-AC1-1 stale (run changed since proof)")]


def test_per_ac_not_yet_when_proof_predates_freshness_binding(tmp_path):
    # A card emitted before freshness binding carries no `run` field; current run is a real string, so they
    # differ -> stale. A pre-binding pass must NOT read proven just because the field is absent.
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "pytest -k ac1")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "pass", run=None)  # no run field on the card
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "proof PRF-s-AC1-1 stale (run changed since proof)")]


def test_per_ac_stale_run_outranks_only_when_outcome_passes(tmp_path):
    # Ordering guard: a FAILING proof reads "not passing" (outcome checked first), never the
    # stale reason -- freshness is only consulted once can_close is true.
    cards.init(tmp_path)
    ev = _ac_ev(tmp_path, "demo", [(1, "new-cmd")])
    _seed_ac_proof(tmp_path, "s", "demo", 1, "fail", run="old-cmd")
    word, items = proof_oracle.verdict_per_ac(tmp_path, "s", ev)
    assert word == "not-yet"
    assert items == [("demo:AC1", "proof PRF-s-AC1-1 not passing")]
