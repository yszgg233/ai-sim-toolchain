"""Command-line interface for the AI-assisted COMSOL toolkit.

Subcommands::

    mph-agent inspect MODEL.mph [--out report.md] [--json] [--include-savepoints]
    mph-agent search MODEL.mph PATTERN [-i] [--include-savepoints] [--max-hits N]
    mph-agent audit MODEL.mph [--expect-physics TAG]... [--forbid-op OP]...
                              [--require-feature OP]... [--physics TAG]
                              [--json] [--out report.md] [--include-savepoints]
    mph-agent probe MODEL.mph [--physics TAG] [--component TAG]
                             [--variables c1 c2 ...] [--domains 1 2 ...]
                             [--times 0 0.5 1] [--mesh TAG] [--dataset TAG]
                             [--geom TAG] [--cores N] [--json]

Exit codes::

    0  success
    1  runtime error (missing file, corrupt archive, MPh/COMSOL unavailable)
    2  audit ran but at least one expectation check FAILED
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from . import __version__
from .audit import audit, render_markdown as render_audit_markdown
from .mph_archive import (
    MphArchiveError,
    inspect_model,
    render_markdown,
    search_model,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_AUDIT_FAIL = 2


def _emit(text: str, out_path: str | None) -> None:
    if out_path:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"wrote {out_path}")
    else:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")


def _cmd_inspect(args: argparse.Namespace) -> int:
    summary = inspect_model(args.model, include_savepoints=args.include_savepoints)
    if args.json:
        # console JSON must stay pure ASCII (see README); --out files keep
        # real UTF-8 text.
        _emit(json.dumps(summary, ensure_ascii=args.out is None, indent=2), args.out)
    else:
        _emit(render_markdown(summary), args.out)
    return EXIT_OK


def _cmd_search(args: argparse.Namespace) -> int:
    result = search_model(
        args.model,
        args.pattern,
        ignorecase=args.ignorecase,
        include_savepoints=args.include_savepoints,
        max_hits=args.max_hits,
    )
    if args.json:
        # pure ASCII on the console (see README); search has no --out option
        print(json.dumps(result, ensure_ascii=True, indent=2))
        return EXIT_OK
    if not result["hits"]:
        print(f"no matches for {args.pattern!r} in scanned text members")
        ignored = result.get("savepoints_ignored") or []
        if ignored:
            print(f"-- savepoints ignored by default: {', '.join(ignored)} "
                  "(use --include-savepoints to search them)")
        return EXIT_OK
    for hit in result["hits"]:
        print(f"{hit['entry']}:{hit['line']}: {hit['text']}")
    print(f"-- {result['n_hits']} match(es)"
          + (" (truncated at --max-hits)" if result["truncated"] else ""))
    ignored = result.get("savepoints_ignored") or []
    if ignored:
        print(f"-- savepoints ignored by default: {', '.join(ignored)} "
              "(use --include-savepoints to search them)")
    return EXIT_OK


def _cmd_audit(args: argparse.Namespace) -> int:
    summary = inspect_model(args.model, include_savepoints=args.include_savepoints)
    report = audit(
        summary,
        expect_physics=args.expect_physics,
        forbid_ops=args.forbid_op,
        require_features=args.require_feature,
        require_feature_physics=args.physics,
    )
    if args.json:
        # console JSON must stay pure ASCII (see README); --out files keep
        # real UTF-8 text.
        _emit(json.dumps(report, ensure_ascii=args.out is None, indent=2), args.out)
    else:
        _emit(render_audit_markdown(report), args.out)
    verdict = "PASS" if report["passed"] else "FAIL"
    if args.out or args.json:
        # keep stdout machine-readable (report only)
        print(f"audit verdict: {verdict}", file=sys.stderr)
    else:
        print(f"audit verdict: {verdict}")
    return EXIT_OK if report["passed"] else EXIT_AUDIT_FAIL


def _cmd_probe(args: argparse.Namespace) -> int:
    from .probe_mph import MphUnavailableError, probe_model  # lazy: needs MPh

    try:
        result = probe_model(
            args.model,
            physics_tag=args.physics,
            component_tag=args.component,
            variables=args.variables,
            domains=[int(d) for d in args.domains],
            times=[float(t) for t in args.times],
            mesh_tag=args.mesh,
            dataset_tag=args.dataset,
            geom_tag=args.geom,
            cores=args.cores,
        )
    except MphUnavailableError as exc:
        print(f"probe unavailable: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # noqa: BLE001
        print(f"probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    # ensure_ascii=True keeps the JSON pure-ASCII so it cannot be mangled by
    # non-UTF8 console encodings on any platform.
    print(json.dumps(result, ensure_ascii=True, indent=2, default=str))
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mph-agent",
        description="AI-assisted COMSOL .mph inspection / audit / probe toolkit "
        "(offline XML first; live MPh probes optional).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("inspect", help="summarize a .mph archive (offline, read-only)")
    p.add_argument("model")
    p.add_argument("--out", help="write Markdown/JSON report to this file")
    p.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    p.add_argument("--include-savepoints", action="store_true",
                   help="also parse savepoint*.xml (built-in variable metadata; can be misleading)")
    p.set_defaults(func=_cmd_inspect)

    p = sub.add_parser("search", help="regex-search text members of a .mph archive")
    p.add_argument("model")
    p.add_argument("pattern")
    p.add_argument("-i", "--ignorecase", action="store_true")
    p.add_argument("--include-savepoints", action="store_true")
    p.add_argument("--max-hits", type=int, default=200)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_search)

    p = sub.add_parser("audit", help="rule-based audit with expectation checks")
    p.add_argument("model")
    p.add_argument("--expect-physics", action="append", default=[], metavar="TAG",
                   help="require a physics interface with this tag (exact match) or op "
                        "(case-insensitive substring match) (repeatable)")
    p.add_argument("--forbid-op", action="append", default=[], metavar="OP",
                   help="fail if any configured feature/interface tag or op contains this "
                        "string (case-insensitive SUBSTRING match — use specific keywords; "
                        "a short string like one letter matches almost anything) "
                        "(repeatable; savepoint metadata ignored by default)")
    p.add_argument("--require-feature", action="append", default=[], metavar="OP",
                   help="require a physics/geometry feature whose tag or op contains this "
                        "string (case-insensitive substring match) (repeatable)")
    p.add_argument("--physics", metavar="TAG",
                   help="scope --require-feature to this physics interface tag")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", help="write report to this file")
    p.add_argument("--include-savepoints", action="store_true")
    p.set_defaults(func=_cmd_audit)

    p = sub.add_parser("probe", help="LIVE read-only probe via MPh (COMSOL required)")
    p.add_argument("model")
    p.add_argument("--physics", help="restrict to this physics interface tag")
    p.add_argument("--component", help="restrict to this component tag")
    p.add_argument("--variables", nargs="*", default=[],
                   help="variable names to integrate / min / max (e.g. c1 c2)")
    p.add_argument("--domains", nargs="*", default=[], help="domain numbers to integrate over")
    p.add_argument("--times", nargs="*", default=[], help="evaluation times")
    p.add_argument("--mesh", help="mesh tag (default: discovered)")
    p.add_argument("--dataset", help="dataset tag (default: first discovered)")
    p.add_argument("--geom", help="geometry tag (default: first discovered)")
    p.add_argument("--cores", type=int, help="COMSOL cores for the session")
    p.add_argument("--json", action="store_true", help="(accepted; JSON is the default output)")
    p.set_defaults(func=_cmd_probe)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except MphArchiveError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())