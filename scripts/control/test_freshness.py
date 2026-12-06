import json

import freshness


def _ev(tmp_path, **extra):
    p = tmp_path / "ac-evidence.json"
    p.write_text(json.dumps({"phase": "x", "criteria": [], **extra}))
    return p


def _card(run="r1", sources=None):
    c = {"run": run}
    if sources is not None:
        c["sources"] = sources
    return c


def test_covered_paths_floor_plus_declared(tmp_path):
    p = _ev(tmp_path, freshness_sources=["scripts/a.py", "scripts/b.py"])
    got = freshness.covered_paths(p, "scripts/t.py::test_x")
    assert got == ["scripts/a.py", "scripts/b.py", "scripts/t.py"]
    # floor holds even with nothing declared
    assert freshness.covered_paths(_ev(tmp_path), "scripts/t.py::test_x") == ["scripts/t.py"]


def test_freshness_run_changed_is_not_fresh():
    ok, _ = freshness.is_fresh(_card("r1", {"a": "d"}), "r2", ["a"], {"a": "d"})
    assert ok is False


def test_freshness_declared_source_changed_is_stale():
    ok, _ = freshness.is_fresh(_card("r1", {"a": "d1"}), "r1", ["a"], {"a": "d2"})
    assert ok is False


def test_freshness_fresh_when_run_and_digests_match():
    ok, _ = freshness.is_fresh(_card("r1", {"a": "d"}), "r1", ["a"], {"a": "d"})
    assert ok is True


def test_card_without_sources_is_not_fresh():
    ok, _ = freshness.is_fresh(_card("r1"), "r1", ["a"], {"a": "d"})
    assert ok is False


def test_card_missing_a_covered_path_is_not_fresh():
    ok, _ = freshness.is_fresh(_card("r1", {"a": "d"}), "r1", ["a", "b"], {"a": "d", "b": "e"})
    assert ok is False


def test_depth_string_marks_transitive_unchecked():
    _, depth = freshness.is_fresh(_card("r", {"scripts/x.py": "d"}), "r",
                                  ["scripts/x.py"], {"scripts/x.py": "d"})
    assert "transitive deps NOT checked" in depth
    assert "scripts/x.py" in depth


def test_digest_absent_and_content(tmp_path):
    f = tmp_path / "f.txt"
    f.write_bytes(b"hi")
    d1 = freshness.digest(f)
    f.write_bytes(b"ho")
    assert freshness.digest(f) != d1
    assert freshness.digest(tmp_path / "gone") == "(absent)"
    assert freshness.revisions(tmp_path, ["f.txt", "gone"]) == {
        "f.txt": freshness.digest(f), "gone": "(absent)"}
