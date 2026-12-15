"""Tests for the rule-based audit (mph_agent.audit)."""

from __future__ import annotations

import json

from mph_agent.audit import audit, render_markdown, scan_parameters


def _check(report, name):
    matches = [c for c in report["checks"] if c["name"].startswith(name)]
    assert matches, f"no check named {name!r} in {[c['name'] for c in report['checks']]}"
    return matches[0]


def test_default_audit_passes(summary):
    report = audit(summary)
    assert report["passed"] is True
    inv = _check(report, "physics_inventory")
    assert inv["status"] == "info"
    assert any("tag=tds" in e for e in inv["evidence"])


def test_expect_physics_pass_and_fail(summary):
    ok = audit(summary, expect_physics=["tds"])
    assert ok["passed"] is True
    assert _check(ok, "expect_physics:tds")["status"] == "pass"

    bad = audit(summary, expect_physics=["electrostatics"])
    assert bad["passed"] is False
    c = _check(bad, "expect_physics:electrostatics")
    assert c["status"] == "fail"
    # evidence must state what *is* configured, not just that the want failed
    assert any("tds" in e for e in c["evidence"])


def test_forbid_op_ignores_savepoints(summary):
    # the fixture's savepoint decoy mentions adsorption variable metadata;
    # with savepoints excluded (default) the audit must NOT fail on it.
    ok = audit(summary, forbid_ops=["adsorption"])
    assert ok["passed"] is True
    c = _check(ok, "forbid_op:adsorption")
    assert c["status"] == "pass"
    assert any("savepoint" in e.lower() for e in c["evidence"])


def test_forbid_op_detects_configured_feature(summary):
    bad = audit(summary, forbid_ops=["Continuity"])
    assert bad["passed"] is False
    c = _check(bad, "forbid_op:Continuity")
    assert c["status"] == "fail"
    assert any("dcont1" in e for e in c["evidence"])


def test_require_feature(summary):
    ok = audit(summary, require_features=["NoFlux"], require_feature_physics="tds")
    assert ok["passed"] is True
    assert any("nflx1" in e for e in _check(ok, "require_feature:NoFlux")["evidence"])

    bad = audit(summary, require_features=["Adsorption"])
    assert bad["passed"] is False

    wrong_scope = audit(summary, require_features=["NoFlux"], require_feature_physics="ec")
    assert wrong_scope["passed"] is False


def test_parameter_scan(summary):
    scan = scan_parameters(summary)
    zero_names = {z["name"] for z in scan["zeros"]}
    assert "c_bulk" in zero_names
    ph_names = {p["name"] for p in scan["placeholders"]}
    assert "note_placeholder" in ph_names
    assert "informational" in scan["note"].lower()


def test_selection_warning_for_default_selection(summary):
    report = audit(summary)
    warns = _check(report, "selection_coverage")
    assert warns["status"] == "warning"
    assert any("fluid1" in w and "DEFAULT" in w for w in warns["evidence"])


def test_study_feature_evidence(summary):
    report = audit(summary)
    studies = _check(report, "study_features")
    assert any("Stationary" in e and "DISABLED" in e for e in studies["evidence"])
    assert any("Transient" in e and "enabled" in e for e in studies["evidence"])


def test_report_is_json_serializable(summary):
    report = audit(summary, expect_physics=["tds"], forbid_ops=["adsorption"])
    text = json.dumps(report, ensure_ascii=False)
    assert "expect_physics:tds" in text


def test_render_audit_markdown(summary):
    report = audit(summary, forbid_ops=["adsorption"])
    md = render_markdown(report)
    assert "# Model audit report" in md
    assert "**PASS**" in md
    assert "forbid_op:adsorption" in md