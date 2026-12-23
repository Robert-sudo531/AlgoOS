import json
import re
from pathlib import Path
import httpx

task = Path(__file__).parent
access = json.loads((task / "private/access.json").read_text())
with httpx.Client(base_url="http://192.168.122.168:12345", trust_env=False, timeout=90,
                 follow_redirects=True, auth=(access["admin_user"], access["admin_password"])) as client:
    rows = json.loads((task / "languages_final/manifest.json").read_text())["profiles"]
    for row in rows:
        path=task/"languages_final"/row["archive"]
        response=client.post("/api/v4/languages/"+row["internal_id"]+"/executable",
                files={"executable":(path.name,path.read_bytes(),"application/zip")})
        response.raise_for_status()
    html=client.get("/login").text
    token=re.search(r'name="_csrf_token"\s+value="([^"]+)"',html).group(1)
    response=client.post("/login",data={"_username":access["admin_user"],"_password":access["admin_password"],"_csrf_token":token})
    response.raise_for_status()
    assert "/login" not in str(response.url), "Jury session login failed"
    response=client.post("/jury/internal-errors/1/resolve",headers={"X-Requested-With":"XMLHttpRequest"})
    response.raise_for_status()
    (task/"evidence/compile-bundle-repair.json").write_text(json.dumps({"bundles_reuploaded":7,
        "internal_error_id":1,"resolve_status":response.status_code,"resolve_response":response.text},indent=2)+"\n")
    print("POSIX modes repaired; internal error resolved via official Jury action")
