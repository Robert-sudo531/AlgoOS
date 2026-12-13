"""Compare self-wakeups in a disposable Docker cluster, using trusted A+B only."""

import argparse
import json
from pathlib import Path

from algoos_testing.local_cluster import ROOT, LocalCluster

from tests.scenarios.measure_worker import expand_fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    out = parser.parse_args().output
    out.mkdir(parents=True, exist_ok=False)
    with LocalCluster(
        compile_nodes=1,
        eval_nodes=1,
        special_nodes=1,
        strategy="cache_aware",
        log_dir=out,
        extra_env={"ALGOOS_TRACE_DISPATCH": "1", "ALGOOS_SUBMIT_RATE_LIMIT": "0"},
    ) as c:
        expand_fixture(c)
        source = (ROOT / "tests/fixtures/submissions/a_plus_b.cpp").read_text()
        log = out / "control.log"
        results = []
        for mode in ("all", "filtered", "filtered", "all", "all", "filtered"):
            c.execute("DROP TRIGGER case_work ON submission_cases")
            spec = (
                "UPDATE ON submission_cases FOR EACH STATEMENT"
                if mode == "all"
                else "UPDATE OF state ON submission_cases FOR EACH ROW WHEN "
                "(OLD.state IS DISTINCT FROM NEW.state AND NEW.state <> 'DISPATCHED')"
            )
            c.execute(f"CREATE TRIGGER case_work AFTER {spec} EXECUTE FUNCTION algoos_notify_work('dispatch')")
            start = log.stat().st_size
            ids = [c.submit("a_plus_b", source, evaluation_mode="all_cases") for _ in range(6)]
            for identifier in ids:
                view = c.wait_cases_terminal(identifier)
                assert view["verdict"] == "AC" and len(view["per_test"]) == 76
            span, points = c.query(
                "SELECT extract(epoch FROM max(finalized_at)-min(submitted_at)), count(DISTINCT judge_id) "
                "FROM submissions JOIN eval_results USING(file_id) WHERE file_id=ANY(%s::uuid[])",
                (ids,),
            )[0]
            counts = [
                int(line.split("=")[1])
                for line in log.read_bytes()[start:].decode().splitlines()
                if line.startswith("dispatch_count=")
            ]
            assert points == sum(counts) == 456
            results.append(
                dict(mode=mode, seconds=float(span), points=points, calls=len(counts), empty=counts.count(0))
            )
            (out / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
            print(results[-1], flush=True)


if __name__ == "__main__":
    main()
