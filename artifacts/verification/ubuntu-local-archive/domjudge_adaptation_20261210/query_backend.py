import json
import subprocess

queries = {
    "cases": "SELECT p.externalid,t.ranknumber,SHA2(c.input,256),SHA2(c.output,256),OCTET_LENGTH(c.input),OCTET_LENGTH(c.output) FROM testcase t JOIN testcase_content c ON c.testcaseid=t.testcaseid JOIN problem p ON p.probid=t.probid WHERE p.externalid IN ('cf991A','cf991B','cf991C','cf991D','cf991E','cf991F') AND t.deleted=0 ORDER BY p.externalid,t.ranknumber;",
    "nodes": "SELECT h.hostname,COUNT(*) FROM judging_run r JOIN judgetask t ON t.judgetaskid=r.judgetaskid JOIN judgehost h ON h.judgehostid=t.judgehostid JOIN judging j ON j.judgingid=r.judgingid JOIN submission s ON s.submitid=j.submitid JOIN contest c ON c.cid=s.cid WHERE c.externalid='cf991-local-20261211' AND j.valid=1 AND r.endtime IS NOT NULL GROUP BY h.hostname;",
    "submissions": "SELECT s.externalid,j.result FROM submission s JOIN judging j ON j.submitid=s.submitid JOIN contest c ON c.cid=s.cid WHERE c.externalid='cf991-local-20261211' AND j.valid=1 AND j.endtime IS NOT NULL ORDER BY s.submitid;",
}
results = {}
command = ["docker", "exec", "-i", "dj-baseline-mariadb-1", "sh", "-c",
           'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" --batch --skip-column-names domjudge']
for kind, query in queries.items():
    response = subprocess.run(command, input=query, capture_output=True, text=True)
    if response.returncode:
        print(json.dumps({"failed_query":kind,"error":response.stderr}))
        raise SystemExit(response.returncode)
    output = response.stdout
    results[kind] = [line.split("\t") for line in output.splitlines() if line]
print(json.dumps(results))
