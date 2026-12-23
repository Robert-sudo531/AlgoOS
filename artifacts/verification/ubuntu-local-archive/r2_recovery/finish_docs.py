import json
from pathlib import Path

stage = Path(__file__).parent / "stage"


def update(name, old, new):
    file = stage / name
    text = file.read_text()
    assert old in text, (name, old[:80])
    file.write_text(text.replace(old, new, 1))


example = {
    "kind": "role_automatic_deployment",
    "version": 1,
    "example_only": True,
    "cluster_id": "lab",
    "node_suffix": "lab",
    "control_machine_id": "control-host",
    "control_node_id": "control-01",
    "drain_timeout_s": 120,
    "readiness_timeout_s": 60,
    "service_timeout_s": 45,
    "targets": [],
}
for machine, host in (
    ("control-host", "10.77.0.10"),
    ("data-host", "10.77.0.20"),
    ("worker-a", "10.77.1.1"),
    ("worker-b", "10.77.2.1"),
):
    example["targets"].append({
        "machine_id": machine, "host": host,
        "transport": "ssh", "mode": "system", "root": "/",
        "ssh_user": "algoos-deploy", "ssh_port": 22, "sudo": True,
        "app_root": "/opt/algoos", "runtime_root": "/opt/algoos",
        "python": "/opt/algoos/.venv/bin/python",
        "shared_env_file": "/etc/algoos/algoos.env",
        "api_url": "http://127.0.0.1:8080",
        "api_unit": "algoos-api.service", "control_unit": "algoos-control.service",
        "adopt_node_ids": [],
        "runtime": {
            "outside_instances_memory_bytes": 268435456,
            "instance_overhead_memory_bytes": 134217728,
            "staging_max_bytes_per_job": 67108864,
            "disk_reserve_bytes": 268435456,
        },
    })
(stage / "deploy/inventory/automatic_deployment.example.json").write_text(
    json.dumps(example, ensure_ascii=False, indent=2) + "\n"
)

section = '''## 统一入口：报告与自动部署（R2，2026-12-08）

日常使用 `deploy.offline.run_planning`：先执行R1补全和求解，输出人可读报告与JSON；设置一次性目标配置后，自动核验资源、重算方案、生成配置并完成部署。**每轮无需人工审批。** planning仍在部署前安排职责，control继续按cache_aware在运行时派发任务。

先按根README构建；在仓库根目录整块运行以下命令，可先查看报告：

```bash
uv run python -m deploy.offline.run_planning \\
  --input planning/examples/role_input_partial.json \\
  --planner build/planning/algoos-plan --output work/planning/workflow \\
  --report-only
```

每次在output下创建新目录，CLI返回report路径。重点看 `planning_report.md`；相邻 `planning_report.json` 保存全部处理记录和部署回执，`deployment_plan.json` 保存生效建议，原始／补全输入、策略和搜索结果一并保留。Markdown显示职责、CPU／RAM／缓存、资源余量、候选比较、补全依据和部署结果；预测值来自统一离线模型，部署／判题结果来自实际服务检查。

### 首次部署只配置一次

1. 先用既有离线发布流程安装当前版本的Python运行库、deploy/scripts和目标允许承担角色的C++ Worker；更新控制机API，使其支持提交暂停与在途请求计数。准备账号、cgroup v2、systemd和基础数据服务。此入口切换角色配置与服务，不负责安装操作系统、上传新版本或迁移数据库。
2. 参考 [目标配置示例](../deploy/inventory/automatic_deployment.example.json)，在本地工作目录保存正式配置。填写每台机器的ID、地址、路径和部署账号，ID须与planning输入一致；control/data保持固定。SSH使用密钥和已核对的known_hosts；部署账号须能无交互执行所需命令（示例为sudo -n）。机器清单和账号属于不可推测的连接信息，缺少时保留报告并明确诊断。
3. `/etc/algoos/algoos.env` 由既有部署流程在各运行目标上准备，保存实际数据端点和凭据；报告不携带凭据。`runtime`中的服务开销、暂存空间和磁盘余量可按机器调整。可选 `capacity_budget` 仅含 `cpu_cores`／`memory_bytes`，表示分给本集群的容量上限；系统同时核验它不超过实机容量。仅承担data的机器可只做系统资源探测，不安装Worker。
4. 若接管已有执行实例，把实际旧node_id填写到对应 `adopt_node_ids`；先核对清单，避免旧共享队列消费者继续运行。保留稳定的cluster_id与node_suffix。确认目标配置后把 `example_only` 改为false；原样例会被拒绝。

在完成上述初始准备的环境中，设置一次环境变量，此后重复统一命令即可自动衔接：

```bash
export ALGOOS_PLANNING_DEPLOYMENT_CONFIG="$PWD/work/planning/deployment.json"
uv run python -m deploy.offline.run_planning \\
  --input work/planning/input.json \\
  --planner build/planning/algoos-plan --output work/planning/workflow
```

也可用 `--deployment-config` 显式指定。没有目标配置时只生成报告，标记 `not_configured`；`--report-only` 始终跳过目标连接。不要将合成机器样例直接当作真实容量清单。

### 自动切换与故障恢复

资源探测只替换估计值，已知预算不扩大；CPU、RAM按内核可表示单位规范化后再独立评价。运行配置指纹相同且健康时返回 `unchanged`，不重启。存在差异时：暂缓新提交（HTTP 503、Retry-After），等待已接收请求／数据库任务／outbox及占槽任务排空，再停旧实例、写配置、启动服务、检查内核配额和control准入，最后恢复提交。查询与已接收任务在排空期间继续。

切换前保存受管配置、文件权限和服务启停状态。提交决定前失败则自动回退；中断后的下次运行读取目标事务日志，继续提交或回退。状态分别记录为 `applied`、`rolled_back`、`rollback_failed`、`committed_pending_recovery` 或 `decision_unknown`；后两类应先恢复目标连接，再用同一cluster配置重跑并核对报告。无法核实安全状态时保留日志和提交暂停，不把半完成切换报为成功。目标事务记录位于 `/var/lib/algoos/auto-deployment/`，不要手工删除。

**已验收范围：**[本机真实闭环](../artifacts/verification/20261208T010811Z_automatic_planning/manifest.json)通过首次应用、不变跳过、排空切换、故障回退和再次应用；普通／特判判题回归通过。使用独立容器和用户systemd、可信样例及真实cgroup，namespace／seccomp关闭；真实SSH多机切换、六台KVM迁移、跨机性能和生产隔离仍待验收。双目标故障／响应丢失／事务续跑另有合成Transport检查。

复跑本机批次（需Linux、Docker、用户systemd、当前构建和Python依赖；只使用其独立资源，不调用virsh）：

```bash
uv run python tests/scenarios/verify_automatic_planning.py \\
  --build-dir build --output work/planning/automatic_verify --actor "$USER"
```

## 自动补全内层入口（R1，2026-12-07）'''
update("planning/README.md", "## 自动补全入口（R1，2026-12-07）", section)
update("planning/README.md", "R2的参考报告和自动部署编排尚未实现，本批只生成结构化规划结果与审计文件。", "R1内层入口只生成结构化规划结果与审计文件；上方R2入口增加参考报告和自动部署编排。")

update("README.md", "## 当前验收状态", '''## 自动规划与部署（2026-12-08）

统一入口 `deploy.offline.run_planning` 已串联自动补全、职责规划、参考报告和自动部署；目标配置完成一次后，每轮无需人工审批。配置未变则沿用服务，需切换时先排空任务，失败自动回退。报告同时给出模型预测、实际应用状态和原始证据。本机独立集群已验收，真实SSH／六机迁移仍待执行。[用法与首次配置](planning/README.md#统一入口报告与自动部署r22026-12-08) · [报告样例](artifacts/verification/20261208T010811Z_automatic_planning/sample_planning_report.md)

## 当前验收状态''')
update("README.md", "# 当前自动补全入口（R1；参考报告和自动部署属于待实现的R2）\nuv run python -m deploy.offline.plan_roles", "# 当前统一入口：报告预览；完成一次性目标配置后去掉--report-only自动部署\nuv run python -m deploy.offline.run_planning --report-only")

update("planning/role_planning_contract.md", "R2正式方向为同步输出参考报告并自动衔接部署，无每轮人工审批；统一编排、配置切换／回滚和报告生成仍待实现。本批只完成R1，命令与默认值见[当前用法](README.md)，下文分期记录保留历史。", "2026-12-08 R2已实现：统一入口deploy.offline.run_planning输出planning_report.md与同源JSON；目标配置完成一次后自动核验资源、重算、生成配置及切换／回退，无每轮人工审批。配置指纹相同且健康则不重启；control读取实际实例名册，不解析报告。plan绑定本轮最终补全／核验输入，内核配额规范化后重新评价；原始输入及处理依据保留。本机真实闭环已通过，真实SSH／六机迁移待验收。命令与边界见[当前用法](README.md)，下文分期记录保留历史。")

file = stage / "docs/development/file_structure.md"
file.write_text(file.read_text() + "\n2026-12-08 R2：日常入口为 `deploy/offline/run_planning.py`，参考报告由 `planning_report.py` 从JSON生成，部署编排在 `automatic_deployment.py`，目标端事务执行器为 `deploy/scripts/role_deployment.py`；首次配置参考 `deploy/inventory/automatic_deployment.example.json`。单测、独立真实链路分别为 `tests/python/test_automatic_planning.py`、`tests/scenarios/verify_automatic_planning.py`；默认策略和R1内层入口继续保留。用法统一看 [planning说明](../../planning/README.md)，进度集中在根目录改造进度。\n")

update("docs/status/handoff.md", "## 2026-12-06 职责规划改造交审", '''## 2026-12-08 自动规划交接

R1补全与R2参考报告／自动部署已在独立本机集群验收。接手先看 [planning用法](../../planning/README.md) 和根目录 [改造进度](../../规划模块改造进度.md)；[最新证据](../../artifacts/verification/20261208T010811Z_automatic_planning/manifest.json)集中保存。R2代码尚未提交，真实SSH／六机迁移、跨机校准、生产隔离及实际评审仍待安排。

日常使用 `deploy.offline.run_planning`。首次准备当前发布版本、数据端点／凭据、SSH权限及目标配置；以后自动生成参考报告并按配置差异部署，无每轮确认。先用 `--report-only` 熟悉报告；不要直接启用合成目标示例。出现失败先看本次planning_report.json和目标事务日志，保持同一cluster身份重跑恢复；不要删除暂停文件／日志来绕过恢复。下方记录保留原时间口径。

## 2026-12-06 职责规划改造交审''')

update("规划模块改造进度.md", "更新：2026-12-07。", "更新：2026-12-08。")
update("规划模块改造进度.md", "R2参考报告＋自动部署编排进行中，实际评审未记录。", "R2参考报告＋自动部署编排及本机真实闭环已完成，R1／R2待提交，实际评审未记录。")
update("规划模块改造进度.md", "| 进行中（本机隔离验收优先） |", "| 已完成（本机真实闭环）；真实SSH／六机迁移待验收 |")
file = stage / "规划模块改造进度.md"
file.write_text(file.read_text() + '''

### 2026-12-08 R2本机闭环完成

- **实现：**新增统一入口、同源Markdown／JSON参考报告、一次性目标配置、现场资源核验及部署编排。方案未变且健康不重启；发生变化时暂缓新提交，排空在途请求／任务后切换，检查内核配额与control准入，再恢复接收。planning仍只做部署前职责规划，control继续在线cache_aware派发，无每轮人工审批。
- **恢复：**目标保存配置、权限、服务状态与事务日志；提交决定前失败自动回退，决定后中断继续完成。响应丢失／双目标事务恢复有合成检查；目标失联、回退失败等情况保留诊断和暂停状态，待连接恢复后同配置重跑。
- **实际验证：**AI在独立PostgreSQL／Redis／NATS／MinIO、用户systemd及3个真实Agent／C++ Worker上通过首次应用、不变跳过（PID不变）、有在途任务时排空切换、注入失败后自动回退和再次应用；普通AC／CE／WA与特判AC／WA全部通过。API源码上传尚未入库时的在途请求计数另有并发检查。
- **检查与证据：**280项非集成Python回归通过，1项原有heartbeat检查跳过、10项旧集成测试未选中；7项CTest、相关Ruff通过。第三方TestClient有一项弃用提示。见 [本批证据](artifacts/verification/20261208T010811Z_automatic_planning/manifest.json)、[报告样例](artifacts/verification/20261208T010811Z_automatic_planning/sample_planning_report.md)。用法集中在planning/README.md，不另增操作手册。
- **保留待办：**本次为可信样例的本机隔离链路，启用共享／逐任务cgroup，namespace／seccomp关闭；真实SSH部署、六台KVM迁移、跨机校准、生产隔离／完整故障矩阵和Git提交／评审仍待执行。个人报告及原始历史内容保留，现有业务集群未动。
''')
print("R2 example and existing documentation updated in staging")
