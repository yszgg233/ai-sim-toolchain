#!/usr/bin/env python3
"""Generic LIVE read-only MPh probe template (requires COMSOL + MPh).

Nothing is hardcoded: components, physics interfaces, datasets, meshes and
geometry tags are discovered from the loaded model; variables / domains /
times come from CLI arguments.

Usage::

    python examples/probe_template.py /path/to/model.mph \
        --variables c1 c2 --times 0 0.5 1 [--domains 1 2] [--physics tds]

The .mph file is opened read-only in a COMSOL session; temporary numerical
evaluation features are removed after probing. The file on disk is never
modified. If MPh/COMSOL are unavailable the script exits with a clear
message instead of a traceback.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from mph_agent.probe_mph import MphUnavailableError, probe_model  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("model", help="path to .mph (opened read-only)")
    ap.add_argument("--physics", help="restrict feature enumeration to this interface tag")
    ap.add_argument("--component", help="restrict to this component tag (default: all)")
    ap.add_argument("--variables", nargs="*", default=[], help="e.g. c1 c2")
    ap.add_argument("--domains", nargs="*", type=int, default=[],
                    help="domain numbers (default: all)")
    ap.add_argument("--times", nargs="*", type=float, default=[],
                    help="evaluation times, e.g. 0 0.5 1")
    ap.add_argument("--mesh", help="mesh tag (default: discovered)")
    ap.add_argument("--dataset", help="dataset tag (default: first discovered)")
    ap.add_argument("--geom", help="geometry tag (default: first discovered)")
    ap.add_argument("--cores", type=int, help="COMSOL cores for the session")
    ap.add_argument("--out", help="also write JSON report to this file")
    args = ap.parse_args(argv)

    try:
        result = probe_model(
            args.model,
            physics_tag=args.physics,
            component_tag=args.component,
            variables=args.variables,
            domains=args.domains,
            times=args.times,
            mesh_tag=args.mesh,
            dataset_tag=args.dataset,
            geom_tag=args.geom,
            cores=args.cores,
        )
    except MphUnavailableError as exc:
        print(f"probe unavailable: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 — same clean-error contract as the CLI
        print(f"probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    # ensure_ascii=True: pure-ASCII JSON, immune to console encoding issues.
    text = json.dumps(result, ensure_ascii=True, indent=2, default=str)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"\nwrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())