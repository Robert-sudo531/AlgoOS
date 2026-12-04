import io
import json
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from experiments.runner.replay_codeforces import prepare_window, replay


def test_replay_preflight_keeps_dialect_and_source_bytes() -> None:
    memory = io.BytesIO()
    with ZipFile(memory, "w") as archive:
        archive.writestr(
            "submissions.jsonl",
            json.dumps(
                {
                    "submission_id": "2",
                    "contestId": "991",
                    "in_contest_time_window": True,
                    "programmingLanguage": "GNU C",
                    "language": None,
                    "path": "x.c",
                    "creationTimeSeconds": 1,
                    "target_problem": "A",
                }
            ),
        )
        archive.writestr("x.c", b"int main(void){return 0;}\n")
    memory.seek(0)
    with ZipFile(memory) as archive:
        with pytest.raises(ValueError, match="compatible dialect"):
            prepare_window(archive, "991", 0, 1, {})
        rows = prepare_window(archive, "991", 0, 1, {"GNU C": "gnuc99"})
        assert rows[0]["language"] == "gnuc99"
        assert rows[0]["source_hash"].startswith("sha256:")
        with pytest.raises(ValueError, match="compatible dialect"):
            prepare_window(archive, "991", 0, 1, {"GNU C": "cpp17"})


@pytest.mark.asyncio
async def test_http_replay_retains_parallel_events_and_terminal_times() -> None:
    requests = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            requests.append(json.loads(request.content))
            return httpx.Response(202, json={"file_id": str(len(requests))})
        return httpx.Response(
            200,
            json={
                "status": "FINAL",
                "verdict": "AC",
                "submitted_at": "start",
                "finalized_at": "end",
            },
        )

    rows = [
        {
            "submission_id": str(i),
            "creationTimeSeconds": 7,
            "target_problem": "A",
            "source_base64": "aW50IG1haW4odm9pZCl7cmV0dXJuIDA7fQ==",
            "source_hash": "sha256:" + "a" * 64,
            "language": "c11",
            "programmingLanguage": "GNU C11",
        }
        for i in (1, 2)
    ]
    log = io.StringIO()
    async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(handle)) as client:
        await replay(
            client,
            rows,
            log,
            contest="991",
            problem_format="cf{contest}{index}",
            strategy="fcfs",
            concurrency=2,
            timeout=5,
        )
    assert len(requests) == 2
    assert all(r["language"] == "c11" and r["problem_id"] == "cf991A" for r in requests)
    events = list(map(json.loads, log.getvalue().splitlines()))
    assert sum(e["event"] == "submitted" for e in events) == 2
    terminal = [e for e in events if e["event"] == "terminal"]
    assert len(terminal) == 2
    assert {e["submission_id"] for e in terminal} == {"1", "2"}
    assert all(e["finalized_at"] == "end" for e in terminal)


def test_prepare_archived_contest(tmp_path: Path) -> None:
    import hashlib

    from algoos_control.problem import load_problem

    from experiments.runner.prepare_codeforces import prepare

    contest = tmp_path / "codeforces991"
    contest.mkdir()
    with ZipFile(contest / "problems.zip", "w") as archive:
        for index, source, answer in [("A", b"1 2 3 4\n", b"-1\n"), ("F", b"256\n", b"2^8\n")]:
            metadata = {
                "title": index,
                "time_limit_seconds": 1,
                "memory_limit_mb": 256,
                "official_tests_complete": True,
                "testset_size": 1,
                "official_tests": [
                    {
                        "export_index": 1,
                        "input": {"file": "001.in", "bytes": len(source), "sha256": hashlib.sha256(source).hexdigest()},
                        "output": {
                            "file": "001.ans",
                            "bytes": len(answer),
                            "sha256": hashlib.sha256(answer).hexdigest(),
                        },
                    }
                ],
            }
            archive.writestr(f"{index}/problem.json", json.dumps(metadata))
            archive.writestr(f"{index}/official_tests/001.in", source)
            archive.writestr(f"{index}/official_tests/001.ans", answer)
    output = tmp_path / "converted"
    prepare(contest, output, {"A": "common", "F": "cf991f"})
    assert len(load_problem(output / "cf991A/problem.json").tests) == 1
    problem = load_problem(output / "cf991F/problem.json")
    assert problem.judge_mode == "special"
    assert len(problem.tests) == 1
    assert problem.checker_source.is_file()
