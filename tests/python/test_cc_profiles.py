from pathlib import Path

import pytest
from algoos_control.placement_plan import read_plan
from algoos_protocol import load_policy


def test_compiler_allowlist() -> None:
    profiles = load_policy()["compiler_profiles"]
    assert profiles["cpp_baseline_v1"]["language"] == "cpp17"
    keys = {profile["language"] for profile in profiles.values()}
    assert len(keys) == len(profiles)
    for family, versions in [
        ("c", ["90", "99", "11", "17", "23"]),
        ("cpp", ["98", "03", "11", "14", "17", "20", "23"]),
    ]:
        for version in versions:
            for prefix in ("", "gnu"):
                language = prefix + family + version
                profile = next(p for p in profiles.values() if p["language"] == language)
                assert profile["compiler"] == ("gcc" if family == "c" else "g++")
                dialect = (prefix or "c") + ("++" if family == "cpp" else "") + version
                assert profile["flags"] == [f"-std={dialect}", "-O2", "-pipe"]
    assert set(p["compiler"] for p in profiles.values()) == {"gcc", "g++"}


def test_read_placement_plan(tmp_path: Path) -> None:
    path = tmp_path / "plan.tsv"
    path.write_text("problem_id\ttest_id\tnode_id\nA\t001\teval-02\n")
    assert read_plan(path) == {("A", "001"): "eval-02"}
    with path.open("a") as stream:
        stream.write("A\t001\teval-01\n")
    with pytest.raises(ValueError, match="invalid placement plan"):
        read_plan(path)
