"""Tests for the CLI (mph_agent.cli): subcommands and exit codes."""

from __future__ import annotations

import json

import pytest

from mph_agent import cli


def test_inspect_markdown(fixture_path, capsys):
    rc = cli.main(["inspect", fixture_path])
    assert rc == 0
    out = capsys.readouterr().out
    assert "tds" in out
    assert "Physics interfaces" in out


def test_inspect_json(fixture_path, capsys):
    rc = cli.main(["inspect", fixture_path, "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["physics_interfaces"] == 1
    assert data["modelinfo"]["comsol_version"] == "6.0.0.318"


def test_inspect_out_file(fixture_path, tmp_path, capsys):
    out = tmp_path / "report.md"
    rc = cli.main(["inspect", fixture_path, "--out", str(out)])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "# COMSOL .mph inspection report" in text


def test_inspect_missing_file(capsys):
    rc = cli.main(["inspect", "no_such_file.mph"])
    assert rc == 1
    assert "error" in capsys.readouterr().err


def test_search_cli(fixture_path, capsys):
    rc = cli.main(["search", fixture_path, "tag=\"tds\""])
    assert rc == 0
    out = capsys.readouterr().out
    assert "dmodel.xml:" in out
    assert "match(es)" in out


def test_search_cli_no_match(fixture_path, capsys):
    rc = cli.main(["search", fixture_path, "zzz_no_such_thing"])
    assert rc == 0
    assert "no matches" in capsys.readouterr().out


def test_search_cli_savepoints_hidden_by_default(fixture_path, capsys):
    rc = cli.main(["search", fixture_path, "adsorption"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "no matches" in out
    assert "savepoints ignored" in out


def test_audit_cli_pass(fixture_path, capsys):
    rc = cli.main(
        ["audit", fixture_path, "--expect-physics", "tds", "--forbid-op", "adsorption"]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "PASS" in out


def test_audit_cli_fail_exit_code(fixture_path, capsys):
    rc = cli.main(["audit", fixture_path, "--expect-physics", "electrostatics"])
    assert rc == 2  # distinct exit code for failed expectation
    out = capsys.readouterr().out
    assert "FAIL" in out


def test_audit_cli_json(fixture_path, capsys):
    rc = cli.main(["audit", fixture_path, "--json"])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["passed"] is True


def test_probe_cli_clear_error_without_mph(fixture_path, capsys, monkeypatch):
    import mph_agent.probe_mph as probe_mod

    def _blocked(name):
        raise ImportError("simulated: mph not installed")

    monkeypatch.setattr(probe_mod, "_import_module", _blocked)
    rc = cli.main(["probe", fixture_path])
    assert rc == 1
    err = capsys.readouterr().err
    assert "probe unavailable" in err
    assert "MPh" in err


def test_build_parser_has_subcommands():
    parser = cli.build_parser()
    # every documented subcommand parses
    assert parser.parse_args(["inspect", "m.mph"]).command == "inspect"
    assert parser.parse_args(["search", "m.mph", "x"]).command == "search"
    assert parser.parse_args(["audit", "m.mph"]).command == "audit"
    args = parser.parse_args(
        ["probe", "m.mph", "--variables", "c1", "--times", "0", "1", "--domains", "1"]
    )
    assert args.variables == ["c1"]
    assert args.times == ["0", "1"]