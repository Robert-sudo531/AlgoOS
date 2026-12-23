import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path
from zipfile import ZipFile
import httpx

task = Path(__file__).parent
sys.path.insert(0, str(task / "stage"))
from domjudge.adapters.package_cf991 import validator_files, write_zip
from domjudge.adapters.export_results import collect, endpoint

access = json.loads((task / "private/access.json").read_text())
proof = task / "evidence"
contest = access["contest"]
base = "http://192.168.122.168:12345"
state_file = task / "private/smoke-state.json"
state = json.loads(state_file.read_text()) if state_file.exists() else {}

def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n")

async def execute():
    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=60,
            auth=(access["admin_user"], access["admin_password"])) as admin:
        response = await admin.get(endpoint(contest, "problems")); response.raise_for_status()
        before = {p["id"]:p["test_data_count"] for p in response.json()}
        if not (proof / "f-validator-update.json").exists():
            path = task / "packages_final/F.zip"
            response = await admin.post(endpoint(contest, "problems"), data={"problem":"cf991F"},
                files={"zip":(path.name,path.read_bytes(),"application/zip")})
            response.raise_for_status()
            check = await admin.get(endpoint(contest,"problems")); check.raise_for_status()
            after = {p["id"]:p["test_data_count"] for p in check.json()}
            assert before == after and after["cf991F"] == 222
            save(proof / "f-validator-update.json", {"before":before,"after":after,"response":response.json(),
                                                   "package_sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
        if "smoke_ab" not in before:
            package = task / "smoke_ab.zip"
            if not package.exists():
                entries={"problem.yaml":b'{"name":"A+B functional fixture","validation":"custom","limits":{"memory":256,"output":64}}\n',
                         "domjudge-problem.ini":b"externalid = smoke_ab\nshort-name = Z\ntimelimit = 1\n",
                         "data/secret/001.in":b"1 2\n", "data/secret/001.ans":b"3\n",
                         "data/secret/002.in":b"-7 2\n", "data/secret/002.ans":b"-5\n"}
                entries.update(validator_files("A")); write_zip(package,entries)
            response=await admin.post(endpoint(contest,"problems"),
                files={"zip":(package.name,package.read_bytes(),"application/zip")})
            response.raise_for_status()
        response=await admin.get("/api/v4/config"); response.raise_for_status()
        cfg=response.json()
        save(proof/"effective-config.json", {k:cfg[k] for k in ("lazy_eval_results","enable_parallel_judging","verification_required")})
        assert cfg["lazy_eval_results"] == 2 and cfg["verification_required"] is False
    cpp=b'#include <iostream>\nint main(){long long a,b;if(!(std::cin>>a>>b))return 1;std::cout<<a+b<<"\\n";return 0;}\n'
    c=b'#include <stdio.h>\nint main(void){long long a,b;if(scanf("%lld%lld",&a,&b)!=2)return 1;printf("%lld\\n",a+b);return 0;}\n'
    cases=[("cpp_ac","smoke_ab","cpp17",cpp,"AC",2),
           ("c_ac","smoke_ab","c17",c,"AC",2),
           ("wa","smoke_ab","cpp17",cpp.replace(b"a+b",b"a-b"),"WA",2),
           ("ce","smoke_ab","cpp17",b"int main(){ return 0 }\n","CE",0),
           ("re","smoke_ab","cpp17",cpp.replace(b"return 0;",b"return 7;"),"RE",2),
           ("tle","smoke_ab","cpp17",b"int main(){volatile unsigned long long x=0;for(;;)++x;}\n","TLE",2)]
    corpus=Path("/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report/assets/contests/codeforces991/sources.zip")
    with ZipFile(corpus) as archive:
        rows=list(map(json.loads,archive.read("submissions.jsonl").splitlines()))
        for identity,index,language,count in (("39545154","A","gnucpp17",76),("39576800","F","gnucpp14",222)):
            row=next(r for r in rows if str(r["submission_id"])==identity)
            cases.append(("cf"+identity,"cf991"+index,language,archive.read(row["path"]),"AC",count))
    async with (httpx.AsyncClient(base_url=base,trust_env=False,timeout=30,
            auth=(access["submit_user"],access["submit_password"])) as submit,
            httpx.AsyncClient(base_url=base,trust_env=False,timeout=30,
            auth=(access["reader_user"],access["reader_password"])) as reader):
        results=[]
        for name,problem,language,source,expected,count in cases:
            if name not in state:
                response=await submit.post(endpoint(contest,"submissions"),data={"problem_id":problem,"language_id":language},
                    files={"code":(name+(".c" if language=="c17" else ".cpp"),source,"text/plain")})
                if response.is_error: raise RuntimeError(f"submit {name}: {response.status_code} {response.text[:800]}")
                state[name]={"platform_id":response.json()["id"],"source_sha256":hashlib.sha256(source).hexdigest()}
                save(state_file,state)
                print("Submitted",name,state[name]["platform_id"],flush=True)
            assert state[name]["source_sha256"]==hashlib.sha256(source).hexdigest()
            deadline=time.monotonic()+240
            while True:
                result=await collect(reader,contest,state[name]["platform_id"])
                if result is not None: break
                if time.monotonic()>deadline: raise TimeoutError(f"{name}: judgement pending")
                await asyncio.sleep(0.5)
            save(proof/("result_"+name+".json"),result)
            assert (result["verdict"],result["actual_runs"])==(expected,count),(name,result["verdict"],result["actual_runs"])
            results.append({"case":name,"expected":expected,"actual":result["verdict"],"runs":count,
                            "platform_id":state[name]["platform_id"],"source_sha256":state[name]["source_sha256"]})
            save(proof/"functional-results.json",results)
            print("PASSED",name,result["verdict"],count,flush=True)
    print("Dual-VM functional baseline passed",flush=True)

asyncio.run(execute())
