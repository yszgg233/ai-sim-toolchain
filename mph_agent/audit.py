"""Rule-based, evidence-first audit of an inspected COMSOL model.

The audit works purely on the dict produced by
:func:`mph_agent.mph_archive.inspect_model` (i.e. on the *saved XML
state*, not a live session).  It is intentionally conservative:

* Expectation checks (``--expect-physics`` / ``--forbid-op`` /
  ``--require-feature``) produce ``pass`` / ``fail`` verdicts with the
  exact evidence lines that justify them.  Matching is case-insensitive:
  ``--expect-physics`` compares the tag *exactly* and the op as a
  *substring*; ``--forbid-op`` / ``--require-feature`` substring-match
  both tag and op — use specific keywords, because short strings (e.g. a
  single letter) match almost any model.
* Everything else (inventory, selection coverage, parameter scan) is
  *informational* and never fails an audit on its own — XML state can
  legitimately differ from runtime state, and "no explicit entity list"
  usually encodes COMSOL's *default* selection (all entities of that
  dimension), not an empty one.

Labels are not evidence: a model's filename or a feature's display name
may claim physics that the feature tree does not contain.  Verdicts here
are based on configured features, operators and parameters only.
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Sequence

__all__ = ["audit", "render_markdown", "scan_parameters"]

#: Values that look like placeholders rather than physical settings.
_PLACEHOLDER_RE = re.compile(
    r"^(test|tests|xxx+|todo|tbd|placeholder|aaa+|example|sample|dummy|"
    r"foo|bar|baz|tmp|temp|asdf|qwe+|changeme|n/a|na)$",
    re.IGNORECASE,
)

STATUS_INFO = "info"
STATUS_WARNING = "warning"
STATUS_PASS = "pass"
STATUS_FAIL = "fail"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value]


def _to_float(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value.split(",")[0].strip())
    except (TypeError, ValueError):
        return None


def _feature_line(kind: str, f: dict[str, Any]) -> str:
    state = "DISABLED" if f.get("disabled") else "enabled"
    return (
        f"{kind} tag={f.get('tag')} op={f.get('op')} name={f.get('name')!r} "
        f"[{state}] physics={f.get('parent') or f.get('component') or '-'}"
    )


def scan_parameters(summary: dict[str, Any]) -> dict[str, Any]:
    """Informational scan of numeric parameters.

    Flags (a) values that decode to zero and (b) values that look like
    placeholder text.  These are *hints for human review*, not errors:
    zero may be intentional (e.g. velocity set to 0), and COMSOL default
    values are often round numbers.
    """
    zeros: list[dict[str, Any]] = []
    placeholders: list[dict[str, Any]] = []

    def consider(source: str, owner: str, name: str | None, value: str | None) -> None:
        if name is None:
            return
        v = (value or "").strip()
        num = _to_float(v)
        entry = {"source": source, "owner": owner, "name": name, "value": v}
        if num is not None and num == 0.0:
            zeros.append(entry)
        elif _PLACEHOLDER_RE.match(v):
            placeholders.append(entry)

    for p in summary.get("global_parameters") or []:
        consider("global", "model", p.get("name"), p.get("value"))
    for kind, key in (
        ("physics_feature", "physics_features"),
        ("material", "materials"),
        ("geometry_feature", "geometry_features"),
        ("mesh_feature", "mesh_features"),
    ):
        for f in summary.get(key) or []:
            owner = f"{f.get('tag') or f.get('op') or '?'}"
            for p in f.get("params") or []:
                consider(kind, owner, p.get("name"), p.get("value"))
    for sf in summary.get("study_features") or []:
        for p in sf.get("params") or []:
            consider("study_feature", sf.get("tag") or "?", p.get("name"), p.get("value"))

    return {
        "zeros": zeros,
        "placeholders": placeholders,
        "note": (
            "Informational only: zero values may be intentional "
            "(e.g. explicitly disabled flow) and round numbers are often "
            "COMSOL defaults. Review before drawing conclusions."
        ),
    }


def _selection_warnings(summary: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    sources = [
        ("physics_feature", summary.get("physics_features") or []),
        ("material", summary.get("materials") or []),
    ]
    for kind, feats in sources:
        for f in feats:
            for s in f.get("selections") or []:
                if not s.get("has_entity_list"):
                    warnings.append(
                        f"{kind} tag={f.get('tag')} op={f.get('op')}: selection "
                        f"{s.get('name')} (selType={s.get('sel_type')}) has no explicit "
                        "entity list — in COMSOL XML this usually encodes the DEFAULT "
                        "selection (all entities of that dimension), not an empty one. "
                        "Verify coverage with a live MPh probe."
                    )
                elif s.get("n_entities") == 0:
                    warnings.append(
                        f"{kind} tag={f.get('tag')} op={f.get('op')}: selection "
                        f"{s.get('name')} explicitly lists 0 entities — the feature may "
                        "apply to nothing."
                    )
    return warnings


# ---------------------------------------------------------------------------
# expectation checks
# ---------------------------------------------------------------------------


def _check_expect_physics(summary: dict[str, Any], expected: Sequence[str]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    interfaces = summary.get("physics_interfaces") or []
    for want in expected:
        w = want.lower()
        evidence = []
        for it in interfaces:
            tag = (it.get("tag") or "").lower()
            op = (it.get("op") or "").lower()
            if w == tag or w in op:
                evidence.append(
                    f"physics interface tag={it.get('tag')} op={it.get('op')} "
                    f"name={it.get('name')!r} component={it.get('component')}"
                )
        checks.append(
            {
                "name": f"expect_physics:{want}",
                "status": STATUS_PASS if evidence else STATUS_FAIL,
                "evidence": evidence
                or [
                    "no physics interface tag/op matches "
                    f"{want!r}; configured interfaces: "
                    + (", ".join(str(it.get("tag")) for it in interfaces) or "<none>")
                ],
            }
        )
    return checks


def _check_forbid_op(summary: dict[str, Any], forbidden: Sequence[str]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for bad in forbidden:
        b = bad.lower()
        evidence = []
        for it in summary.get("physics_interfaces") or []:
            hay = f"{it.get('tag') or ''} {it.get('op') or ''}".lower()
            if b in hay:
                evidence.append(f"physics interface tag={it.get('tag')} op={it.get('op')}")
        for f in summary.get("physics_features") or []:
            hay = f"{f.get('tag') or ''} {f.get('op') or ''}".lower()
            if b in hay:
                evidence.append(_feature_line("physics_feature", f))
        for f in summary.get("geometry_features") or []:
            hay = f"{f.get('tag') or ''} {f.get('op') or ''}".lower()
            if b in hay:
                evidence.append(_feature_line("geometry_feature", f))
        checks.append(
            {
                "name": f"forbid_op:{bad}",
                "status": STATUS_FAIL if evidence else STATUS_PASS,
                "evidence": evidence
                or [
                    f"no configured physics/geometry feature or interface matches {bad!r} "
                    "(savepoint*.xml built-in variable metadata is ignored by default; "
                    "re-run with --include-savepoints if you want to see those hits)"
                ],
            }
        )
    return checks


def _check_require_feature(
    summary: dict[str, Any], required: Sequence[str], physics_tag: str | None
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    features = summary.get("physics_features") or []
    geom_features = summary.get("geometry_features") or []
    if physics_tag:
        pt = physics_tag.lower()
        features = [f for f in features if (f.get("parent") or "").lower() == pt]
    for want in required:
        w = want.lower()
        evidence = []
        for f in features:
            if w in (f.get("tag") or "").lower() or w in (f.get("op") or "").lower():
                evidence.append(_feature_line("physics_feature", f))
        for f in geom_features:
            if w in (f.get("tag") or "").lower() or w in (f.get("op") or "").lower():
                evidence.append(_feature_line("geometry_feature", f))
        scope = f" (scoped to physics={physics_tag})" if physics_tag else ""
        checks.append(
            {
                "name": f"require_feature:{want}{scope}",
                "status": STATUS_PASS if evidence else STATUS_FAIL,
                "evidence": evidence
                or [
                    f"no physics/geometry feature with tag or op matching {want!r}{scope}; "
                    "a matching *variable name* in savepoint metadata would NOT satisfy this check"
                ],
            }
        )
    return checks


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------


def audit(
    summary: dict[str, Any],
    *,
    expect_physics: Iterable[str] = (),
    forbid_ops: Iterable[str] = (),
    require_features: Iterable[str] = (),
    require_feature_physics: str | None = None,
) -> dict[str, Any]:
    """Run the rule-based audit on an :func:`inspect_model` summary.

    Returns a JSON-serializable report::

        {
          "model": ..., "checks": [...], "param_scan": {...},
          "selection_warnings": [...], "passed": bool,
        }

    ``passed`` is False iff any *expectation* check failed; informational
    sections never flip it.
    """
    checks: list[dict[str, Any]] = []

    interfaces = summary.get("physics_interfaces") or []
    checks.append(
        {
            "name": "physics_inventory",
            "status": STATUS_INFO,
            "evidence": [
                f"tag={it.get('tag')} op={it.get('op')} name={it.get('name')!r} "
                f"component={it.get('component')}"
                for it in interfaces
            ]
            or ["no physics interfaces found in dmodel.xml"],
        }
    )

    study_feats = summary.get("study_features") or []
    checks.append(
        {
            "name": "study_features",
            "status": STATUS_INFO,
            "evidence": [
                f"study={sf.get('study')} tag={sf.get('tag')} op={sf.get('op')} "
                + ("DISABLED" if sf.get("disabled") else "enabled")
                for sf in study_feats
            ]
            or ["no study steps found"],
        }
    )

    checks.extend(_check_expect_physics(summary, _as_list(expect_physics)))
    checks.extend(_check_forbid_op(summary, _as_list(forbid_ops)))
    checks.extend(
        _check_require_feature(summary, _as_list(require_features), require_feature_physics)
    )

    selection_warnings = _selection_warnings(summary)
    checks.append(
        {
            "name": "selection_coverage",
            "status": STATUS_WARNING if selection_warnings else STATUS_INFO,
            "evidence": selection_warnings
            or ["no selection-coverage caveats detected"],
        }
    )
    param_scan = scan_parameters(summary)
    checks.append(
        {
            "name": "parameter_scan",
            "status": STATUS_INFO,
            "evidence": [
                f"zero: {z['source']} {z['owner']} {z['name']}={z['value']}"
                for z in param_scan["zeros"][:40]
            ]
            + [
                f"placeholder-looking: {p['source']} {p['owner']} {p['name']}={p['value']}"
                for p in param_scan["placeholders"][:40]
            ]
            or ["no zero/placeholder-looking parameter values found"],
        }
    )

    passed = all(c["status"] != STATUS_FAIL for c in checks)
    return {
        "model": (summary.get("model") or {}).get("name"),
        "source": (summary.get("source") or {}).get("path"),
        "checks": checks,
        "param_scan": param_scan,
        "selection_warnings": selection_warnings,
        "passed": passed,
    }


def render_markdown(report: dict[str, Any]) -> str:
    """Render an :func:`audit` report as Markdown."""
    lines = ["# Model audit report", ""]
    lines.append(f"- Model: {report.get('model')}")
    lines.append(f"- Source: `{report.get('source')}`")
    lines.append(f"- Overall: **{'PASS' if report.get('passed') else 'FAIL'}**")
    lines.append("")
    lines.append("## Checks")
    lines.append("")
    for c in report.get("checks") or []:
        lines.append(f"### {c['name']} — {c['status'].upper()}")
        lines.append("")
        for ev in c.get("evidence") or []:
            lines.append(f"- {ev}")
        lines.append("")
    warns = report.get("selection_warnings") or []
    if warns:
        lines.append("## Selection coverage caveats")
        lines.append("")
        for w in warns:
            lines.append(f"- {w}")
        lines.append("")
    scan = report.get("param_scan") or {}
    if scan.get("zeros") or scan.get("placeholders"):
        lines.append("## Parameter scan (informational)")
        lines.append("")
        lines.append(scan.get("note", ""))
        lines.append("")
        for z in scan.get("zeros") or []:
            lines.append(f"- zero value: {z['source']} `{z['owner']}` {z['name']} = {z['value']}")
        for p in scan.get("placeholders") or []:
            lines.append(
                f"- placeholder-looking: {p['source']} `{p['owner']}` {p['name']} = {p['value']}"
            )
        lines.append("")
    return "\n".join(lines)