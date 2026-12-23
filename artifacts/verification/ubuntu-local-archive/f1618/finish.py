import json,shutil,hashlib,statistics
from pathlib import Path
task=Path(__file__).resolve().parent
s=task/'project'
base=json.loads((task/'base.json').read_text())
ev=s/'artifacts/verification/20261213_prefetch'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
assert "318 passed" in (task/'unit.txt').read_text()
assert "20 passed" in (task/'real.txt').read_text()
from datetime import datetime
lines=[]
turn=[]
for name,n in [('mixed',4),('paced',2)]:
 data=json.loads((task/name/'summary.json').read_text())
 assert len(data['rounds'])==n
 for row in data['rounds']:
  assert row['points']==339 and sum(row['slots'].values())==2
  assert all(c['verdict']=='AC' for c in row['cases'].values())
  assert all(c['source_hash']==data['rounds'][0]['cases'][i]['source_hash'] for i,c in row['cases'].items())
  logs=task/name/(str(row['pair'])+'-'+row['mode'])/'logs'/'control.log'
  assert 'error' not in logs.read_text().lower()
 for m in ["off","on"]:
  spans=[(datetime.fromisoformat(c["finalized_at"])-datetime.fromisoformat(c["submitted_at"])).total_seconds() for r in data["rounds"] if r["mode"]==m for c in r["cases"].values()]
  turn.append(statistics.median(spans))
 a,b=[data['median_s'][k] for k in ('off','on')]
 vals=['、'.join(f"{r['submission_span_s']:.3f}" for r in data['rounds'] if r['mode']==m) for m in ('off','on')]
 lines.append('| '+('集中提交，两对交替' if n==4 else '间隔提交，一对')+f' | {vals[0]} | {vals[1]} | {a:.3f} → {b:.3f} | {(a-b)*100/a:.2f}% |')
body=(task/'notes.md').read_text()+'''| A–E 场景 | 关闭 / 秒 | 开启 / 秒 | 中位数 / 秒 | 耗时降幅 |
|---|---|---|---|---|
'''+'\n'.join(lines)+'''

间隔组只借用 W100 前五份的相对发送时刻 0、13、19、26、30 秒，题型仍为 A–E。该组含等待下一次提交的时间。以上两组样本量较小，不能据此预测云端 W100 或计算相对 DOMjudge 的加速比。

AI 执行 Python 回归 318 通过、1 跳过，选跑 20 项真实服务集成通过，Ruff 通过。覆盖双调度器在途上限、异步失败重投、短路、特判、取消、节点失联及结果去重。未改 C++，沿用已核对源码的 Release 构建。

复现时沿用上文真实服务测试环境和镜像变量，在仓库根目录运行下列命令。使用全新输出目录。脚本的本机模式仅用于内置参考程序，支持完整隔离的目标可加 --full-sandbox。

```bash
uv run --locked python -m tests.scenarios.measure_prefetch --planner build/planning/algoos-plan --output work/mixed
uv run --locked python -m tests.scenarios.measure_prefetch --planner build/planning/algoos-plan --paced --pairs 1 --output work/paced
```

后续保留 F14 缓存校准、F15 云端同预算对照，以及 F19 自适应粒度、F20 控制端扩展评估。云端须核实实际隔离、配额和服务版本，以不同窗口和到达分布复核。
'''
body += f"\n单份周转时间取每份 finalized_at 减 submitted_at。集中组每种设置 10 份的中位数 {turn[0]:.3f} → {turn[1]:.3f} 秒，间隔组每种设置 5 份的中位数 {turn[2]:.3f} → {turn[3]:.3f} 秒。\n"
ev.mkdir()
for name in ['mixed','paced','new1','old1']:
 dest=ev/name
 dest.mkdir()
 shutil.copyfile(task/name/'summary.json',dest/'summary.json')
 if name.endswith('1'):shutil.copyfile(task/name/'events.jsonl.gz',dest/'events.jsonl.gz')
for f in ('unit.txt','real.txt'):shutil.copyfile(task/f,ev/f)
p=s/'性能改进进度.md';p.write_text(p.read_text().replace('# 性能改进进度\n','# 性能改进进度\n\n> 最新记录见文末第四轮。F16–F18 已做本机混合负载对照，云端复验待做。\n',1)+body)
for f in ['docs/records/progress.md','docs/status/implementation_status.md']:
 p=s/f
 note='\n\n## 2026-12-13 F16–F18\n\nAI 完成按节点成批写入、有界预取和普通评测异步回传。CF991 A–E 可信参考程序每轮 339 点通过，集中与间隔到达分别记录。完整隔离历史回放和云端对照待测。详见[第四轮记录](../../性能改进进度.md#第四轮预取成批派发与异步回传2026-12-13)。\n'
 old=p.read_text();p.write_text(old+note if 'records' in f else old.replace('\n',note,1))
files={k:sha(s/k) for k,v in base.items() if v!=sha(s/k)}
for f in [s/'tests/scenarios/measure_prefetch.py',*(s/'tests/fixtures/submissions/cf991').glob('*.cpp')]:
 files[str(f.relative_to(s))]=sha(f)
assert len(files)==16,files.keys()
(ev/'manifest.json').write_text(json.dumps(dict(files=files,executed_by='AI',base='f4c2c5d + uncommitted F9-F14',scope='local roles cgroups, no namespaces/seccomp, trusted solutions only',pilot='old1/new1: early A+B diagnostic before final candidate SQL filter; mixed and paced are final switch comparisons',cloud=False,tests={'python':318,'integration':20,'skipped':1}),ensure_ascii=False,indent=2)+'\n')
print(lines)
