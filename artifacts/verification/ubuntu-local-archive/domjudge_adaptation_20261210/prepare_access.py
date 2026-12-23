import json
import secrets
import subprocess
from pathlib import Path

server = "dj-baseline-domserver-1"
access = {"admin_user": "admin", "admin_password": secrets.token_urlsafe(24),
          "worker_user": "judgehost", "worker_password": secrets.token_urlsafe(24)}
for kind in ("admin", "worker"):
    result = subprocess.run(["docker", "exec", server, "/opt/domjudge/domserver/bin/dj_console",
        "domjudge:reset-user-password", access[kind + "_user"], access[kind + "_password"]],
        capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("Failed to set independent baseline application credentials")
store = Path("/root/algoos-domjudge-access.json")
assert not store.exists()
store.write_text(json.dumps(access))
store.chmod(0o600)
query = "SHOW CREATE TABLE language; SHOW CREATE TABLE executable; SHOW CREATE TABLE immutable_executable; SELECT name,value FROM configuration WHERE name IN ('lazy_eval_results','enable_parallel_judging','verification_required');"
command = ["docker", "exec", "-i", "dj-baseline-mariadb-1", "sh", "-c",
           'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" --batch --skip-column-names domjudge']
response = subprocess.run(command, input=query, capture_output=True, text=True, check=True)
print(json.dumps({"access": access, "schema": response.stdout}))
