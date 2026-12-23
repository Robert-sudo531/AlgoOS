import asyncio
import base64
import hashlib
import io
import json
import sys
import time
from pathlib import Path
from zipfile import ZipFile
import httpx

task=Path(__file__).parent
sys.path.insert(0,str(task/"stage"))
from domjudge.adapters.export_results import collect,endpoint

access=json.loads((task/"private/access.json").read_text())
state=task/"private/final-cold-boot-state.json"
source=b'#include <iostream>\nint main(){long long a,b;if(!(std::cin>>a>>b))return 1;std::cout<<a+b<<"\\n";}\n'
async def run():
    async with (httpx.AsyncClient(base_url="http://192.168.122.168:12345",trust_env=False,timeout=30,
            auth=(access["submit_user"],access["submit_password"])) as submit,
            httpx.AsyncClient(base_url="http://192.168.122.168:12345",trust_env=False,timeout=30,
            auth=(access["reader_user"],access["reader_password"])) as reader,
            httpx.AsyncClient(base_url="http://192.168.122.168:12345",trust_env=False,timeout=30,
            auth=(access["admin_user"],access["admin_password"])) as admin):
        if not state.exists():
            state.write_text(json.dumps({"platform_id":None,"source_sha256":hashlib.sha256(source).hexdigest()}))
            response=await submit.post(endpoint(access["contest"],"submissions"),
                data={"problem_id":"smoke_ab","language_id":"cpp17"},
                files={"code":("post_reboot.cpp",source,"text/plain")})
            response.raise_for_status()
            state.write_text(json.dumps({"platform_id":response.json()["id"],"source_sha256":hashlib.sha256(source).hexdigest()}))
        record=json.loads(state.read_text()); assert record["platform_id"] is not None
        deadline=time.monotonic()+90
        while True:
            result=await collect(reader,access["contest"],record["platform_id"])
            if result is not None: break
            if time.monotonic()>deadline: raise TimeoutError("post-reboot sample pending")
            await asyncio.sleep(.5)
        assert result["verdict"]=="AC" and result["actual_runs"]==2
        response=await admin.get(endpoint(access["contest"],"submissions/"+record["platform_id"]+"/files"))
        response.raise_for_status()
        with ZipFile(io.BytesIO(response.content)) as archive:
            files=[n for n in archive.namelist() if not n.endswith("/")]
            assert len(files)==1 and archive.read(files[0])==source
        result.update(source_sha256=record["source_sha256"],server_source_bytes_verified=True)
        (task/"evidence/final-cold-boot-submission.json").write_text(json.dumps(result,indent=2)+"\n")
        print("After VM reboot: fresh C++ submission AC 2/2; server-held source bytes verified")
asyncio.run(run())
