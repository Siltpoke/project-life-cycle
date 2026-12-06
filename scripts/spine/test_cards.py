"""Acceptance tests for the evidence-spine thin slice.

One test per AC in docs/superpowers/specs/2026-11-05-phase-spine-slice-design.md.
These ARE the oracle (specified). They assert the 4 load-bearing claims the
cross-family review (codex + agy) forced into contract v4.
"""
import json

import pytest

import cards


def _mk(root):
    cards.init(root)


# AC1 -- archive preserves full body (codex + agy, convergent: the distill cut was wrong)
def test_ac1_archive_returns_full_body_not_distill(tmp_path):
    _mk(tmp_path)
    body = ("Retirement moves an old card to the archive; it does not delete it.\n"
            "Boundary: a completed task archives as a batch; dead decisions keep a pointer.\n"
            "Oracle: fetch must return all three of these lines verbatim.")
    cards.write_card(tmp_path, {"id": "D-01", "kind": "decision", "body": body, "refs": []})
    cards.archive(tmp_path, "D-01")

    got = cards.fetch_by_id(tmp_path, "D-01")
    assert got["location"] == "cold"
    assert got["body"] == body          # full text, not the one-line distill
    assert got["distill"] and got["distill"] != body   # index carries a short distill
    assert got["distill"] in body       # distill is derived from body (first line here)


# AC2 -- tombstone: fetching a superseded card reports its successor (agy)
def test_ac2_fetch_superseded_reports_tombstone(tmp_path):
    _mk(tmp_path)
    cards.write_card(tmp_path, {"id": "DEC-01", "kind": "approval",
                                "body": "approve SQLite", "refs": []})
    cards.supersede(tmp_path, "DEC-01",
                    {"id": "DEC-02", "kind": "approval", "body": "approve Postgres",
                     "refs": [{"rel": "supersedes", "id": "DEC-01"}]})

    dead = cards.fetch_by_id(tmp_path, "DEC-01")
    assert dead["superseded_by"] == "DEC-02"   # the dead card knows it is dead
    assert dead["body"] == "approve SQLite"     # body still intact (append-only)
    live = cards.fetch_by_id(tmp_path, "DEC-02")
    assert live["superseded_by"] is None


# AC3 -- outcome gate reads the structured field, never the body text (agy)
def test_ac3_outcome_gate_ignores_body(tmp_path):
    _mk(tmp_path)
    # body says "pass" but the structured outcome is fail -> must BLOCK
    cards.write_card(tmp_path, {"id": "PRF-01", "kind": "proof",
                                "body": "all assertions pass, looks great",
                                "refs": [{"rel": "proves", "id": "CHG-01"}],
                                "outcome": "fail"})
    assert cards.can_close(tmp_path, "PRF-01") is False

    # body says "fail" but the structured outcome is pass -> must ALLOW
    cards.write_card(tmp_path, {"id": "PRF-02", "kind": "proof",
                                "body": "FAIL FAIL error traceback everywhere",
                                "refs": [{"rel": "proves", "id": "CHG-02"}],
                                "outcome": "pass"})
    assert cards.can_close(tmp_path, "PRF-02") is True


# AC4 -- fetch never scans the archive: exactly one card file read regardless of size
def test_ac4_fetch_reads_single_card_file(tmp_path, monkeypatch):
    _mk(tmp_path)
    # 50 decoy cards, all archived into cold/
    for i in range(50):
        cid = f"X-{i:02d}"
        cards.write_card(tmp_path, {"id": cid, "kind": "note", "body": f"decoy {i}", "refs": []})
        cards.archive(tmp_path, cid)
    cards.write_card(tmp_path, {"id": "TARGET", "kind": "note", "body": "the one", "refs": []})
    cards.archive(tmp_path, "TARGET")

    calls = []
    real = cards._load_json

    def counting(path):
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(cards, "_load_json", counting)
    got = cards.fetch_by_id(tmp_path, "TARGET")
    assert got["body"] == "the one"

    card_reads = [p for p in calls if ("/hot/" in p or "/cold/" in p) and p.endswith(".json")]
    assert len(card_reads) == 1, f"fetch scanned the archive: {card_reads}"


def test_write_card_refuses_existing_id(tmp_path):
    _mk(tmp_path)
    first = {"id": "D-09", "kind": "decision", "body": "original", "refs": []}
    cards.write_card(tmp_path, first)
    with pytest.raises(ValueError):
        cards.write_card(tmp_path, {"id": "D-09", "kind": "decision", "body": "clobber", "refs": []})
    assert cards.fetch_by_id(tmp_path, "D-09")["body"] == "original"


def test_index_write_is_atomic(tmp_path, monkeypatch):
    _mk(tmp_path)
    cards.write_card(tmp_path, {"id": "D-10", "kind": "note", "body": "a", "refs": []})
    assert not (tmp_path / "index.json.tmp").exists()
    before = (tmp_path / "index.json").read_text(encoding="utf-8")

    def boom(src, dst):
        raise OSError("simulated crash before replace")

    monkeypatch.setattr(cards.os, "replace", boom)
    with pytest.raises(OSError):
        cards.write_card(tmp_path, {"id": "D-11", "kind": "note", "body": "b", "refs": []})
    assert (tmp_path / "index.json").read_text(encoding="utf-8") == before
    json.loads(before)  # prior index is still valid JSON


# ---- Task 2: approval CLI ----

import subprocess
import sys
from pathlib import Path

HANDLE = "2026-11-22-spine-store-consumer"


def test_first_approval_writes_counter_1(tmp_path):
    _mk(tmp_path)
    cid = cards.approve(tmp_path, HANDLE, "spec")
    assert cid == f"APR-{HANDLE}-1"
    got = cards.fetch_by_id(tmp_path, cid)
    assert got["superseded_by"] is None
    assert got["refs"] == [{"rel": "approves", "id": HANDLE}]
    assert "outcome" not in got


def test_reapproval_increments_and_supersedes(tmp_path):
    _mk(tmp_path)
    first = cards.approve(tmp_path, HANDLE, "spec")
    prior_body = cards.fetch_by_id(tmp_path, first)["body"]
    second = cards.approve(tmp_path, HANDLE, "plan")
    assert second == f"APR-{HANDLE}-2"
    old = cards.fetch_by_id(tmp_path, first)
    assert old["superseded_by"] == second
    assert old["body"] == prior_body
    assert {"rel": "supersedes", "id": first} in cards.fetch_by_id(tmp_path, second)["refs"]
    third = cards.approve(tmp_path, HANDLE, "plan")
    assert third == f"APR-{HANDLE}-3"
    assert cards.fetch_by_id(tmp_path, second)["superseded_by"] == third


def test_approval_card_has_provenance(tmp_path):
    _mk(tmp_path)
    cid = cards.approve(tmp_path, HANDLE, "spec")
    assert cards.fetch_by_id(tmp_path, cid)["provenance"] == "ai-recorded"


def test_approve_cli_writes_file(tmp_path):
    _mk(tmp_path)
    script = Path(cards.__file__)
    r = subprocess.run(
        [sys.executable, str(script), "approve", HANDLE, "--kind", "spec", "--root", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    data = json.loads((tmp_path / "hot" / f"APR-{HANDLE}-1.json").read_text(encoding="utf-8"))
    assert data["kind"] == "approval"
    assert data["provenance"] == "ai-recorded"


# ---- Concurrency lock on the index read-modify-write ----

import threading


def _concurrent_two_writers(root, patch_lock_to_noop, monkeypatch):
    """Force the lost-update interleave: both writers finish reading the index
    before EITHER writes it. Returns (final_index, errors): the on-disk index
    dict and a list of any writer-thread exceptions.

    Coordination pins the WRITE, not the read, so it holds regardless of how
    many times a writer reads the index internally (the existence-check read AND
    the feeding read both happen before `_write_index`). Both writers rendezvous
    at a barrier inside `_write_index`: by the time a writer reaches it, it has
    already done its feeding read.

    The barrier timeout is the key to not being flaky, and it differs by case:
    - no-op lock (negative control): BOTH writers DO reach the barrier, so it is
      given NO timeout and releases purely on ARRIVAL -- no wall-clock term, so
      a slow/loaded box cannot make it spuriously pass. Both then write over the
      SAME empty index -> the later write clobbers the earlier row (and/or a
      writer crashes racing on the shared index.json.tmp). The store is damaged.
    - real lock (positive): the second writer is blocked on the lock and NEVER
      reaches the barrier, so the first MUST fall through -- a bounded 1.5s
      timeout breaks the barrier and it proceeds. This timeout is not a
      correctness term: the lock serializes the two writes no matter how long
      the first waited, so both rows always survive. The timeout only bounds how
      long the test takes, never whether it passes.
    """
    import contextlib

    cards.init(root)
    if patch_lock_to_noop:
        @contextlib.contextmanager
        def _noop(_root):
            yield
        monkeypatch.setattr(cards, "_index_lock", _noop)

    # None (arrival-only) for the negative; bounded for the positive -- see docstring.
    barrier = threading.Barrier(2, timeout=(None if patch_lock_to_noop else 1.5))
    real_write = cards._write_index

    def coordinated_write(r, index):
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return real_write(r, index)

    monkeypatch.setattr(cards, "_write_index", coordinated_write)

    errors = []

    def writer(cid):
        try:
            cards.write_card(root, {"id": cid, "kind": "note", "body": cid, "refs": []})
        except Exception as e:  # pragma: no cover - diagnostic only
            errors.append((cid, repr(e)))

    t1 = threading.Thread(target=writer, args=("A",))
    t2 = threading.Thread(target=writer, args=("B",))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)
    return cards._read_index(root), errors


def test_index_lock_present_keeps_both_rows(tmp_path, monkeypatch):
    """Positive: with the real lock, two concurrent writers both land their
    index row -- cleanly, no error -- even under the forced lost-update
    interleave. Both card files are present AND both index rows are present."""
    index, errors = _concurrent_two_writers(tmp_path, patch_lock_to_noop=False, monkeypatch=monkeypatch)
    assert not errors, f"the lock let a writer crash: {errors}"
    assert set(index) == {"A", "B"}, f"the lock lost a row: {sorted(index)}"
    assert (tmp_path / "hot" / "A.json").exists()
    assert (tmp_path / "hot" / "B.json").exists()


def test_index_lock_absent_damages_the_store(tmp_path, monkeypatch):
    """Negative control (teeth): disable the lock and the SAME interleave
    damages the store -- proving the scenario is a real race and the lock is
    what prevents it. Both card FILES get written (distinct ids), but without
    the lock the concurrent index read-modify-write either drops a row (silent
    index/file divergence, the core defect) or crashes a writer (both race
    on the shared index.json.tmp). Either way the end state is NOT the clean
    both-rows result the locked path guarantees."""
    index, errors = _concurrent_two_writers(tmp_path, patch_lock_to_noop=True, monkeypatch=monkeypatch)
    clean = (not errors) and set(index) == {"A", "B"}
    assert not clean, "store was intact without the lock -- negative control proved nothing"
    # both card files were written regardless; the damage is in the index layer
    assert (tmp_path / "hot" / "A.json").exists()
    assert (tmp_path / "hot" / "B.json").exists()


def test_all_mutators_take_the_index_lock(tmp_path, monkeypatch):
    """Each public mutator (write_card / archive / supersede) must enter the
    index lock exactly ONCE, so no RMW path is left unguarded and no path nests
    the lock (a second acquisition in the same thread would deadlock on flock).
    Deterministic, no threads: spy on the lock context manager."""
    import contextlib

    cards.init(tmp_path)
    enters = {"n": 0}
    real_lock = cards._index_lock

    @contextlib.contextmanager
    def spy(root):
        enters["n"] += 1
        with real_lock(root):
            yield

    monkeypatch.setattr(cards, "_index_lock", spy)

    enters["n"] = 0
    cards.write_card(tmp_path, {"id": "W", "kind": "note", "body": "w", "refs": []})
    assert enters["n"] == 1, "write_card did not take the lock exactly once"

    enters["n"] = 0
    cards.archive(tmp_path, "W")
    assert enters["n"] == 1, "archive did not take the lock exactly once"

    # supersede needs a card that is still HOT (W is now cold); set one up first
    cards.write_card(tmp_path, {"id": "S", "kind": "note", "body": "s", "refs": []})
    enters["n"] = 0
    cards.supersede(tmp_path, "S", {"id": "S2", "kind": "note", "body": "s2", "refs": []})
    assert enters["n"] == 1, "supersede must take the lock once for the whole op (no nesting)"


# ---- _write_index cleans its temp file when the replace fails ----

def test_write_index_cleans_tmp_on_failure(tmp_path, monkeypatch):
    """A FAILED index write must not leave index.json.tmp behind. The existing
    test_index_write_is_atomic only checks tmp-absence BEFORE the crash; this
    checks it AFTER. FAIL before the try/finally fix, PASS after."""
    cards.init(tmp_path)
    cards.write_card(tmp_path, {"id": "K", "kind": "note", "body": "k", "refs": []})
    tmp = tmp_path / "index.json.tmp"
    assert not tmp.exists()

    def boom(src, dst):
        raise OSError("simulated crash during replace")

    monkeypatch.setattr(cards.os, "replace", boom)
    with pytest.raises(OSError):
        cards._write_index(
            tmp_path, {"K": {"location": "hot", "distill": None, "superseded_by": None}}
        )

    assert not tmp.exists(), "a failed index write left index.json.tmp behind"


def test_emit_requirement_first_writes_counter_1(tmp_path):
    cards.init(tmp_path)
    cid = cards.emit_requirement(tmp_path, "2026-11-25-phase-demo-x-design")
    assert cid == "REQ-2026-11-25-phase-demo-x-design-1"
    card = cards.fetch_by_id(tmp_path, cid)
    assert card["kind"] == "requirement"
    assert {"rel": "requirement-of", "id": "2026-11-25-phase-demo-x-design"} in card["refs"]


def test_emit_requirement_reemit_supersedes(tmp_path):
    cards.init(tmp_path)
    first = cards.emit_requirement(tmp_path, "h")
    second = cards.emit_requirement(tmp_path, "h")
    assert second == "REQ-h-2"
    assert cards.fetch_by_id(tmp_path, first)["superseded_by"] == second


def test_latest_live_skips_superseded(tmp_path):
    cards.init(tmp_path)
    cards.emit_requirement(tmp_path, "h")       # REQ-h-1, then superseded
    cards.emit_requirement(tmp_path, "h")       # REQ-h-2 live
    assert cards.latest_live(tmp_path, "REQ-h-", "requirement-of", "h") == ("REQ-h-2", 2)


def test_requirement_cli_writes_and_supersedes(tmp_path):
    assert cards.main(["requirement", "h", "--root", str(tmp_path)]) == 0
    assert cards.latest_live(tmp_path, "REQ-h-", "requirement-of", "h") == ("REQ-h-1", 1)
    assert cards.fetch_by_id(tmp_path, "REQ-h-1")["kind"] == "requirement"
    assert cards.main(["requirement", "h", "--root", str(tmp_path)]) == 0
    assert cards.latest_live(tmp_path, "REQ-h-", "requirement-of", "h") == ("REQ-h-2", 2)
    assert cards.fetch_by_id(tmp_path, "REQ-h-1")["superseded_by"] == "REQ-h-2"
