#!/usr/bin/env python3
"""Offline example: inspect + audit the synthetic fixture (no COMSOL needed).

Run from the repository root::

    python examples/example_inspect.py

The fixture ``tests/fixtures/synthetic_model.mph`` is handwritten and fully
synthetic; it exists so this example (and the test-suite) can run anywhere.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from mph_agent.audit import audit, render_markdown as render_audit_markdown  # noqa: E402
from mph_agent.mph_archive import inspect_model, render_markdown  # noqa: E402

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "synthetic_model.mph"


def main() -> int:
    if not FIXTURE.exists():
        print(f"fixture missing: {FIXTURE}", file=sys.stderr)
        print("regenerate with: python tests/fixtures/build_fixture.py", file=sys.stderr)
        return 1

    # 1) Offline parse (read-only ZIP access)
    summary = inspect_model(str(FIXTURE))

    print("== Physics interfaces ==")
    for it in summary["physics_interfaces"]:
        print(f"  tag={it['tag']} op={it['op']} component={it['component']}")

    print("\n== Physics features ==")
    for f in summary["physics_features"]:
        state = "DISABLED" if f["disabled"] else "enabled"
        nsel = sum(s.get("n_entities", 0) for s in f["selections"])
        print(f"  [{state}] {f['parent']}/{f['tag']} op={f['op']} selections~{nsel} entities")

    print("\n== Global parameters ==")
    for p in summary["global_parameters"]:
        print(f"  {p['name']} = {p['value']}")

    print("\n== Studies ==")
    for sf in summary["study_features"]:
        state = "DISABLED" if sf["disabled"] else "enabled"
        print(f"  study={sf['study']} {sf['tag']} op={sf['op']} [{state}]")

    # 2) Rule-based audit with expectation checks
    report = audit(
        summary,
        expect_physics=["tds"],
        forbid_ops=["adsorption"],
        require_features=["NoFlux"],
        require_feature_physics="tds",
    )
    print("\n== Audit verdict ==")
    for c in report["checks"]:
        if c["name"].startswith(("expect", "forbid", "require")):
            print(f"  {c['name']}: {c['status'].upper()}")
    print(f"  overall: {'PASS' if report['passed'] else 'FAIL'}")

    # 3) Write full reports to a temp dir (keep the repo clean)
    with tempfile.TemporaryDirectory(prefix="mph_agent_example_") as td:
        md_path = Path(td) / "inspect_report.md"
        md_path.write_text(render_markdown(summary), encoding="utf-8")
        audit_path = Path(td) / "audit_report.md"
        audit_path.write_text(render_audit_markdown(report), encoding="utf-8")
        print(f"\nfull Markdown reports written to temp dir: {td}")
        print("(inspect_report.md, audit_report.md)")

    # 4) JSON-serializable proof
    json.dumps(summary)
    json.dumps(report)
    print("summary + audit report are JSON-serializable: OK")
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())