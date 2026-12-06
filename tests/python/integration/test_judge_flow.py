"""Real local cluster: AC/CE/WA/RE/TLE through the distributed API."""

from __future__ import annotations

import hashlib
import json
from contextlib import closing
from pathlib import Path

import pytest
from algoos_config import Settings
from algoos_data.object_store import ObjectStore
from algoos_testing.local_cluster import ROOT, LocalCluster


def source(name: str) -> str:
    return (ROOT / "tests" / "fixtures" / "submissions" / name).read_text(encoding="utf-8")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("example", "expected"),
    [
        ("a_plus_b.cpp", "AC"),
        ("compile_error.cpp", "CE"),
        ("wrong_answer.cpp", "WA"),
        ("runtime_error.cpp", "RE"),
        ("time_limit.cpp", "TLE"),
        ("output_limit.cpp", "WA"),
    ],
)
def test_judge_flow(tmp_path: Path, example: str, expected: str) -> None:
    with LocalCluster(problems=("a_plus_b",), strategy="fcfs",
                 log_dir=tmp_path / "logs") as cluster:
        file_id = cluster.submit("a_plus_b", source(example),
                                 evaluation_mode="all_cases", strategy="fcfs")
        view = cluster.wait_cases_terminal(file_id, timeout=60)
        assert view["status"] in {"FINAL", "CE"}, view
        assert view["verdict"] == expected, view
        if expected in {"CE"}:
            assert view["per_test"] == []
            assert view["compile_log"]
        else:
            assert view["per_test"], view
            assert all(point["verdict"] == expected for point in view["per_test"]), view


@pytest.mark.integration
def test_cache_hit_and_duplicate_result(tmp_path: Path) -> None:
    with LocalCluster(problems=("a_plus_b",), strategy="cache_aware",
                 log_dir=tmp_path / "logs") as cluster:
        views = []
        for _ in range(3):
            file_id = cluster.submit("a_plus_b", source("a_plus_b.cpp"),
                                     evaluation_mode="all_cases")
            views.append(cluster.wait_cases_terminal(file_id, timeout=60))
        assert all(point["cache_hit"] for point in views[-1]["per_test"])
        file_id = views[0]["file_id"]
        _judge_id, result = cluster.query(
            "SELECT judge_id, result FROM eval_results WHERE file_id=%s "
            "ORDER BY sequence LIMIT 1", (file_id,))[0]
        before = cluster.query("SELECT count(*) FROM eval_results WHERE file_id=%s",
                               (file_id,))[0][0]
        duplicate = dict(result)
        duplicate["msg_id"] += ":pytest-duplicate"
        cluster.publish("algoos.eval.result", duplicate)
        conflicting = dict(result)
        conflicting["msg_id"] += ":pytest-conflict"
        conflicting["verdict"] = "WA"
        conflicting["reason"] = "ANSWER_MISMATCH"
        cluster.publish("algoos.eval.result", conflicting)
        import time

        time.sleep(1.0)
        after = cluster.query("SELECT count(*) FROM eval_results WHERE file_id=%s",
                              (file_id,))[0][0]
        assert after == before
        assert cluster.view(file_id)["verdict"] == views[0]["verdict"]


@pytest.mark.integration
def test_c_cpp_standards_and_planned_dispatch(tmp_path: Path) -> None:
    plan = tmp_path / "plan.tsv"
    plan.write_text("problem_id\ttest_id\tnode_id\na_plus_b\t01\teval-02\na_plus_b\t02\teval-02\n")
    with LocalCluster(problems=("a_plus_b",), compile_nodes=1, eval_nodes=2, special_nodes=1,
                      extra_env={"ALGOOS_PLACEMENT_PLAN": str(plan), "ALGOOS_PLANNING_MODE": "legacy"},
                      log_dir=tmp_path / "logs") as cluster:
        for language, macro, value in [
            ("c11", "__STDC_VERSION__", 201112),
            ("c23", "__STDC_VERSION__", 202311),
            ("cpp98", "__cplusplus", 199711),
            ("cpp23", "__cplusplus", 202302),
        ]:
            code = (f"#if {macro} != {value}L\n#error wrong_standard\n#endif\n"
                    "#include <stdio.h>\nint main(void) { int a,b; if(scanf(\"%d%d\",&a,&b)!=2) return 1;"
                    "printf(\"%d\\n\",a+b); return 0; }")
            file_id = cluster.submit("a_plus_b", code, language=language, evaluation_mode="all_cases")
            view = cluster.wait_cases_terminal(file_id, timeout=90)
            (tmp_path / f"{language}.json").write_text(json.dumps(view, indent=2))
            assert view["verdict"] == "AC", view
            digest = "sha256:" + hashlib.sha256(code.encode()).hexdigest()
            stored = cluster.query("SELECT language, source_hash FROM submissions WHERE file_id=%s", (file_id,))
            assert stored == [(language, digest)]
            settings = Settings(
                s3_endpoint=cluster.env["ALGOOS_S3_ENDPOINT"], s3_bucket=cluster.bucket,
                s3_access_key=cluster.env["ALGOOS_S3_ACCESS_KEY"],
                s3_secret_key=cluster.env["ALGOOS_S3_SECRET_KEY"],
            )
            store = ObjectStore(settings)
            with closing(store.client):
                assert store.get(store.source_key(digest), 256 * 1024) == code.encode()
            results = cluster.query("SELECT result FROM eval_results WHERE file_id=%s", (file_id,))
            assert len(results) == 2
            for (result,) in results:
                assert result["node_id"] == "eval-02", result
                assert result["planned_node"] == "eval-02", result
                assert result["plan_fallback_reason"] is None, result
        response = cluster.client.post("/api/v1/submissions", json={
            "problem_id": "a_plus_b", "source": "int main(void){return 0;}", "language": "python3",
        })
        assert response.status_code == 400
