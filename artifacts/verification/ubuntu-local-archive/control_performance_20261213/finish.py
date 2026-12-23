"""Assemble evidence and concise records after all required checks passed."""
import hashlib
import json
import shutil
from pathlib import Path

task = Path(__file__).parent
stage = task / 'project'
repo = Path('/media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training_report')
baseline = json.loads((task / 'baseline.json').read_text())

assert '306 passed, 5 skipped, 24 deselected' in (task / 'python-full.txt').read_text()
assert '16 passed' in (task / 'integration-final.txt').read_text()
assert '100% tests passed, 0 tests failed out of 7' in (task / 'ctest.txt').read_text()
assert (task / 'ruff.txt').read_text().strip() == 'All checks passed!'
assert json.loads((task / 'role-flow-verified/manifest.json').read_text())['status'] == 'PASSED'
signal = json.loads((task / 'sigpipe-regression.json').read_text())
assert signal['before']['exit_code'] == -13 and signal['after']['exit_code'] == 0

paths = []
for file in stage.rglob('*'):
    if not file.is_file():
        continue
    relative = str(file.relative_to(stage))
    if any(p in file.parts for p in ['build', '.pytest_cache', '__pycache__', '.ruff_cache', 'artifacts', 'domjudge']):
        continue
    if relative in baseline:
        if hashlib.sha256(file.read_bytes()).hexdigest() != baseline[relative]:
            paths.append(relative)
    elif relative.startswith(('experiments/profiles/eval_slot_pair/', 'experiments/runner/eval_slot_profiles.py',
                              'nodes/data/migrations/005_', 'tests/python/test_control_performance.py',
                              'tests/python/integration/test_control_performance.py')):
        paths.append(relative)

initial_doc = (task / '性能改进进度.md').read_text()
current_doc = initial_doc
current_doc = current_doc.replace('| F1 | AlgoOS两eval槽，DOMjudge四daemon，实际并发配置不同 | 提供同总CPU／内存预算的2／4槽独立对照配置及检查，保留编译／特判资源和2槽基线。 | 待做 |',
    '| F1 | AlgoOS两eval槽，DOMjudge四daemon，实际并发配置不同 | 同CPU／RAM／缓存配额的2／4槽配置生成器，沿用C++评估及运行配置校验；保留编译／特判资源。 | 离线配置已验；云端对照待跑 |')
current_doc = current_doc.replace('| 待做 |', '| 代码及本机验证完成 |')
current_doc = current_doc.replace('| F5 | 任务容量只随约2秒心跳刷新 | 单列后续；本轮先保证新派发方式不超发、不依赖旧心跳释放已完成任务。 | 待办 |',
    '| F5 | 任务容量只随约2秒心跳刷新 | 在途任务预留及完成后释放已并入F2；心跳、空槽与实际利用率的进一步测量单列。 | 部分处理，细测待办 |')
current_doc += '''

## 本轮结果

- F1：新增[两组配置生成器](experiments/runner/eval_slot_profiles.py)及[离线输入模板](experiments/profiles/eval_slot_pair/input.json)。2→4只改eval槽数，CPU、RAM、缓存及其余角色配额保持一致；通过现有planner与配置渲染检查。模板成本为合成估计、地址为占位值，实机部署前替换为实际输入。
- F2：PostgreSQL提交后通知唤醒control，API跨进程写入也能触发；通知重连，默认1秒巡检兜底。按数据库已派任务预留容量，结果持久化后释放；并发调度器通过节点行锁防止重复占槽，Agent信号量继续约束实际执行。
- F3：无容量时2次SELECT、0行测试点；64份×76点的合成积压中，派2点由194次SELECT／4,864行降至5次／76行。这里只统计查询，不推算云端加速比。
- F4：API/control默认最多8个复用连接；数据库工作移出异步发布循环。outbox最多8路发布、按成功确认批量标记；结果按已到消息小批落库，每份提交每批重算一次。提交锁顺序统一，批事务失败回退逐条处理；持久化后确认，重投去重规则保留。
- 额外F8：Agent断线时Worker回写触发SIGPIPE。Socket发送改用MSG_NOSIGNAL，未全局忽略信号。相同断线测试在旧实现退出-13，修复后退出0；原生检查和Agent重投恢复通过。
- 同步修正旧恢复脚本的fcfs硬编码，使其遵循当前cache_aware模式；API与control并行启动的数据库迁移加事务锁，避免重复安装新触发器。

| 验证 | 实际结果 |
| --- | --- |
| Python回归 | 306通过、5跳过、24项集成未选中；本机缺少的CF归档／特定运行条件按原检查跳过。 |
| 新控制面与原特判／可靠性集成 | 16项通过；真实PostgreSQL 17、MinIO、NATS 2.11、Redis 7.4及新构建C++ Worker。覆盖判定、取消／短路、重启、Agent强杀重投、节点失联重派、fallback、重复／冲突结果和批事务回滚。 |
| 新职责模式实链路 | 4个实例准入、CPU／内存配额、撤销／恢复准入、普通AC／CE及特判AC／WA通过。此项本机启用cgroup，关闭namespace／seccomp。 |
| 原生与静态检查 | CTest 7项通过，Ruff通过；新增确定性RPC断线回归。 |

执行者：AI。原始证据集中在[本轮验证目录](artifacts/verification/20261213_control_performance/manifest.json)。原失败尝试及其原因保留在证据attempts中；旧W100和原只读排查不改写。旧排查脚本含2413d3c调度器的行为断言，应在相应代码基线运行。

## 使用与下一步

1. 运行目标先按锁文件更新Python依赖（本轮增加psycopg-pool），再更新完整运行包；API/control启动会自动执行005_control_wakeup迁移。保留旧代码、数据库和配置快照，便于配对复跑。
2. 以下命令只生成两组离线预览，不连接或部署机器；输出目录须为新目录。实际目标的地址、容量与题目成本使用自己的已核验输入。

```bash
uv sync --locked
uv run python -m experiments.runner.eval_slot_profiles \\
  --input experiments/profiles/eval_slot_pair/input.json \\
  --plan experiments/profiles/eval_slot_pair/baseline_plan.json \\
  --inventory experiments/profiles/eval_slot_pair/inventory.json \\
  --planner build/planning/algoos-plan \\
  --output work/eval-slot-pair
```

3. 云端先用原2槽、同一W100／缓存初态复跑新代码，再独立跑同预算4槽组，核对来源、方言、判定与7,509点，记录整批耗时、p95、实际并发和利用率。当前没有新云端速度或5.66倍差距改善的结论。
4. F6、F7继续待办；F5的实际空槽／心跳细测继续待办。Git提交、push及云端部署本轮未执行。

可配置项：ALGOOS_DB_POOL_SIZE默认8（0关闭复用）、ALGOOS_CONTROL_POLL_SECONDS默认1、ALGOOS_OUTBOX_PARALLEL默认8、ALGOOS_RESULT_BATCH_SIZE默认16。小批处理只收已到消息，单个结果不会等待凑满批次。
'''
(stage / '性能改进进度.md').write_text(current_doc)
baseline['性能改进进度.md'] = hashlib.sha256((repo / '性能改进进度.md').read_bytes()).hexdigest()
paths.append('性能改进进度.md')

for relative, addition, prepend in [
    ('docs/status/implementation_status.md', '''
## 2026-12-13 控制面性能改进

F1–F4完成代码与本机验证：同预算2／4槽配置预览、提交后通知与容量预留、提前结束满槽扫描、连接池及有界发布／批量落库。补修Agent断线触发Worker SIGPIPE的问题。Python 306通过、集成16通过、CTest 7通过，新职责准入与配额链路通过。云端W100收益与F5细测、F6–F7仍待验证。详见[性能改进进度](../../性能改进进度.md)和[证据](../../artifacts/verification/20261213_control_performance/manifest.json)。
''', True),
    ('docs/records/progress.md', '''

## 2026-12-13 系统：F1–F4控制面性能改进

AI辅助实现并执行验证：2／4槽同预算配置预览、事件唤醒和在途容量、满槽提前结束、连接复用与有界发布／批量落库；补修RPC断线SIGPIPE。Python 306项、真实服务集成16项、CTest 7项通过；新职责准入／配额链路通过。云端速度尚未复跑，F5细测及F6–F7保留待办。细节与证据集中在[根目录记录](../../性能改进进度.md)。未执行Git提交、push或云端部署。
''', False),
]:
    original = (repo / relative).read_text()
    baseline[relative] = hashlib.sha256(original.encode()).hexdigest()
    if prepend:
        boundary = original.index('\n')
        updated = original[:boundary+1] + '\n' + addition + original[boundary+1:]
    else:
        updated = original + addition
    destination = stage / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(updated)
    paths.append(relative)

evidence = stage / 'artifacts/verification/20261213_control_performance'
evidence.mkdir(parents=True)
for name in ['python-full.txt', 'integration-final.txt', 'ctest.txt', 'ruff.txt',
             'cmake-configure.txt', 'cmake-build-final.txt', 'query-counts.json', 'sigpipe-regression.json']:
    shutil.copyfile(task / name, evidence / name)
shutil.copyfile(task / 'slot-pair-preview/comparison.json', evidence / 'slot-pair-comparison.json')
shutil.copytree(task / 'role-flow-verified', evidence / 'roles')
attempts = evidence / 'attempts'
attempts.mkdir()
for name in ['existing-recovery-verified.txt', 'role-flow.txt', 'targeted.txt']:
    shutil.copyfile(task / name, attempts / name)
for directory in (stage / 'artifacts/verification').glob('*reliability_flow'):
    manifest = directory / 'manifest.json'
    if manifest.exists():
        metadata = json.loads(manifest.read_text())
        if metadata['status'] == 'PASSED':
            shutil.copytree(directory, evidence / 'reliability')
        else:
            shutil.copytree(directory, attempts / directory.name)
for directory in sorted((stage / 'artifacts/verification').glob('*special_flow'))[-1:]:
    shutil.copytree(directory, evidence / 'special')
hashes = {relative: hashlib.sha256((stage / relative).read_bytes()).hexdigest() for relative in sorted(paths)}
(evidence / 'source_hashes.json').write_text(json.dumps(hashes, ensure_ascii=False, indent=2)+'\n')
manifest = {
    'status': 'PASSED', 'executed_by': 'AI', 'date': '2026-12-13',
    'base_commit': '2413d3c871dbf9b419f986f269734d496ca2b6c4',
    'scope': 'F1 offline profiles; F2-F4 local runtime; additional SIGPIPE recovery fix',
    'python': {'passed': 306, 'skipped': 5, 'integration_deselected': 24},
    'integration_passed': 16, 'ctest_passed': 7, 'ruff': 'PASSED',
    'role_mode': 'real user-systemd admission and cgroups; namespaces/seccomp disabled',
    'query_counts': json.loads((evidence / 'query-counts.json').read_text()),
    'cloud_runs': 'NOT_RUN', 'measured_cloud_speedup': None,
    'pending': ['same-W100 cloud 2/4 slot comparisons', 'F5 utilization/heartbeat measurements', 'F6', 'F7'],
    'git_mutation': False, 'protected_assets_and_domjudge_unchanged': True,
}
(evidence / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n')
(task / 'install_paths.json').write_text(json.dumps(sorted(paths), ensure_ascii=False, indent=2)+'\n')
(task / 'baseline.json').write_text(json.dumps(baseline, ensure_ascii=False, indent=2)+'\n')
print('Prepared', len(paths), 'source/config/record files and', len(list(evidence.rglob('*'))), 'evidence entries.')
