import re
import subprocess
from pathlib import Path
values = []
for line in Path("/etc/domjudge/node.env").read_text().splitlines():
    key, _, value = line.partition("=")
    if "PASSWORD" in key:
        values.append(value)
result = subprocess.run(["docker", "logs", "--tail", "90", "dj-baseline-domserver-1"],
                         capture_output=True, text=True)
text = result.stdout + result.stderr
for value in values:
    text = text.replace(value, "[redacted]")
text = re.sub(r"(?im)^.*initial.*password.*$", "[initial credential omitted]", text)
text = text.replace("\r", "\n")
print("\n".join(text.splitlines()[-35:]))
