import json
import time
from pathlib import Path
import httpx

task=Path(__file__).parent
access=json.loads((task/"private/access.json").read_text())
deadline=time.monotonic()+180
with httpx.Client(base_url="http://192.168.122.168:12345",trust_env=False,timeout=3,
                 auth=(access["admin_user"],access["admin_password"])) as client:
    while True:
        try:
            response=client.get("/api/v4/contests/"+access["contest"]+"/submissions")
            response.raise_for_status()
            assert len(response.json())==42
            response=client.get("/api/v4/judgehosts"); response.raise_for_status()
            live=[row for row in response.json() if row["enabled"] and row.get("polltime")
                  and abs(time.time()-float(row["polltime"]))<60]
            if len(live)==1 and live[0]["hostname"]=="judgehost-0": break
        except (httpx.HTTPError,AssertionError): pass
        if time.monotonic()>deadline: raise TimeoutError("Web/API and judgehost registration did not recover")
        time.sleep(2)
result={"status":"PASSED","api_authenticated":True,"existing_submission_count":42,
        "live_judgehosts":[row["hostname"] for row in live],"scope":"post-VM-reboot functional readiness"}
(task/"evidence/final-reboot-readiness.json").write_text(json.dumps(result,indent=2)+"\n")
print("Web/API and judgehost registration recovered; existing 42 submissions are queryable")
