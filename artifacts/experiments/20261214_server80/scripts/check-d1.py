"""Read-only D1 preflight checks from the isolated replay VM."""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import httpx

access = json.loads(Path("/root/d1-access.json").read_text())
api = os.environ["DOMJUDGE_API"]
contest = os.environ["DJ_CONTEST"]

with httpx.Client(base_url=api, auth=(access["admin_user"], access["admin_password"]), trust_env=False, timeout=15) as client:
    def get(path):
        r = client.get("/api/v4/" + path)
        r.raise_for_status()
        return r.json()

    langs = {row["id"] for row in get("languages")}
    expected_langs = {"gnucpp98", "gnucpp11", "gnucpp14", "gnucpp17", "cpp17", "gnuc99", "c17"}
    assert expected_langs <= langs, f"missing langs: {expected_langs - langs}"

    flags = get("config")
    for k, v in {"lazy_eval_results": 2, "enable_parallel_judging": True, "verification_required": False}.items():
        assert flags.get(k) == v, (k, flags.get(k))

    cinfo = get(f"contests/{contest}")
    end_dt = datetime.fromisoformat(cinfo["end_time"])
    remaining_s = (end_dt - datetime.now(timezone.utc)).total_seconds()
    assert remaining_s > 72000, f"contest remaining window too short: {remaining_s}s"

    problems = {p["id"]: p["test_data_count"] for p in get(f"contests/{contest}/problems")}
    expected_problems = {"cf991A": 76, "cf991B": 61, "cf991C": 69, "cf991D": 72, "cf991E": 61, "cf991F": 222}
    assert problems == expected_problems, problems

    subs = get(f"contests/{contest}/submissions")
    assert len(subs) == 0, f"expected 0 submissions before formal start, got {len(subs)}"

    jhs = get("judgehosts")
    expected_jhs = {f"a80-d1-judge01-{i}" for i in range(48)}
    active_jhs = {j["hostname"] for j in jhs if j.get("enabled") and not j.get("hidden") and j.get("polltime")}
    missing = sorted(expected_jhs - active_jhs)
    assert not missing, f"missing active judgehosts ({len(missing)}): {missing[:10]}"

print(json.dumps({
    "contest": contest,
    "remaining_window_s": round(remaining_s, 1),
    "languages_count": len(expected_langs),
    "problems": problems,
    "submissions": len(subs),
    "active_judgehosts": len(expected_jhs & active_jhs),
    "config": {k: flags[k] for k in ("lazy_eval_results", "enable_parallel_judging", "verification_required")},
}, indent=2))
