"""Shared pytest fixtures.

The synthetic ``.mph`` fixture ships pre-built in ``tests/fixtures/``;
if it is missing (e.g. after a clean checkout that excludes ``*.mph``),
the tests regenerate it with ``build_fixture.py`` so the suite is
self-healing.  The fixture is handwritten and fully synthetic — it
contains no real model data.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"
FIXTURE_PATH = FIXTURE_DIR / "synthetic_model.mph"


@pytest.fixture(scope="session")
def fixture_path() -> str:
    if not FIXTURE_PATH.exists():
        sys.path.insert(0, str(FIXTURE_DIR))
        try:
            import build_fixture

            build_fixture.build(FIXTURE_PATH)
        finally:
            sys.path.pop(0)
    return str(FIXTURE_PATH)


@pytest.fixture(scope="session")
def summary(fixture_path: str) -> dict:
    from mph_agent.mph_archive import inspect_model

    return inspect_model(fixture_path)