import json

import ac_rows
import cards
import freshness
import proof_emit
import proof_shadow

H = "h"


def _setup(tmp_path, rows, extra=None):
    """Write ac-evidence + a carrier file under tmp_path; return ac-evidence path."""
    (tmp_path / "t.py").write_text("def test_x(): pass\n")
    data = {"phase": "p", "criteria": rows}
    data.update(extra or {})
    ev = tmp_path / "ac-evidence.json"
    ev.write_text(json.dumps(data))
    return ev


ROW = {"id": "p:AC1", "status": "oracle", "run": "cmd1", "carrier": "t.py", "class": "tracked-suite"}


def _emit(tmp_path, ev, code=0):
    cards.init(tmp_path)
    proof_emit.emit_proof_per_ac(tmp_path, H, ev, runner=lambda c: code)


def _classify(tmp_path, ev, journal=None, exempt=False):
    return proof_shadow.classify(tmp_path, H, ev, journal, exempt)


def test_shadow_missing_cards_record_would_block(tmp_path):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)
    (r,) = _classify(tmp_path, ev)
    assert (r.ac_id, r.outcome_class, r.would_block) == ("p:AC1", "missing", True)


def test_shadow_exempt_phase_records_exempt_not_block(tmp_path):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)
    (r,) = _classify(tmp_path, ev, exempt=True)
    assert (r.outcome_class, r.would_block) == ("exempt", False)


def test_shadow_waiver_records_waived_not_block(tmp_path):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)
    j = tmp_path / "journal.md"
    j.write_text("FACT: x\nSKIP: proof-gate -- reason\n")
    (r,) = _classify(tmp_path, ev, journal=j)
    assert (r.outcome_class, r.would_block) == ("waived", False)


def test_shadow_other_skip_is_not_a_waiver(tmp_path):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)
    j = tmp_path / "journal.md"
    j.write_text("SKIP: risk-floor -- reason\n")
    (r,) = _classify(tmp_path, ev, journal=j)
    assert r.outcome_class == "missing"


def test_shadow_failed_proof_records_failed_block(tmp_path):
    ev = _setup(tmp_path, [ROW])
    _emit(tmp_path, ev, code=1)
    (r,) = _classify(tmp_path, ev)
    assert (r.outcome_class, r.would_block) == ("failed", True)


def test_shadow_stale_proof_records_stale_block(tmp_path):
    ev = _setup(tmp_path, [ROW])
    _emit(tmp_path, ev)
    (tmp_path / "t.py").write_text("def test_x(): assert 0\n")  # carrier changed after proof
    (r,) = _classify(tmp_path, ev)
    assert (r.outcome_class, r.would_block) == ("stale", True)


def test_shadow_legacy_card_without_sources_is_stale_not_valid(tmp_path):
    ev = _setup(tmp_path, [ROW])
    _emit(tmp_path, ev)
    card = cards.fetch_by_id(tmp_path, "PRF-h-AC1-1")
    path = tmp_path / card["location"] / "PRF-h-AC1-1.json"
    body = json.loads(path.read_text())
    body.pop("sources")
    path.write_text(json.dumps(body))
    (r,) = _classify(tmp_path, ev)
    assert r.outcome_class == "stale"


def test_shadow_valid_proof_records_valid_no_block(tmp_path):
    ev = _setup(tmp_path, [ROW], {"freshness_sources": ["t.py"]})
    _emit(tmp_path, ev)
    (r,) = _classify(tmp_path, ev)
    assert (r.outcome_class, r.would_block) == ("valid", False)
    assert r.carrier == "t.py" and r.derived_cmd == "cmd1"
    assert r.revision and r.inputs_digest and r.runner


def test_emit_writes_sources_digest_of_covered_paths(tmp_path):
    ev = _setup(tmp_path, [ROW], {"freshness_sources": ["extra.py"]})
    _emit(tmp_path, ev)
    card = cards.fetch_by_id(tmp_path, "PRF-h-AC1-1")
    assert card["sources"] == {
        "t.py": freshness.digest(tmp_path / "t.py"),
        "extra.py": freshness.ABSENT,
    }


def test_shadow_read_error_records_invalid_block(tmp_path):
    ev = _setup(tmp_path, [{"id": "bad id", "status": "oracle"}])
    cards.init(tmp_path)
    rows = _classify(tmp_path, ev)  # must not raise
    assert [(r.outcome_class, r.would_block) for r in rows] == [("invalid", True)]


def test_shadow_per_row_error_is_invalid_not_raised(tmp_path):
    ev = _setup(tmp_path, [ROW], {"freshness_sources": "not-a-list"})
    cards.init(tmp_path)
    (r,) = _classify(tmp_path, ev)
    assert (r.outcome_class, r.would_block) == ("invalid", True)


def test_ledger_is_append_only_one_row_per_ac(tmp_path):
    ev = _setup(tmp_path, [ROW, {**ROW, "id": "p:AC2"}])
    cards.init(tmp_path)
    led = tmp_path / ".claude" / "proof-shadow.tsv"
    rows = _classify(tmp_path, ev)
    proof_shadow.append_ledger(led, rows)
    first = led.read_text()
    lines = first.splitlines()
    assert lines[0].startswith("# plc-proof-shadow\tphase\tac_id")
    assert len(lines) == 1 + 2
    proof_shadow.append_ledger(led, rows)
    second = led.read_text()
    assert second.startswith(first)  # byte-prefix: nothing rewritten
    assert len(second.splitlines()) == 1 + 4  # one header, rows only appended


def test_summary_preserves_per_ac_and_per_phase_counts(tmp_path):
    ev = _setup(tmp_path, [ROW, {**ROW, "id": "p:AC2"}])
    cards.init(tmp_path)
    s = proof_shadow.summary(_classify(tmp_path, ev))
    assert s["per_phase"] == {H: {"missing": 2}}
    assert s["per_ac"] == {"p:AC1": {"missing": 1}, "p:AC2": {"missing": 1}}
    assert s["would_block_total"] == 2


def test_shell_meta_re_copies_cannot_diverge():
    assert ac_rows._SHELL_META_RE.pattern == proof_emit._SHELL_META_RE.pattern


def test_shadow_binary_journal_does_not_raise(tmp_path):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)
    j = tmp_path / "journal.md"
    j.write_bytes(b"\xff\xfe\x00\x80SKIP: proof-gate\xc3\x28")
    (r,) = _classify(tmp_path, ev, journal=j)  # no raise; unreadable journal = no waiver
    assert r.outcome_class == "missing"


def test_shadow_derive_command_error_is_invalid_in_exempt_and_waived(tmp_path, monkeypatch):
    ev = _setup(tmp_path, [ROW])
    cards.init(tmp_path)

    def boom(*a):
        raise RuntimeError("odd carrier")

    monkeypatch.setattr(ac_rows, "derive_command", boom)
    (r,) = _classify(tmp_path, ev, exempt=True)
    assert (r.ac_id, r.outcome_class, r.would_block) == ("p:AC1", "invalid", True)
    j = tmp_path / "journal.md"
    j.write_text("SKIP: proof-gate -- r\n")
    (r,) = _classify(tmp_path, ev, journal=j)
    assert (r.outcome_class, r.would_block) == ("invalid", True)
