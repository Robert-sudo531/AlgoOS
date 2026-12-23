PROFILES={'cpp17': {'language': 'cpp17', 'compiler': 'g++', 'flags': ['-std=c++17', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'gnuc99': {'language': 'gnuc99', 'compiler': 'gcc', 'flags': ['-std=gnu99', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'c17': {'language': 'c17', 'compiler': 'gcc', 'flags': ['-std=c17', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'gnucpp98': {'language': 'gnucpp98', 'compiler': 'g++', 'flags': ['-std=gnu++98', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'gnucpp11': {'language': 'gnucpp11', 'compiler': 'g++', 'flags': ['-std=gnu++11', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'gnucpp14': {'language': 'gnucpp14', 'compiler': 'g++', 'flags': ['-std=gnu++14', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}, 'gnucpp17': {'language': 'gnucpp17', 'compiler': 'g++', 'flags': ['-std=gnu++17', '-O2', '-pipe'], 'limits': {'cpu_ms': 10000, 'wall_ms': 30000, 'mem_bytes': 536870912, 'out_bytes': 1048576}}}
import subprocess,json
sql=["START TRANSACTION;"]
for language,profile in PROFILES.items():
 internal="a_"+language; executable="ac_"+language
 sql += ["INSERT INTO immutable_executable(hash) VALUES(NULL);","SET @immutable=LAST_INSERT_ID();",
         f"INSERT INTO executable(execid,description,type,immutable_execid) VALUES('{executable}','AlgoOS {language}','compile',@immutable);",
         f"INSERT INTO language(langid,externalid,name,extensions,allow_submit,allow_judge,time_factor,compile_script) VALUES('{internal}','{language}','AlgoOS {language}','[\"{'c' if profile['compiler']=='gcc' else 'cpp'}\"]',1,1,1,'{executable}');"]
for key,value in {"lazy_eval_results":2,"enable_parallel_judging":True,"verification_required":False}.items():
 data=json.dumps(value); sql.append(f"INSERT INTO configuration(name,value) VALUES('{key}','{data}') ON DUPLICATE KEY UPDATE value=VALUES(value);")
sql.append("COMMIT; SELECT name,value FROM configuration;")
command=["docker","exec","-i","dj-baseline-mariadb-1","sh","-c",'exec mariadb --user=root --password="$MARIADB_ROOT_PASSWORD" --batch --skip-column-names domjudge']
r=subprocess.run(command,input="\n".join(sql),text=True,capture_output=True)
if r.returncode: print(r.stderr); raise SystemExit(r.returncode)
print(r.stdout)
print("Distinct C/C++ language IDs created; executables must be uploaded before judging")
