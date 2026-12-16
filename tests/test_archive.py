"""Tests for offline .mph archive parsing (mph_agent.mph_archive)."""

from __future__ import annotations

import json

import pytest

from mph_agent.mph_archive import (
    MphArchive,
    MphArchiveError,
    inspect_model,
    render_markdown,
    search_model,
)


def test_entries_and_savepoint_filtering(fixture_path):
    with MphArchive(fixture_path) as a:
        assert "modelinfo.xml" in a.entries
        assert "dmodel.xml" in a.entries
        assert "savepoint1/savepoint.xml" in a.entries
        # savepoints filtered by default
        assert "savepoint1/savepoint.xml" not in a.member_entries()
        assert a.savepoint_members() == ["savepoint1/savepoint.xml"]
    with MphArchive(fixture_path, include_savepoints=True) as a:
        assert "savepoint1/savepoint.xml" in a.member_entries()


def test_missing_file_raises():
    with pytest.raises(MphArchiveError):
        MphArchive("does_not_exist.mph")


def test_not_a_zip_raises(tmp_path):
    bogus = tmp_path / "bogus.mph"
    bogus.write_text("this is not a zip", encoding="utf-8")
    with pytest.raises(MphArchiveError):
        MphArchive(str(bogus))


def test_modelinfo(summary):
    mi = summary["modelinfo"]
    assert mi["present"] is True
    assert mi["comsol_version"] == "6.0.0.318"
    assert "Transport_of_Diluted_Species" in mi["physics_hint"]
    assert mi["geometry"] == [{"tag": "geom1", "dimension": "3"}]
    # personal/author fields must NOT be extracted
    assert "author" not in mi


def test_physics_interfaces(summary):
    interfaces = summary["physics_interfaces"]
    assert len(interfaces) == 1
    it = interfaces[0]
    assert it["tag"] == "tds"
    assert it["op"] == "TransportOfDilutedSpecies"
    assert it["component"] == "comp1"


def test_physics_features_and_disabled_flags(summary):
    feats = {f["tag"]: f for f in summary["physics_features"]}
    assert set(feats) == {"fluid1", "nflx1", "init1", "dcont1"}
    assert feats["dcont1"]["disabled"] is True
    assert feats["fluid1"]["disabled"] is False
    # parent physics context resolved
    assert all(f["parent"] == "tds" for f in summary["physics_features"])


def test_param_decoding(summary):
    feats = {f["tag"]: f for f in summary["physics_features"]}
    params = {p["name"]: p for p in feats["fluid1"]["params"]}
    assert params["DF_c1"]["value"] == "userdef"
    assert params["DF_c1_val"]["value"] == "1e-10[m^2/s], 0, 0, 0"
    assert params["DF_c1_val"]["raw"].startswith("9|1,")


def test_global_parameters(summary):
    params = {p["name"]: p["value"] for p in summary["global_parameters"]}
    assert params["D0"] == "1e-9[m^2/s]"
    assert params["c_bulk"] == "0"
    assert params["note_placeholder"] == "test"


def test_material_selection_entity_count(summary):
    mats = {m["tag"]: m for m in summary["materials"]}
    assert "mat1" in mats
    sel = mats["mat1"]["selections"][0]
    assert sel["has_entity_list"] is True
    assert sel["n_entities"] == 1


def test_default_selection_has_no_entity_list(summary):
    feats = {f["tag"]: f for f in summary["physics_features"]}
    sel = feats["fluid1"]["selections"][0]
    # no explicit entity list -> COMSOL default (all entities of the dim),
    # which the parser must report as such, not as "0 entities"
    assert sel["has_entity_list"] is False
    assert "n_entities" not in sel


def test_feature_explicit_selection(summary):
    feats = {f["tag"]: f for f in summary["physics_features"]}
    sel = feats["nflx1"]["selections"][0]
    assert sel["has_entity_list"] is True
    assert sel["n_entities"] == 2


def test_geometry_and_mesh(summary):
    geotags = {g["tag"] for g in summary["geometry_features"]}
    assert {"blk1", "cyl1"} <= geotags
    assert summary["geometry_sequences"][0]["tag"] == "geom1"
    assert summary["mesh_sequences"][0]["tag"] == "mesh1"
    meshtags = {m["tag"] for m in summary["mesh_features"]}
    assert {"size", "ftet1"} <= meshtags
    blk = next(g for g in summary["geometry_features"] if g["tag"] == "blk1")
    pnames = {p["name"] for p in blk["params"]}
    assert {"depth", "width", "height"} == pnames


def test_studies_and_solver(summary):
    assert summary["studies"][0]["tag"] == "std1"
    steps = {s["tag"]: s for s in summary["study_features"]}
    assert steps["stat"]["op"] == "Stationary"
    assert steps["stat"]["disabled"] is True
    assert steps["time"]["op"] == "Transient"
    assert steps["time"]["disabled"] is False
    assert steps["time"]["study"] == "std1"
    assert summary["solver_sequences"][0]["tag"] == "sol1"
    assert len(summary["solver_features"]) == 4


def test_model_scalars(summary):
    assert summary["model"]["name"] == "synthetic_fixture.mph"
    assert "synthetic fixture" in summary["model"]["comsol_version"]
    assert summary["model"]["base_system"] == "SI"


def test_summary_is_json_serializable(summary):
    text = json.dumps(summary, ensure_ascii=False)
    assert "tds" in text


def test_search_ignores_savepoints_by_default(fixture_path):
    result = search_model(fixture_path, "adsorption")
    assert result["n_hits"] == 0
    assert result["savepoints_ignored"] == ["savepoint1/savepoint.xml"]


def test_search_finds_savepoint_when_included(fixture_path):
    result = search_model(fixture_path, "adsorption", include_savepoints=True)
    assert result["n_hits"] > 0
    entries = {h["entry"] for h in result["hits"]}
    assert entries == {"savepoint1/savepoint.xml"}
    assert all(h["line"] > 0 for h in result["hits"])


def test_search_in_dmodel(fixture_path):
    result = search_model(fixture_path, r'tag="tds"')
    assert result["n_hits"] >= 1
    assert all(h["entry"] == "dmodel.xml" for h in result["hits"])


def test_search_truncation_boundary(fixture_path):
    # hits == max_hits exactly -> NOT truncated; one below -> truncated
    full = search_model(fixture_path, "param ", max_hits=200)
    n = full["n_hits"]
    assert n > 1 and full["truncated"] is False

    exact = search_model(fixture_path, "param ", max_hits=n)
    assert exact["n_hits"] == n
    assert exact["truncated"] is False  # all matches returned

    capped = search_model(fixture_path, "param ", max_hits=n - 1)
    assert capped["n_hits"] == n - 1
    assert capped["truncated"] is True  # genuinely more matches exist


def test_search_invalid_regex(fixture_path):
    with pytest.raises(MphArchiveError):
        search_model(fixture_path, "(unclosed")


def test_render_markdown(summary):
    md = render_markdown(summary)
    assert "# COMSOL .mph inspection report" in md
    assert "## Physics interfaces" in md
    assert "tds" in md
    assert "DISABLED" in md
    assert "savepoint1/savepoint.xml" in md  # documents ignored savepoints


def test_inspect_missing_dmodel(tmp_path):
    import zipfile

    p = tmp_path / "minimal.mph"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("readme.txt", "no dmodel here")
    s = inspect_model(str(p))
    assert s["source"]["dmodel_present"] is False
    assert s["physics_interfaces"] == []
    assert "dmodel.xml not present" in render_markdown(s) or "None found" in render_markdown(s)