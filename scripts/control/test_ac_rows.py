import json

import pytest

import ac_rows


def _write(tmp_path, phase, criteria):
    p = tmp_path / "ac-evidence.json"
    p.write_text(json.dumps({"phase": phase, "criteria": criteria}))
    return p


def test_oracle_rows_returns_runnable_oracle_rows(tmp_path):
    p = _write(tmp_path, "demo", [
        {"id": "demo:AC1", "status": "oracle", "run": "pytest x::a"},
        {"id": "demo:AC2", "status": "oracle"},
        {"id": "demo:AC3", "status": "excluded"},
    ])
    rows = ac_rows.oracle_rows(p)
    assert rows == [("demo:AC1", 1, "pytest x::a"), ("demo:AC2", 2, None)]


def test_excluded_rows_never_returned(tmp_path):
    p = _write(tmp_path, "demo", [{"id": "demo:AC1", "status": "excluded", "run": "nope"}])
    assert ac_rows.oracle_rows(p) == []


def test_missing_file_is_empty(tmp_path):
    assert ac_rows.oracle_rows(tmp_path / "nope.json") == []
    assert ac_rows.has_oracle_rows(tmp_path / "nope.json") is False


def test_has_oracle_rows_predicate(tmp_path):
    p = _write(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle", "run": "x"}])
    assert ac_rows.has_oracle_rows(p) is True
    q = _write(tmp_path, "demo", [{"id": "demo:AC1", "status": "excluded"}])
    assert ac_rows.has_oracle_rows(q) is False


def test_k_parsed_from_ac_id(tmp_path):
    p = _write(tmp_path, "demo", [
        {"id": "demo:AC1", "status": "oracle", "run": "x"},
        {"id": "demo:AC10", "status": "oracle", "run": "y"},
    ])
    rows = ac_rows.oracle_rows(p)
    assert [r[1] for r in rows] == [1, 10]


def test_malformed_ac_id_raises(tmp_path):
    p = _write(tmp_path, "demo", [{"id": "not-an-ac-id", "status": "oracle", "run": "x"}])
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)


def test_phase_prefix_mismatch_raises(tmp_path):
    # id prefix (other) disagrees with the file's phase field (demo) -> loud refusal.
    p = _write(tmp_path, "demo", [{"id": "other:AC1", "status": "oracle", "run": "x"}])
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)


def test_corrupt_json_raises(tmp_path):
    p = tmp_path / "ac-evidence.json"
    p.write_text("{not json")
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)


def test_leading_zero_ac_id_raises(tmp_path):
    # review #4: AC01 and AC1 must not both map to k=1 (card-id collision) -> AC01 is malformed.
    p = _write(tmp_path, "demo", [{"id": "demo:AC01", "status": "oracle", "run": "x"}])
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)


def test_non_dict_json_raises(tmp_path):
    # review #3: a non-object top level / non-object row must raise AcRowError, not AttributeError.
    p = tmp_path / "ac-evidence.json"
    p.write_text("[1, 2, 3]")
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)
    q = tmp_path / "q.json"
    q.write_text('{"phase": "demo", "criteria": ["notadict"]}')
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(q)


def test_non_string_run_raises(tmp_path):
    # the run-type branch now has its own coverage (a non-string run is refused).
    p = _write(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle", "run": 123}])
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows(p)


#  ---- oracle_rows split into unit-testable helpers ----

def test_load_criteria_returns_criteria_and_phase(tmp_path):
    p = _write(tmp_path, "demo", [{"id": "demo:AC1", "status": "oracle", "run": "x"}])
    criteria, phase = ac_rows._load_criteria(p)
    assert phase == "demo"
    assert criteria == [{"id": "demo:AC1", "status": "oracle", "run": "x"}]


def test_load_criteria_top_level_not_object_raises(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("[1, 2]")
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._load_criteria(p)


def test_load_criteria_criteria_not_list_raises(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('{"phase": "demo", "criteria": {"not": "a list"}}')
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._load_criteria(p)


def test_load_criteria_unreadable_raises(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{not json")
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._load_criteria(p)


def test_parse_oracle_row_valid_returns_tuple(tmp_path):
    assert ac_rows._parse_oracle_row(
        {"id": "demo:AC2", "status": "oracle", "run": "cmd"}, "demo") == ("demo:AC2", 2, "cmd")


def test_parse_oracle_row_non_oracle_returns_none(tmp_path):
    assert ac_rows._parse_oracle_row({"id": "demo:AC1", "status": "excluded"}, "demo") is None
    assert ac_rows._parse_oracle_row({"id": "demo:AC1"}, "demo") is None


def test_parse_oracle_row_non_dict_raises(tmp_path):
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._parse_oracle_row("notadict", "demo")


def test_parse_oracle_row_malformed_id_raises(tmp_path):
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._parse_oracle_row({"id": "nope", "status": "oracle"}, "demo")


def test_parse_oracle_row_phase_mismatch_raises(tmp_path):
    with pytest.raises(ac_rows.AcRowError):
        ac_rows._parse_oracle_row({"id": "other:AC1", "status": "oracle"}, "demo")


def test_parse_oracle_row_no_file_phase_accepts_any_prefix(tmp_path):
    # file_phase None (no top-level phase) -> the prefix check is skipped, any phase token is kept.
    assert ac_rows._parse_oracle_row(
        {"id": "anything:AC1", "status": "oracle"}, None) == ("anything:AC1", 1, None)


# --- carrier + class surfaced, proof command derived ---

def test_oracle_rows_v2_surfaces_carrier_and_class(tmp_path):
    p = _write(tmp_path, "demo2", [
        {"id": "demo2:AC1", "status": "oracle", "class": "tracked-suite",
         "carrier": "scripts/test_x.py::test_y", "run": "bash run.sh"},
        {"id": "demo2:AC2", "status": "oracle"},
        {"id": "demo2:AC3", "status": "excluded", "class": "pin", "carrier": "a.md"},
    ])
    assert ac_rows.oracle_rows_v2(p) == [
        ("demo2:AC1", 1, "bash run.sh", "scripts/test_x.py::test_y", "tracked-suite"),
        ("demo2:AC2", 2, None, None, None),
    ]


def test_oracle_rows_v2_missing_file_is_empty(tmp_path):
    assert ac_rows.oracle_rows_v2(tmp_path / "nope.json") == []


def test_oracle_rows_v2_non_string_carrier_raises(tmp_path):
    p = _write(tmp_path, "demo2", [{"id": "demo2:AC1", "status": "oracle", "carrier": 5}])
    with pytest.raises(ac_rows.AcRowError):
        ac_rows.oracle_rows_v2(p)


def test_derive_command_pytest_node():
    assert ac_rows.derive_command("scripts/test_x.py::test_y", "tracked-suite", None) == (
        "python -m pytest scripts/test_x.py::test_y", "pytest")


def test_derive_command_py_path_mutant_killed():
    assert ac_rows.derive_command("scripts/test_x.py", "mutant-killed", None) == (
        "python -m pytest scripts/test_x.py", "pytest")


def test_derive_command_explicit_run_wins():
    assert ac_rows.derive_command("scripts/test_x.py::test_y", "tracked-suite", "bash run.sh") == (
        "bash run.sh", "explicit")


def test_pin_carrier_typed_fallback():
    assert ac_rows.derive_command("docs/thing.md", "pin", None) == (None, "fallback")


def test_derive_command_non_pytest_class_is_fallback():
    for klass in ("local-only", "ci_unreachable_carrier", None):
        assert ac_rows.derive_command("scripts/test_x.py::t", klass, None) == (None, "fallback")


def test_derive_command_unparseable_carrier_is_fallback():
    for carrier in ("", None, "docs/thing.md", "no-sep"):
        assert ac_rows.derive_command(carrier, "tracked-suite", None) == (None, "fallback")


def test_derive_command_shell_metachar_carrier_is_fallback():
    for carrier in ("a.py::t; rm -rf x", "a.py::t | cat", "a.py::t`x`", "a.py::$(x)", "a.py::t\n"):
        assert ac_rows.derive_command(carrier, "tracked-suite", None) == (None, "fallback")


def test_oracle_rows_unchanged(tmp_path):
    p = _write(tmp_path, "demo2", [
        {"id": "demo2:AC1", "status": "oracle", "class": "tracked-suite",
         "carrier": "a.py::t", "run": "x"},
        {"id": "demo2:AC2", "status": "oracle"},
    ])
    assert ac_rows.oracle_rows(p) == [("demo2:AC1", 1, "x"), ("demo2:AC2", 2, None)]
