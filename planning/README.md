# planning 规划模块

P1–P3离线职责规划已完成：`inspect`检查输入与资源，`evaluate`评价给定方案，`roles-greedy`构造职责与配额，`roles-anneal`在贪心起点上退火搜索。契约见[数据契约](role_planning_contract.md)。P4本机接入、P5离线与本机恢复验收已通过；P6说明与自审材料已整理，Git交审待安排。真实六机迁移和跨机校准保留待办。

## 统一入口：报告与自动部署（R2，2026-12-08）

日常使用 `deploy.offline.run_planning`：先执行R1补全和求解，输出人可读报告与JSON；设置一次性目标配置后，自动核验资源、重算方案、生成配置并完成部署。**每轮无需人工审批。** planning仍在部署前安排职责，control继续按cache_aware在运行时派发任务。

先按根README构建；在仓库根目录整块运行以下命令，可先查看报告：

```bash
uv run python -m deploy.offline.run_planning \
  --input planning/examples/role_input_partial.json \
  --planner build/planning/algoos-plan --output work/planning/workflow \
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
uv run python -m deploy.offline.run_planning \
  --input work/planning/input.json \
  --planner build/planning/algoos-plan --output work/planning/workflow
```

也可用 `--deployment-config` 显式指定。没有目标配置时只生成报告，标记 `not_configured`；`--report-only` 始终跳过目标连接。不要将合成机器样例直接当作真实容量清单。

### 自动切换与故障恢复

资源探测只替换估计值，已知预算不扩大；CPU、RAM按内核可表示单位规范化后再独立评价。运行配置指纹相同且健康时返回 `unchanged`，不重启。存在差异时：暂缓新提交（HTTP 503、Retry-After），等待已接收请求／数据库任务／outbox及占槽任务排空，再停旧实例、写配置、启动服务、检查内核配额和control准入，最后恢复提交。查询与已接收任务在排空期间继续。

切换前保存受管配置、文件权限和服务启停状态。提交决定前失败则自动回退；中断后的下次运行读取目标事务日志，继续提交或回退。状态分别记录为 `applied`、`rolled_back`、`rollback_failed`、`committed_pending_recovery` 或 `decision_unknown`；后两类应先恢复目标连接，再用同一cluster配置重跑并核对报告。无法核实安全状态时保留日志和提交暂停，不把半完成切换报为成功。目标事务记录位于 `/var/lib/algoos/auto-deployment/`，不要手工删除。

**已验收范围：**[本机真实闭环](../artifacts/verification/20261208T010811Z_automatic_planning/manifest.json)通过首次应用、不变跳过、排空切换、故障回退和再次应用；普通／特判判题回归通过。使用独立容器和用户systemd、可信样例及真实cgroup，namespace／seccomp关闭；真实SSH多机切换、六台KVM迁移、跨机性能和生产隔离仍待验收。双目标故障／响应丢失／事务续跑另有合成Transport检查。

复跑本机批次（需Linux、Docker、用户systemd、当前构建和Python依赖；只使用其独立资源，不调用virsh）：

```bash
uv run python tests/scenarios/verify_automatic_planning.py \
  --build-dir build --output work/planning/automatic_verify --actor "$USER"
```

## 自动补全内层入口（R1，2026-12-07）

日常规划使用准备机入口，先自动规范化、补全和有界恢复，再调用现有C++检查与求解。原始有效值及合法0保留；默认策略由AI协助讨论后固化，运行时不接AI服务。R1内层入口只生成结构化规划结果与审计文件；上方R2入口增加参考报告和自动部署编排。

先按根README完成构建，在仓库根目录运行（uv sync包含准备机的jsonschema依赖）：

```bash
uv run python -m deploy.offline.plan_roles \
  --input planning/examples/role_input_partial.json \
  --planner build/planning/algoos-plan --output work/planning/auto
```

若仅构建planning，planner改为build/plan/algoos-plan。output作为结果父目录，每次自动创建新子目录，保留已有结果。返回status=ready、退出码0表示已得到经inspect／evaluate独立复核的方案；最终无法合理恢复时返回failed、退出码1，manifest与attempts保留原因及日志，CLI不输出堆栈。

默认策略为[defaults_policy.json](defaults_policy.json)：

| 项目 | 基准估计 |
| --- | --- |
| 未知机器 | 2核、4GiB、相对单核算力1、100Mbps、RTT 10ms、零缓存。 |
| 缺少预留 | CPU取0.5核与整机1/4中的较小值；RAM取512MiB与整机1/8中的较小值。 |
| 未知负载 | 每题2点、10份提交，集中到达、冷缓存；输入64KiB、输出64bytes。 |
| 成本模板 | compile 400ms／256MiB、eval 100ms／64MiB、special 20ms／32MiB；均为估计。 |
| 备用估计档位 | 基准无法求解时，仅将未提供的成本RAM估计改为compile 128MiB、eval 32MiB、special 16MiB；已知成本及容量不改。 |

机器清单至少提供一个明确machine_id；缺少固定职责时，从未指定的候选中按名称／顺序推定control与data，记录为待实际资源核验的假设。显式固定位置和允许职责保留，歧义身份及无法满足的已知约束最终诊断。题目概况缺失时可生成标明来源的占位概况；声明题目数超过已给概况时最多自动补256份，避免无界展开。

覆盖缺字段、null／空值、可解释的数字字符串和单位、无效数值与缺失组。MB和MiB按十进制／二进制区分，MB/s换算为Mbps；布尔值不当成数值事实。未知键、冲突的固定身份、破损JSON及无法解释的结构保留明确错误。--defaults-policy可覆盖单项策略；无效覆盖回退内置值并留痕。--algorithm、--seed、--iterations、--budget和--timeout-s可设置求解参数，越界预算有界修正。退火超时／失败／预测不一致时保留已验证贪心；基准搜索失败可减小搜索预算重试，所有尝试有界。

结果子目录中：input.original.json保持原始字节；input.completed.json是实际求解输入；defaults_policy.json和normalization.json保存策略、字段前后值及依据；deployment_plan.json为选定方案；inputs／attempts／search_reports保存各次输入和日志。plan的input_sha256绑定补全文件，原始／补全双哈希另存。假设资源标记用于后续R2自动核验，不要求人工审批。R1不改变现有服务。

复跑整批验收（先构建根项目中的三个Worker、规划器和测试）：

```bash
uv run python tests/scenarios/verify_planning_defaults.py \
  --build-dir build --output work/planning/defaults_verify --actor "$USER"
```

下方C++入口继续执行严格诊断；直接给它不完整输入仍会返回needs_information。原P1–P6证据保留，[R1新批次](../artifacts/verification/20261207T131539Z_planning_defaults/manifest.json)单独登记。

## 构建和检查

依赖C++23、CMake、json-c；复用仓库公共JSON／SHA-256工具，不依赖运行中的服务。以下命令可整块复制，在仓库根目录运行：

```bash
cmake -S planning -B build/plan -DALGOOS_SANITIZE=ON
cmake --build build/plan --parallel 2
ctest --test-dir build/plan --output-on-failure
```

构建和测试通过后，可逐条运行：

```bash
build/plan/algoos-plan inspect --input planning/examples/role_input_complete.json
build/plan/algoos-plan inspect --input planning/examples/role_input_partial.json
build/plan/algoos-plan inspect --input planning/examples/role_input_multi_role.json --plan planning/examples/role_output_reference.json
```

- 完整输入：`model_ready`，退出码0，表示可以交给后续评估器。
- 缺失输入：`needs_information`，退出码2，`missing_fields`指出待补字段；这是预期结果。
- 多职责参考方案：共享CPU、RAM、磁盘缓存检查通过，`candidate_status=reference_only`。
- 错误输入／不满足已知资源约束：退出码1，分别为`invalid_input`／`infeasible`。

输出是`kind=role_model_inspection`检查报告，始终`deployment_ready=false`，不含逐任务位置表；不能传入部署脚本或`ALGOOS_PLACEMENT_PLAN`。示例均为合成数据。P2实际结果见根目录[改造进度](../规划模块改造进度.md)。

## 评估给定职责方案（P3.1）

使用上方构建命令后，在仓库根目录整块复制：

```bash
build/plan/algoos-plan evaluate \
  --input planning/examples/role_input_evaluation.json \
  --plan planning/examples/role_candidate_evaluation.json
```

预期`status=evaluated`、退出码0；270个合成操作（50编译、190评测、30特判）。报告包含预测完工时间、下载／上传字节数、角色统计、候选资源快照与指纹，`deployment_ready=false`。`--trace`可选输出合成任务与传输时间线，仅用于模型核对。

新增可选`problems[].artifacts`记录源码、编译产物、标准答案和checker体积；详情见[契约第8节](role_planning_contract.md#8-p31统一评估器2026-12-05)。P1原输入仍能做`inspect`，评估其传输量会因缺少这些字段返回`needs_information`、退出码2。缺项保留，不用0代替。

评估器固定给定方案，模拟在线cache_aware评分与共享队列，不搜索职责组合。样例预测仅适用于声明的合成成功负载；下一步P3.2、P3.3将复用同一评估器，真实任务仍由control运行时派发。

## 生成职责方案（P3.2）

先完成上方构建，再在仓库根目录整块复制：

```bash
mkdir -p work/planning
build/plan/algoos-plan roles-greedy \
  --input planning/examples/role_input_evaluation.json \
  --variant best --budget 32 \
  --report work/planning/greedy_comparison.json \
  > work/planning/deployment_plan.json
build/plan/algoos-plan evaluate \
  --input planning/examples/role_input_evaluation.json \
  --plan work/planning/deployment_plan.json
```

`roles-greedy`标准输出为v2职责方案；`--report`另存构造与比较记录，包含各变体的初始／最佳预测、实际评价次数和停止原因。保留原输入文件以便核对哈希和复跑。

- `--variant best`比较balanced、compute_first、network_first；也可单独指定其中一种。
- `--budget 32`是每种准则最多32次统一评估（范围1—512），初始方案也计一次；输出iterations记录总实际评价次数。算法确定性运行，seed固定0。
- 优先预测完工时间；时间相同再比较下载量、配置指纹，完全相同时保留先比较的变体。允许不同准则持平。
- 退出码0、status=ready表示资源检查与离线评价通过；P4继续负责配置生成、配额下发与control对接。缺信息返回2；模型／搜索超限返回1及draft，完整覆盖检查证明无解时才返回infeasible。

这批搜索机器职责、CPU、槽位和缓存预算，输出不含具体提交／测试点位置表。P3.3退火使用下方`roles-anneal`入口；旧`greedy/anneal`仍是历史任务规划模式。

## 退火与贪心对照（P3.3）

完成上方构建后，在仓库根目录整块复制：

```bash
mkdir -p work/planning
build/plan/algoos-plan roles-anneal \
  --input planning/examples/role_input_evaluation.json \
  --seed 7 --iterations 200 --greedy-budget 32 \
  --report work/planning/anneal_comparison.json --trace \
  > work/planning/deployment_plan.json
build/plan/algoos-plan evaluate \
  --input planning/examples/role_input_evaluation.json \
  --plan work/planning/deployment_plan.json
```

- 标准输出为v2职责方案：algorithm=anneal、variant=role_sa、seed为实际种子、iterations为实际退火提案轮数。默认seed=7、iterations=200（范围0—5000）。
- 贪心起点默认比较三种准则，每种至多32次评价；可用`--greedy-budget`与`--greedy-variant`调整。比较文件分别记录贪心调用次数与新增退火调用次数，保留最终最佳方案。
- `--trace`与`--report`一起使用，记录资源变化、温度和接受情况；不加trace也能得到相同搜索结果。零轮退火返回贪心起点；零负载跳过搜索。缺失信息、无解与模型上限沿用前述状态和退出码。
- 固定输入、seed、参数和同一构建版本，可复现方案与搜索轨迹。保留原输入快照，生成方案可独立交给inspect／evaluate核对。

本批九次合成对照及CSV见[验收证据](../artifacts/verification/20261206T013805Z_planning_anneal/manifest.json)。这些是统一离线模型的预测与搜索开销，真实集群校准由后续阶段完成。

## 方案转多实例配置预览（P4.1）

前置：完成上方构建并生成`work/planning/deployment_plan.json`，保留对应的原始输入。准备机使用项目开发环境（`uv sync`已包含jsonschema），在仓库根目录整块复制：

```bash
uv run python deploy/offline/render_role_config.py \
  --input planning/examples/role_input_evaluation.json \
  --plan work/planning/deployment_plan.json \
  --inventory deploy/inventory/role_machines.example.json \
  --planner build/plan/algoos-plan \
  --output work/planning/config_preview
```

预期返回`preview_created`。输出目录必须尚不存在，复跑时选新目录，保留原记录。

- 输入为非示例的ready方案；转换器复用C++ inspect／evaluate检查身份、预算和预测，再按inventory显式映射machine_id。
- `role_machines.example.json`是合成映射。实际映射需填写目标地址、CPU／RAM／缓存容量和来源，声明容量至少覆盖原输入的资源包络；现有`nodes.example.yaml`继续用于旧克隆流程。
- 预览包保留三个原始文件与校验结果。`machines/<machine_id>/`下，`nodes/*.json`供Agent读取，`instances/*.env`保存独立槽位，`resources/*.json`保存Agent＋Worker及子进程的资源意图，`machine.json`汇总主机映射与预算。
- manifest固定`status=preview`、`activation_ready=false`；本步只核对声明的容量和配置。P4.2负责安装、配额与零／小缓存路径，P4.3负责实际主机核对、实例注册与control接入。

复跑本批验收（输出目录也要新建）：

```bash
uv run python tests/scenarios/verify_role_configuration.py \
  --planner build/plan/algoos-plan \
  --output work/planning/config_verify --actor "$USER"
```

## 逐实例启动与资源限额（P4.2）

本步从P4.1预览生成单机运行包。准备机先重建三个Worker（新增runtime API及特判cgroup-root支持）：

```bash
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Debug
cmake --build build --target algoos-compile algoos-eval algoos-special --parallel 2
uv run python -m deploy.offline.prepare_role_runtime \
  --bundle work/planning/config_preview \
  --policy deploy/inventory/role_runtime_policy.example.json \
  --planner build/plan/algoos-plan --machine worker-a \
  --output work/planning/runtime_worker_a
uv run python deploy/scripts/install_role_runtime.py \
  --package work/planning/runtime_worker_a
```

上方最后一条只检查包。示例inventory或policy生成的包标记example_only=true，正式apply会拒绝；实际主机须另填明确的容量与开销策略。输出目录同样要求全新。

- 每实例生成具体Agent／Worker服务和一个共享slice；独立env保存槽位，Agent启动前先等Worker ping就绪，Worker线程数与Agent slots一致。
- CPU预算由Agent、Worker和其子进程共享。RAM组上限＝角色工作负载预算＋显式服务开销；服务开销从input预留中分账，保留指定的宿主／固定服务余量。预留不足时提高reserve并重规划，不暗中加预算。
- eval／special在Worker委派的cgroup子树创建任务组，始终处于实例slice下；旧Worker或旧Python运行库会被拒绝。离线发布包需重建wheel和Worker，包装脚本已加入发布资产。
- 零／小缓存使用按任务保留的工作副本，持久缓存始终受配额约束；原生调用结束前保持文件和暂存槽，正常、异常及受控取消后清理。每任务暂存上限默认64MiB，活跃任务数受slots限制，磁盘余量会在实际apply时核对。

可以先把包展开到独立目录审查，已有不同文件不会覆盖：

```bash
uv run python deploy/scripts/install_role_runtime.py \
  --package work/planning/runtime_worker_a \
  --stage-root work/planning/runtime_image
```

目标VM的显式`--apply`会核对身份、CPU／RAM／磁盘、更新后的运行库、Worker和现有实例，再安装文件；默认不启动。`--apply --activate`还会启动、读回内核限额、检查ping并启用开机启动。正式业务节点的迁移／激活与control模式确认由P4.3安排，本批未执行。

本批[隔离证据](../artifacts/verification/20261206T074357Z_role_runtime/manifest.json)使用随机ID的用户服务：真实eval Worker与测试Agent共享0.5核／384MiB，子进程触发OOM后Worker仍可ping；测试单元已清理。旧模板、现有业务服务和control保持原状。

## control接入与本机隔离验收（P4.3）

planning产出职责与配额；control依据实际准入实例、空槽、负载与缓存运行cache_aware贪心。compile／special继续通过共享消费者执行，新模式不读取逐测试点指定位置。

| ALGOOS_PLANNING_MODE | 用途与约束 |
| --- | --- |
| dynamic（默认） | 普通在线模式，固定cache_aware；不加载职责名册或旧位置表。 |
| roles | 新职责部署；必须提供ALGOOS_ROLE_MANIFEST，固定cache_aware，ALGOOS_PLACEMENT_PLAN须为空。 |
| legacy | 显式历史对照；允许旧位置表和其他在线策略。不可同时提供职责名册。 |

用P4.3版本工具重生成每台执行机的运行包（registration_api=1），再汇总名册。假设前文已生成worker-a包，补齐worker-b后执行，输出目录均须全新：

```bash
uv run python -m deploy.offline.prepare_role_runtime \
  --bundle work/planning/config_preview \
  --policy deploy/inventory/role_runtime_policy.example.json \
  --planner build/plan/algoos-plan --machine worker-b \
  --output work/planning/runtime_worker_b
uv run python -m deploy.offline.prepare_role_control \
  --bundle work/planning/config_preview \
  --runtime-package work/planning/runtime_worker_a \
  --runtime-package work/planning/runtime_worker_b \
  --planner build/plan/algoos-plan --control-node-id control-01 \
  --output work/planning/control_config
```

只生成role_roster.json、control-mode.env和manifest。包必须来自同一方案，名册覆盖全部执行实例。目标路径为`/etc/algoos/role_roster.json`与`/etc/algoos/control-mode.env`；control／API的systemd模板读取同一env。正式发布需一起更新Python运行库、三个Worker、服务模板及迁移004；API／control启动时运行迁移。已有角色包须重生成后才可激活，示例包仍禁止正式apply。真实六机切换留在待办。

后续目标集群切换须协调进行：暂停新提交并排空在途任务／未发布outbox，保存旧release和环境配置；停用旧compile／special共享消费者及旧执行实例；一并更新迁移004、Python运行库、Worker、运行包和API／control的模式／名册配置，再启动新实例，验证准入与普通AC／CE／特判后恢复提交。旧共享消费者也能领取任务，切换期间应避免新旧池同时接收同一队列。实际六机切换尚未执行。

- Agent配置成对提供machine_id／resource_profile；名册核对实例、角色、机器、槽位、资源文件SHA-256及实际cpu.max／memory.max。容量不符时撤销准入，恢复匹配心跳后可重新准入。运行时只向名册中存活且容量匹配的eval派单。
- 编译、评测、特判转发和fallback附资源身份，control校验后接收。`/api/v1/nodes`可查admitted、admission_error及有效资源；`/healthz`给出模式与名册指纹。
- `ALGOOS_FULL_SANDBOX=0`仅供可信本机验收：关闭namespace／seccomp，保留共享及逐任务cgroup，Worker须支持namespace_independent_cgroups能力；不用于运行不可信提交。

本机复跑需Linux cgroup v2、用户systemd／DBus及Docker，先uv sync并构建三个Worker。下面创建独立数据容器和随机ID用户服务，结束时清理；所需镜像须可用：

```bash
ALGOOS_TEST_NATIVE_BUILD="$PWD/build/cpp" \
ALGOOS_PG_IMAGE=postgres:17-alpine \
ALGOOS_REDIS_IMAGE=redis:7.4-alpine \
ALGOOS_NATS_IMAGE=nats:2.11-alpine \
uv run python tests/scenarios/verify_role_flow.py \
  --planner build/plan/algoos-plan \
  --output work/planning/role_flow_verify --actor "$USER"
```

使用真实MinIO（固定镜像指纹见证据）、4个真实Agent／C++ Worker，覆盖普通AC、CE、特判AC／WA、错误容量撤销与恢复、内核配额及持久化查询。见[本批记录](../artifacts/verification/20261206T090356Z_role_flow/manifest.json)。本机链路已通过；真实六机部署、故障矩阵和性能校准后续完成。

## 离线统一验收（P5.1）

在仓库根目录运行，需Python开发依赖（uv sync）、CMake／Ninja、json-c和libseccomp；输出目录必须全新：

```bash
uv run python tests/scenarios/verify_role_offline.py \
  --build-dir build/role_offline \
  --output work/planning/role_offline_verify --actor "$USER"
```

入口会重新配置／构建三个Worker和规划器，运行7项CTest、非集成Python回归及相关Ruff检查，再执行离线矩阵。只保留旧heartbeat编解码测试中注明原因的跳过；缺少规划器或Worker导致的跳过会使本批失败。

- 正向为6种合成输入×贪心／退火seed 7／42，共18组：完整信息、零缓存、三职责共机、均匀到达、未知缓存、零负载。固定参数重复输出与搜索报告须逐字节一致，预测经inspect／evaluate独立复核；15组串联配置→运行包→暂存读入→control名册。3组零负载只保留预览，禁止生成空名册。
- 负向为缺失RAM／带宽／执行cost／对象大小、未知提交量、缺少编译角色、联合RAM不足、模型上限及布尔CPU，共18项双算法检查。新旧模式边界、运行包缺失／重复／跨方案／损坏及输出保护由Python测试覆盖。
- 先校验control与执行实例ID不重名、存在有效compile／eval实例，再写名册；这两类拒绝均不留下半成品目录。

先看manifest.json的状态，再看matrix.csv和negative_cases.json。每组input／plan／search／inspect／evaluate均保存原文；configuration.json以“相对路径→SHA-256→原始UTF-8文本”保存生成文件，避免堆放大量重复文件。inputs/保存本批Schema、机器映射和服务开销策略。CSV中的耗时／下载量是模型预测；本入口不启动服务或迁移KVM，真实恢复与实测校准后续完成。

当前[验收记录](../artifacts/verification/20261206T132904Z_role_offline/manifest.json)：160项Python测试通过、1项原有heartbeat跳过，7项CTest及上述18组正向／18项负向均通过。

## 本机恢复验收与停机回收（P5.2）

沿用P4.3的Linux cgroup v2、用户systemd／DBus、Docker和已构建Worker条件；输出目录须全新：

```bash
ALGOOS_TEST_NATIVE_BUILD="$PWD/build/cpp" \
ALGOOS_PG_IMAGE=postgres:17-alpine \
ALGOOS_REDIS_IMAGE=redis:7.4-alpine \
ALGOOS_NATS_IMAGE=nats:2.11-alpine \
uv run python tests/scenarios/verify_role_recovery.py \
  --planner build/plan/algoos-plan \
  --output work/planning/role_recovery_verify --actor "$USER"
```

覆盖普通AC／WA／CE／RE／TLE、输出超限WA、源码哈希错误SE、特判AC／WA、取消和短路；测试代理将真实Worker结果倒序发布，检查control重启、乱序、重复与冲突结果。另验收Agent强杀重投、节点失联重派、停机回收、重新准入后的AC和特判fallback。fallback用测试预置单点任务串联真实checker／消息／数据库，注入方式随证据保存。

强杀可能留下临时快照。Worker持有进程锁；恢复工具先取得独占锁，核对Agent、Worker及其cgroup均已停止，再清理已知命名的任务目录、快照和未完成缓存写入，保留有效缓存及人工文件，拒绝符号链接。启动时不自动删除残留。

实际部署需要回收时，先从名册确认node_id。下面以系统级eval-m3为例，替换成目标ID后执行；这些命令会停止该实例：

```bash
sudo systemctl stop algoos-eval-agent@eval-m3.service algoos-eval-worker@eval-m3.service
sudo /opt/algoos/.venv/bin/python /opt/algoos/deploy/scripts/run_role_worker.py \
  --role eval --node-id eval-m3 --config /etc/algoos/nodes/eval-m3.json --recover-stopped
sudo systemctl start algoos-eval-worker@eval-m3.service algoos-eval-agent@eval-m3.service
```

独立本机测试使用用户systemd，回收入口另加--user-manager并保留用户会话环境。本机验收关闭namespace／seccomp，启用共享与逐任务cgroup；耗时和资源值是本机观察值，跨机校准后续开展。[本批证据](../artifacts/verification/20261206T135950Z_role_recovery/manifest.json) · [交审说明](../docs/status/handoff.md)

## 旧任务规划模式（历史对照，保留原说明）

以下按改造前状态保留，其中“待P4”等文字记录当时进度；旧入口现已收口到显式ALGOOS_PLANNING_MODE=legacy，新模式用法以上节为准。

下方`greedy/anneal`仍操作旧任务位置表，尚未改成v2职责规划；旧control消费入口也保留，待P4收口。

# 独立离线规划器

在 control VM 或准备环境构建。

```bash
cmake -S planning -B build/plan -DALGOOS_SANITIZE=ON
cmake --build build/plan --parallel "$(nproc --ignore=4)"
ctest --test-dir build/plan --output-on-failure
build/plan/algoos-plan greedy < planning/example.txt > plan.tsv
build/plan/algoos-plan anneal --seed 7 --iterations 1000 --input planning/example.json --json > plan.json
```

依赖 C++23、CMake 和 json-c。输入文本时先输入机器数，然后逐台输入名称、槽位、相对算力、有效带宽 Mbit/s、RTT ms；再输入任务数以及逐任务的题目 ID、测试点 ID、参考 CPU ms 和传输字节。文本入口针对固定评测池。

JSON 入口支持 compile/eval/special 角色、总内存、缓存容量与已有对象、任务到达时刻、按对象字节计的下载、任务依赖和来源源码哈希。所有时间用 ms，所有容量用 bytes。内存采用每槽预留 `总内存/slots` 的保守约束。相同对象 ID 的大小必须一致。题目 CPU 估计可以由规模与复杂度模型计算，再以同一参考机的校准耗时填入，单纯使用时限会降低预测质量。

`model.cpp` 检查容量、角色和 DAG，按拓扑与较长任务优先排列。`solver.cpp` 试算兼容机器的槽位、下载和 LRU 缓存。单节点下载串行占用该节点的实测带宽，计算可在其他槽并行。对象缓存状态按该节点的预测取用顺序更新，任务槽位在下载期间也被保留。各节点带宽按独立校准速率建模，共享 data 的总带宽、磁盘竞争和输出上传另在真实 VM 实验中测量。

贪心选择预测完成最早的节点。退火使用同一贪心初解，在相同约束内随机改变节点，以指数接受概率探索并保留最优解。参数固定时可复现。机器可以填 `"role":"auto","allowed_roles":["compile","eval"]`，程序枚举最多 4096 种可行池配置，按贪心 makespan 选择角色，再对这个配置运行任务退火。输出的 `machines` 是下一轮角色部署建议，部署人员核对资源总额后选择对应模板。回放期间固定各 VM 的角色。

JSON 输出同时保存输入快照、算法、seed、迭代预算、预测完工时间、下载量、节点角色和各任务的时刻。传入任务含源码哈希或不同执行角色时建议保留 JSON 输出。设置 control 服务的 `ALGOOS_PLACEMENT_PLAN=/etc/algoos/plan.json`，重启服务后读入一个不可变计划。评测首选位置按 `(problem_id,test_id,source_hash)` 匹配，未给源码哈希时同题同点复用位置。节点失联或无空槽时使用在线策略，并在消息与结果中记录 `plan_id`、`planned_node` 和 `plan_fallback_reason`。

当前实际执行接入在 eval 调度。compile/special 的 VM 数和槽位可按输出配置，逐任务分配仍通过共享消费者执行。固定批量任务的计划与比赛现场的在线策略分别报告，实验应列出规划/预热成本和计划实际兑现率。

## P1原记录（历史状态）

> **P1新契约（2026-12-05）**：职责规划的输入、输出和已确认边界见[职责规划数据契约](role_planning_contract.md)，三个输入样例与手工输出示例位于`examples/`，格式定义位于`schemas/`。本轮仅完成契约和样例；当前`algoos-plan`仍读取下方旧格式，尚不能运行v2样例。旧内容保留作改造对照。
