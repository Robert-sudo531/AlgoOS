import json
import subprocess
print(subprocess.check_output(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"], text=True))
print(subprocess.check_output(["docker", "image", "ls", "--format", "{{.Repository}}:{{.Tag}}"], text=True))
ids=subprocess.check_output(["docker","ps","-aq"],text=True).split()
for identity in ids:
    value=json.loads(subprocess.check_output(["docker","inspect",identity],text=True))[0]
    print(json.dumps({"container":value["Name"],"state_error":value["State"]["Error"],
                      "restart_policy":value["HostConfig"]["RestartPolicy"]["Name"]}))
