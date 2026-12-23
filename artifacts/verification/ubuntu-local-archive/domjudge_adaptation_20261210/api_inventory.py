import json
from pathlib import Path
import httpx

task = Path(__file__).parent
access = json.loads((task / "private/access.json").read_text())
result = {}
with httpx.Client(base_url="http://192.168.122.168:12345", trust_env=False,
                 auth=(access["admin_user"], access["admin_password"]), timeout=30) as client:
    for name in ("info", "contests", "languages", "judgehosts", "users"):
        response = client.get("/api/v4/" + name)
        response.raise_for_status()
        result[name] = response.json()
(task / "private/api-inventory.json").write_text(json.dumps(result, indent=2))
print("API authenticated; contests:", result["contests"])
print("Languages:", [(x["id"], x["name"]) for x in result["languages"]])
print("Judgehosts:", result["judgehosts"])
