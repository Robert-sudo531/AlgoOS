import subprocess
query = "SHOW CREATE TABLE configuration; SELECT name,value FROM configuration;"
result = subprocess.run(["docker", "exec", "-i", "dj-baseline-mariadb-1", "sh", "-c",
    'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" --batch --skip-column-names domjudge'],
    input=query, text=True, capture_output=True, check=True)
print(result.stdout)
