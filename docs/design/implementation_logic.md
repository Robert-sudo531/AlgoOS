# AlgoOS 实现逻辑与代码导读

## 2026-12-06 当前接入补充

在既有提交→编译→评测→聚合链路外，新增离线职责规划→逐机运行包→control名册。`deployment_mode.py`选择dynamic／roles／legacy；`role_binding.py`核对实例与容量；新流程的scheduler按cache_aware在线派发。数据库004迁移补充资源准入字段，特判转发保留special_runtime_identity。

以下2026-12-04导读保留为业务链路基线；新模式、资源字段、逐实例启动和停机回收见[当前用法](../../planning/README.md)，源码入口见[control导读](../../nodes/control/README.md)。最新完成状态见[实现状态](../status/implementation_status.md)。

> 更新于 2026-12-04。源码按 nodes/control、nodes/data、nodes/workers 分组，规划程序位于 planning。本文说明当前提交、持久化、派单与聚合代码。

---

## 1. 一句话概括

AlgoOS 采用 **Python 控制面/IO + C++ 执行内核** 的分工：

- Python 负责 HTTP API、PostgreSQL/Redis/MinIO、NATS JetStream、节点心跳、调度、缓存、
  状态机和结果聚合；
- C++ 负责编译、进程创建、cgroup/namespace/seccomp/rlimit 沙箱、`wait4` 计时、
  输出比较和统一判定；
- 两者之间通过 **Unix Domain Socket + `uint32` 大端长度前缀 + UTF-8 JSON** 通信；
- C++ 不直接连 NATS/数据库/对象存储，I/O 与队列生命周期留在 Python Agent；
- 编译、评测、特判都是 **`<role>-NN` Worker 池**，不是固定台数。

```mermaid
flowchart LR
    U[用户/Web/CLI] --> API[FastAPI API]
    API --> PG[(PostgreSQL)]
    API --> S3[(MinIO/S3)]
    API --> OB[outbox]
    OB --> MQ[(NATS JetStream)]
    MQ --> CP[控制面]
    CP --> PG
    CP --> MQ
    MQ --> C1[编译 Worker compile-01]
    C1 --> S3
    MQ --> E1[评测 Worker eval-01]
    E1 --> S3
    E1 --> R[(Redis)]
    MQ --> SP1[特判 Worker special-01]
    SP1 --> S3
    SP1 --> MQ
    MQ --> AG[聚合器]
    AG --> PG
```

图中表达角色之间的通信。当前实验设计将 control 与 data 分开，并设置两个 eval 节点；历史四机运行记录见实现状态。

---

## 2. 一次提交的完整生命周期

### 2.1 提交接口、源码与数据库写入

用户可以在网页输入源码、用 CLI 读取本地文件，或由实验回放器提交。三者最终都调用 control 上的 `POST /api/v1/submissions`。CLI 的例子如下，前提是集群已导入 a_plus_b 题包，并在环境中配置好 API token。

```bash
uv run algoos submit --api http://10.77.0.10:8080 \
  --problem a_plus_b --file tests/fixtures/submissions/a_plus_b.c --language c11
```

CLI 读取源码文本，构造 HTTP JSON。请求也可以提供 `source_base64` 传递同一份源码字节。API 将请求转换为 UTF-8 字节，再交给提交函数。

```json
{
  "problem_id": "a_plus_b",
  "language": "c11",
  "source": "#include <stdio.h>\nint main(void){int a,b;scanf(\"%d%d\",&a,&b);printf(\"%d\\n\",a+b);return 0;}",
  "evaluation_mode": "all_cases",
  "strategy": "cache_aware"
}
```

调用关系是 [CLI](../../nodes/control/python/algoos_cli/main.py) 或 Web → [API create_submission()](../../nodes/control/python/algoos_api/app.py) → [submit()](../../nodes/control/python/algoos_control/submissions.py)。API 校验身份和限流，提交函数检查源码大小（1～256 KiB）、UTF-8、语言与编译 profile、判定模式和调度策略。

源码正文和元数据有各自的持久化位置。

| 内容 | 位置 | 关联字段 |
|---|---|---|
| 用户提交的源码字节 | data VM 的 MinIO bucket，对象键为 `source/<64位SHA-256十六进制>.cpp` | 由源码内容计算的 `source_hash` |
| 一次提交的身份与状态 | PostgreSQL `submissions` | `file_id`、`problem_id`、`language`、`source_hash`、`status`、时间 |
| 编译请求与编译结果 | PostgreSQL `compile_jobs` | `file_id`、`enqueue_seq`、`task`、`result` |
| 待发布的任务事件 | PostgreSQL `outbox` | `msg_id`、`file_id`、`subject`、JSON `payload`、`published_at` |
| 单个测试点状态与结果 | PostgreSQL `submission_cases`、`eval_results` | `file_id`、`test_id`、`judge_id` |

MinIO 的对象键保留历史的 .cpp 后缀。C 提交使用相同的内容寻址协议，编译 Agent 根据 profile 创建 .c 临时文件，交给 gcc 和所选的 `-std=` 参数；C++ 则交给 g++。实际存储函数见 [ObjectStore.source_key()/put()](../../nodes/data/python/algoos_data/object_store.py)，表结构见 [001_init.sql](../../nodes/data/migrations/001_init.sql)。

执行顺序按当前代码分为以下步骤。

1. `submit()` 计算源码的 SHA-256，并为这次提交生成独立 UUID，即 `file_id`。源码对象已存在时复用该对象，尚未存在时先上传 MinIO。相同代码可以对应多次不同的提交记录。
2. 校验判定模式和调度策略，然后打开 PostgreSQL 事务，查题目及测试配置。插入 `submissions` 行，初始状态为 `QUEUED`，语言字段保存用户选择的 c11、cpp20 等标准标识，source_hash 字段连接到 MinIO 中的源码。
3. 在同一事务插入 `compile_jobs`，取得递增的 enqueue_seq，把源码哈希、题包哈希、compiler_profile、限额等写入 task JSON。
4. 在同一事务插入 `outbox`，subject 为 `algoos.compile.task`。任一数据库步骤失败时，上述数据库写入一起回滚。事务正常结束时提交。
5. 数据库提交完成后，API 查询该 file_id 的当时状态，返回 HTTP 202、file_id、status 和 submitted_at。最终判定通过 `GET /api/v1/submissions/<file_id>` 查询。

```mermaid
sequenceDiagram
    participant U as Web / CLI / 回放器
    participant A as control API
    participant O as data MinIO
    participant D as data PostgreSQL
    participant P as control outbox循环
    participant Q as data NATS
    participant C as compile Agent
    U->>A: POST 源码、题号、语言标准
    A->>O: 按源码哈希写对象或复用已有对象
    A->>D: BEGIN
    A->>D: INSERT submissions
    A->>D: INSERT/UPDATE compile_jobs
    A->>D: INSERT outbox
    A->>D: COMMIT
    A-->>U: 202 与 file_id
    P->>D: 读取 published_at 为空的事件
    P->>Q: 发布 compile.task 并等待确认
    P->>D: 更新 published_at
    Q->>C: 交付编译任务
    C->>O: 根据 source_hash 下载源码并校验
```

事务上下文由 [Database.transaction()](../../nodes/data/python/algoos_data/database.py) 提供。这里的 Database 对象在 control 进程内运行，通过网络连接 data VM 的 PostgreSQL。MinIO 上传在数据库事务之前完成，两个存储分别确认自己的写入。数据库阶段失败可能留下尚无提交记录引用的源码对象，当前自动回收功能尚未实现。HTTP 重复提交会生成新的 file_id，因此遇到响应丢失时需要结合提交查询核对重试。

### 2.1.1 入库以后怎样进入评测

control 的 [publish_pending()](../../nodes/control/python/algoos_control/outbox.py) 读取已提交、尚未发布的 outbox 事件，把它交给 NATS JetStream，收到确认后再标记 published_at。数据库中的任务与 outbox 在一个事务里写入，控制服务重启后可继续发送积压事件。发布成功到更新标记之间发生故障时可能重复发布，消息保留稳定 msg_id，消费者按协议去重。

编译 Agent 从 MinIO 取得源码，在本机 C++ Worker 编译，成功后把程序上传 MinIO，再把带有 bin_hash 的编译结果发回 control。control 在 [handle_compile_result()](../../nodes/control/python/algoos_control/compile_flow.py) 中保存 compile_jobs.result，成功时创建 submission_cases，失败时保存 CE 等终态及编译日志。后续调度器发出测试点，聚合器把结果写入 eval_results、更新 submission_cases，并由状态机写入 submissions 的最终 verdict 和 finalized_at。执行节点通过 Agent 与数据服务通信，提交状态的数据库事务由 control 完成。

### 2.2 outbox 发布

[nodes/control/python/algoos_control/outbox.py](../../nodes/control/python/algoos_control/outbox.py) 只做两件事：

```python
def add_event(connection, file_id, subject, payload, policy) -> str:
    normalized = normalize(payload, policy)
    connection.execute(
        "INSERT INTO outbox(msg_id, file_id, subject, payload) VALUES (%s,%s,%s,%s)",
        (normalized["msg_id"], file_id, subject, Jsonb(normalized)))
    return normalized["msg_id"]

async def publish_pending(database, broker, policy, limit: int = 128) -> int:
    for event in pending_events(database, limit):
        await broker.publish(event["subject"], event["payload"], event["payload"]["msg_id"])
        with database.transaction() as connection:
            connection.execute("UPDATE outbox SET published_at=now() WHERE event_id=%s",
                               (event["event_id"],))
```

`msg_id` 稳定，JetStream 在重复窗口内去重；即使崩溃后重复发布，消费端也不会重复处理。

### 2.3 编译 Worker

[nodes/workers/public/python/algoos_nodes/compile_agent.py](../../nodes/workers/compile/agent/algoos_compile/agent.py) 从
`algoos.compile.task` 拉任务；多个编译 Agent 共享 durable `compile-workers`：

```python
await self._consume(self.policy["transport"]["compile_task_subject"],
                    "compile-workers", self._handle)
```

每个 Agent：

1. 从 S3 下载源码并校验 SHA-256；
2. 把源码交给本地 `algoos-compile` 原生进程；
3. 上传编译产物 `bin/<hash>`；
4. 发布 compile-stage 的 `eval_result`。

C++ 编译服务在 [nodes/workers/public/cpp/src/worker/compile_service.cpp](../../nodes/workers/compile/cpp/compile_service.cpp)：

```cpp
std::vector<std::string> arguments = spec.flags;
arguments.emplace_back("-x");
arguments.emplace_back("c++");
arguments.emplace_back(spec.source);
arguments.emplace_back("-o");
arguments.emplace_back(binary_path.string());

const auto result = sandbox::run_bounded_process(
    spec.compiler.empty() ? config_.compiler : spec.compiler, arguments, directory.string(), "",
    stdout_path.string(), stderr_path.string(), spec.limits, false);
...
if (result.evidence.wall_dog_fired) {
  outcome.verdict = "CE";
  outcome.reason = "COMPILE_TIMEOUT";
  ...
}
if (!result.evidence.wifexited || result.evidence.exit_code != 0) {
  outcome.verdict = "CE";
  outcome.reason = "COMPILE_ERROR";
  ...
}
```

编译成功时计算 build key，包含源码哈希、编译器 profile、编译器版本和目标平台。

### 2.4 编译结果入库并生成测试点

[nodes/control/python/algoos_control/compile_flow.py](../../nodes/control/python/algoos_control/compile_flow.py) 消费
compile-stage 结果：

- 用 `msg_id` 去重；
- 校验结果与 `compile_jobs.task` 的 file/problem/source/profile 等字段一致；
- 成功时把提交置为 `EVALUATING`，并一次性生成 `submission_cases`；
- 失败时写 CE 或 SE，不再派发测试点。

```python
if result["status"] == "COMPILED":
    connection.execute("UPDATE submissions SET status='EVALUATING' WHERE file_id=%s",
                       (file_id,))
    _materialize_cases(connection, file_id, task)
else:
    connection.execute(
        "UPDATE submissions SET status=%s, verdict=%s, reason=%s, compile_log=%s, "
        "finalized_at=now() WHERE file_id=%s",
        ("CE" if result["verdict"] == "CE" else "FINAL",
         result["verdict"], result["reason"], result["stderr_tail"] or result["detail"],
         file_id))
```

`_materialize_cases` 从题目冻结配置里取每个测试点的 input/answer/checker 哈希和限制，
写入 `submission_cases`，状态为 `READY`。

### 2.5 调度器派发评测任务

[nodes/control/python/algoos_control/scheduler.py](../../nodes/control/python/algoos_control/scheduler.py) 每 0.3 秒
执行一次 `dispatch_once`：

```python
nodes = _alive_nodes(connection, alive_seconds)
...
if mode == "ordered_short_circuit":
    ready = [case for case in ready if case[1] <= lowest + max(1, window) - 1]
...
assignment = assign(ready_models, working_nodes, strategy or "cache_aware", now_ms=now_ms)
...
subject = policy["transport"]["eval_task_subject_template"].format(
    target_node_id=assignment.node_id)
add_event(connection, str(file_id), subject, message, policy)
connection.execute(
    "UPDATE submission_cases SET state='DISPATCHED', target_node_id=%s, "
    "dispatch_generation=%s, dispatched_at=now() "
    "WHERE file_id=%s AND test_id=%s",
    (assignment.node_id, generation, file_id, case[0]))
```

- `_alive_nodes` 从 `eval_nodes` 读取所有存活评测节点，数量可以是 1、2、3 或更多；
- 有序短路只把窗口内的 READY 测试点放进候选；
- 每个 `eval_task` 带 `target_node_id`，发布到 `algoos.eval.task.<node>`；
- 派发使用 outbox，保证状态变更和消息发布原子。

### 2.6 评测 Agent 执行

[nodes/workers/public/python/algoos_nodes/eval_agent.py](../../nodes/workers/eval/agent/algoos_eval/agent.py)：

```python
async def _handle(self, message) -> None:
    task = loads(message.data, self.policy)
    if task["type"] != "eval_task":
        raise ValueError("eval agent received a non-eval message")
    if task["target_node_id"] != self.node_id:
        raise ValueError("eval task is routed to another node")
    if self.check_cancelled(task["file_id"], task["judge_id"], task["sequence"]):
        await self.publish(..., cancelled_result(...))
        await message.ack()
        return
    if task["judge_mode"] == "special":
        await self._run_special(task)
    else:
        await self._run_normal(task)
    await message.ack()
```

普通评测路径：

1. `_paths` 从本地缓存取 bin/input/answer，缓存缺失时从 S3 下载并校验；
2. 通过 `NativeClient` 调原生 `run`；
3. C++ 执行、判定，返回 `eval_result` 字段；
4. Python 给结果加上 `cache_hit`；
5. 发布到 `algoos.eval.result`。

```python
paths, cache_hit = await self._paths(task)
response = await asyncio.to_thread(
    self.native.call, {"cmd": "run", "task": task, "paths": paths})
response["cache_hit"] = cache_hit
await self.publish(self.policy["transport"]["eval_result_subject"], response)
```

### 2.7 特判路径

特判题不直接比较输出，而是：

1. 评测 Agent 用 `run_raw` 只运行程序，不比较；
2. Python 读取 `.out` 并上传到对象存储；
3. 发布 `special_task`，携带 `.out`、answer、checker 的哈希和 `reply_to`；
4. 任意一个特判 Agent 从共享队列取任务；
5. 特判 Agent 下载文件，调原生 `judge` 在沙箱运行 checker；
6. checker exit 0/1/其他 → AC/WA/SE；
7. 结果按 `reply_to.eval_node_id` 回到发起评测机；目标节点失联则发 `fallback`。

```python
# eval_agent.py: 上传实际输出并投递特判任务
out_hash = await asyncio.to_thread(
    self.store.put_output, task["file_id"], task["test_id"],
    task["attempt"], output)
message = special_task(
    task, out_hash=out_hash, ans_hash=task["answer_hash"],
    checker_hash=task["checker_hash"], input_hash=task.get("input_hash"),
    reply_topic=reply_topic, fallback_topic=...,
    session_id=self.session, limits=..., ...)
await self.publish(self.policy["transport"]["special_task_subject"], message)
```

```cpp
// special_service.cpp: checker 契约
if (run.evidence.exit_code == 0) {
  outcome.verdict = "AC";
  outcome.reason = "NONE";
} else if (run.evidence.exit_code == 1) {
  outcome.verdict = "WA";
  outcome.reason = "SPECIAL_WA";
} else {
  outcome.verdict = "SE";
  outcome.reason = "SYSTEM_ERROR";
}
```

[nodes/workers/public/python/algoos_nodes/special_agent.py](../../nodes/workers/special/agent/algoos_special/agent.py) 在发送结果前
检查目标评测节点心跳；失联则发 `algoos.fallback`。

### 2.8 聚合、短路与最终判定

[nodes/control/python/algoos_control/aggregator.py](../../nodes/control/python/algoos_control/aggregator.py) 消费
`algoos.eval.result` 和 fallback 转成的事件：

- 用 `judge_id` 保证一个测试点只写一次；
- 完全相同但 `msg_id` 不同的重复结果忽略；
- 冲突的重复结果保留首个并记录；
- 非 AC 且为有序短路模式时，发布带 `sequence_boundary` 的 cancel；
- 每次写结果后调用 `recompute_status`。

```python
if prior is not None:
    if not _equivalent(prior[0], result):
        print(f"[aggregator] conflicting duplicate ignored: {judge_id}", flush=True)
    ...
    return False

if status == "CANCELLED":
    pass
elif mode == "ordered_short_circuit" and result["verdict"] not in ("AC", "CANCELLED"):
    boundary = _existing_cancel_boundary(connection, file_id)
    if boundary is None or sequence < boundary:
        publish_cancel(connection, policy, file_id=file_id, origin=result["node_id"],
                       scope="submission", reason="SHORT_CIRCUITED",
                       sequence_boundary=sequence)
recompute_status(connection, file_id, policy)
```

[nodes/control/python/algoos_control/submission_state.py](../../nodes/control/python/algoos_control/submission_state.py)
定义“全部 AC 才 AC，否则按序号取第一个非 AC”：

```python
def first_non_ac(rows: list[dict]) -> tuple[str, str]:
    for row in rows:
        if row["verdict"] != "AC":
            return row["verdict"], row["reason"] or "NONE"
    return "AC", "NONE"
```

所有 case 到终态后：

- 普通结果 → `FINAL`；
- 用户取消 → `CANCELLED/USER_CANCELLED`；
- 短路导致的 CANCELLED 不会覆盖第一个非 AC 的最终 verdict。

### 2.9 API 查询

`GET /api/v1/submissions/{file_id}` 调用
[lookup](../../nodes/control/python/algoos_control/submissions.py)，把 `submissions`、
`submission_cases`、`eval_results`、`cancel_events` 组合成前端需要的 `per_test` 视图。
Web 静态页面在 [nodes/control/python/algoos_web/static/](../../nodes/control/python/algoos_web/static)。

---

## 3. 协议与消息

协议唯一来源：[protocol/policy_v1.json](../../protocol/policy_v1.json)。

关键配置：

```json
"compile_task_subject": "algoos.compile.task",
"eval_task_subject_template": "algoos.eval.task.{target_node_id}",
"eval_result_subject": "algoos.eval.result",
"special_task_subject": "algoos.special.task",
"special_result_subject_template": "algoos.special.result.{target_eval_node}",
"cancel_subject": "algoos.cancel",
"fallback_subject": "algoos.fallback",
"heartbeat_subject": "algoos.heartbeat",
"output_limit_verdict": "WA",
"output_limit_reason": "OUTPUT_LIMIT"
```

六类业务消息：

| 类型 | 方向 | 作用 |
|---|---|---|
| `compile_task` | 控制面 → 编译池 | 源码哈希、题包哈希、编译 profile |
| `eval_task` | 调度器 → 指定评测节点 | 单测试点、目标节点、缓存/对象哈希 |
| `eval_result` | 编译/评测/特判 Relay/Fallback → 控制面 | 编译结果或单测试点判定 |
| `special_task` | 评测 Agent → 特判池 | `.out`、answer、checker、reply/fallback |
| `special_result` | 特判池 → 指定评测 Agent | checker 判定或 SE |
| `cancel` | 聚合器/API → 所有评测 Agent | 提交级/指定 judge/序号边界取消 |
| `fallback` | 特判池 → 控制面 | 目标评测节点失联时的结果兜底 |

Python 模型在 [nodes/workers/public/python/algoos_protocol/models.py](../../nodes/workers/public/python/algoos_protocol/models.py)，
严格 JSON 校验在 [codec.py](../../nodes/workers/public/python/algoos_protocol/codec.py)：

```python
class EvalTask(MessageBase):
    type: Literal["eval_task"]
    ...
    @model_validator(mode="after")
    def _judge_id(self) -> EvalTask:
        expected = f"{self.file_id}:{self.test_id}:{self.attempt}"
        if self.judge_id != expected:
            raise ValueError(f"judge_id must be {expected}")
        return self
```

`codec.py` 还拒绝重复 JSON key、NUL、NaN/Infinity、非整数整数字段和未知 message type。
C++ 使用同一份 JSON 字段，但不依赖 Pydantic。

---

## 4. 数据库模型

初始迁移：[nodes/data/migrations/001_init.sql](../../nodes/data/migrations/001_init.sql)。

核心关系：

```text
problems 1 ─── N submissions 1 ─── N submission_cases 1 ─── 1 eval_results
                         │
                         └── 1 compile_jobs
submissions 1 ─── N outbox
submissions 1 ─── N cancel_events
eval_nodes（所有角色的心跳表）
processed_messages（幂等消费记录）
```

关键表：

| 表 | 作用 |
|---|---|
| `problems` | 题目元数据、bundle/checker 哈希、冻结测试计划 |
| `submissions` | 提交级状态、最终 verdict/reason、评测模式、策略、短路窗口 |
| `submission_cases` | 每个测试点的 `judge_id`、状态、目标节点、限制 |
| `compile_jobs` | 编译任务、编译结果、`enqueue_seq` |
| `eval_results` | 每个 `judge_id` 的原始结果（JSONB） |
| `eval_nodes` | compile/eval/special 心跳、槽位、负载、缓存哈希 |
| `outbox` | 待发布消息，保证事务和发布解耦 |
| `processed_messages` | 消费幂等记录 |
| `cancel_events` | 取消代次、边界、原因 |

提交状态机：

```text
QUEUED → COMPILING → COMPILED/CE
COMPILED → EVALUATING → (PENDING_SPECIAL) → FINAL
EVALUATING → SHORT_CIRCUITED → FINAL
QUEUED/COMPILING/EVALUATING → CANCELLED
```

---

## 5. Python 控制面

### 5.1 控制面常驻循环

[nodes/control/python/algoos_control/control_service.py](../../nodes/control/python/algoos_control/control_service.py)
统一编排：

```python
tasks = [
    asyncio.create_task(self._publish_loop(broker), name="outbox"),
    asyncio.create_task(self._dispatch_loop(), name="dispatch"),
    asyncio.create_task(self._consume_compile(broker), name="compile"),
    asyncio.create_task(self._consume_eval(broker), name="eval"),
    asyncio.create_task(self._consume_fallback(broker), name="fallback"),
    asyncio.create_task(self._consume_heartbeat(broker), name="heartbeat"),
    asyncio.create_task(self._stale_loop(broker), name="stale"),
]
```

各循环：

- outbox：扫描未发布事件并发布；
- dispatch：按存活节点和策略派发 READY 测试点；
- compile/eval/fallback：消费结果并入库；
- heartbeat：记录节点心跳；
- stale：标记过期节点，回收失联节点上的 DISPATCHED 测试点。

### 5.2 对象存储

[nodes/data/python/algoos_data/object_store.py](../../nodes/data/python/algoos_data/object_store.py) 采用内容寻址：

```python
def digest_bytes(data: bytes) -> str:
    return "sha256:" + sha256(data).hexdigest()

def source_key(self, digest: str) -> str:
    return f"source/{hex_of(digest)}.cpp"

def fetch_verified(self, kind: str, digest: str, *, suffix: str, cap: int) -> bytes:
    data = self.get(f"{kind}/{hex_of(digest)}{suffix}", cap)
    if digest_bytes(data) != digest:
        raise ObjectStoreError(f"{kind} object failed SHA-256 verification")
    return data
```

同一份源码/二进制/检查器只存一份，所有节点按哈希获取。

### 5.3 失联节点回收

[nodes/control/python/algoos_control/reaper.py](../../nodes/control/python/algoos_control/reaper.py)：

```python
rows = connection.execute(
    "SELECT sc.file_id, sc.test_id, sc.judge_id, sc.target_node_id "
    "FROM submission_cases sc "
    "JOIN submissions s ON s.file_id = sc.file_id "
    "LEFT JOIN eval_nodes n ON n.node_id = sc.target_node_id "
    "WHERE sc.state = 'DISPATCHED' "
    "AND s.status IN ('EVALUATING','PENDING_SPECIAL') "
    "AND sc.dispatched_at < now() - make_interval(secs => %s) "
    "AND (n.node_id IS NULL OR n.status = 'DEAD' "
    "     OR n.last_heartbeat < now() - make_interval(secs => %s)) "
    "FOR UPDATE OF sc SKIP LOCKED",
    (grace_seconds, stale_seconds)).fetchall()
```

回收时把 case 重置为 `READY`，保留同一个 `judge_id`，让调度器重新派发；
旧节点的迟到结果仍按 `judge_id` 幂等。

---

## 6. Python 节点 Agent

### 6.1 公共基类

[nodes/workers/public/python/algoos_nodes/agent_base.py](../../nodes/workers/public/python/algoos_nodes/agent_base.py) 提供：

- NATS Broker / Redis / S3 / 本地缓存；
- 取消状态；
- 心跳；
- 有界执行槽位。

取消核心：

```python
def check_cancelled(self, file_id: str, judge_id: str, sequence: int) -> bool:
    state = self.cancels.get(file_id)
    if not state:
        return False
    if state.get("all"):
        return True
    boundary = state.get("boundary")
    if boundary is not None and sequence > boundary:
        return True
    return judge_id in state.get("judges", set())
```

心跳中带缓存哈希，供调度器做 cache-aware 亲和：

```python
payload = {
    "node_id": self.node_id,
    "role": self.role,
    "slots_total": self.config.max_parallel,
    "slots_used": self.health.running,
    "load_score": self.health.load_ms,
    "cached_hashes": self.cache.hashes(),
    ...
}
```

### 6.2 编译 Agent

见 [compile_agent.py](../../nodes/workers/compile/agent/algoos_compile/agent.py)。共享 durable：

```python
await self._consume(self.policy["transport"]["compile_task_subject"],
                    "compile-workers", self._handle)
```

这保证多个编译节点竞争消费，而不是每个节点各拿一份重复编译。

### 6.3 评测 Agent

见 [eval_agent.py](../../nodes/workers/eval/agent/algoos_eval/agent.py)。缓存命中判断：

```python
cached = self.cache.has("bin", task["bin_hash"]) and self.cache.has(
    "input", task.get("input_hash") or "")
...
if task.get("answer_hash"):
    cached = cached and self.cache.has("answer", task["answer_hash"])
```

普通运行和特判运行分别调 `run` 和 `run_raw`：

```python
response = await asyncio.to_thread(
    self.native.call, {"cmd": "run", "task": task, "paths": paths})
...
response = await asyncio.to_thread(
    self.native.call, {"cmd": "run_raw", "task": task, "paths": paths})
```

`on_special_result` 把特判结果转回 eval result；它接受旧 session，以 `judge_id` 幂等。

### 6.4 特判 Agent

见 [special_agent.py](../../nodes/workers/special/agent/algoos_special/agent.py)。共享 durable：

```python
await self._consume(self.policy["transport"]["special_task_subject"],
                    "special-workers", self._handle)
```

结果路由：

```python
target = reply_to["eval_node_id"]
alive = await self.redis.exists(f"algoos:heartbeat:{target}") if self.redis else 0
...
if not alive:
    raise ConnectionError("target eval node is not alive")
await self.publish(subject, result)
```

异常时发布 fallback，控制面把它转成 eval result。

### 6.5 原生 IPC

[nodes/workers/public/python/algoos_nodes/native_client.py](../../nodes/workers/public/python/algoos_nodes/native_client.py) 是
长度前缀 JSON 客户端：

```python
data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
    client.settimeout(self.timeout)
    client.connect(self.socket_path)
    client.sendall(struct.pack(">I", len(data)) + data)
```

---

## 7. C++ 执行内核

### 7.1 Unix Socket 服务器

[nodes/workers/public/cpp/src/worker/socket_server.cpp](../../nodes/workers/public/cpp/src/worker/socket_server.cpp)：

- 有界队列；
- 多个 worker 线程；
- `cancel`、`ping`、`stats` 在 accept 线程内联处理，不排在长任务后面；
- 队列满返回 `{"ok":false,"error":"busy"}`，让 Python Agent 背压。

```cpp
bool JsonServer::read_frame(int fd, std::string& payload) {
  uint32_t length = 0;
  ...
  const uint32_t host_length = ntohl(length);
  if (host_length > kMaxPayload) return false;
  payload.resize(host_length);
  ...
}
```

### 7.2 沙箱

[nodes/workers/public/cpp/src/sandbox/sandbox.cpp](../../nodes/workers/public/cpp/src/sandbox/sandbox.cpp) 组合五层：

1. `fork`/`clone` + namespaces；
2. cgroup v2（memory.max、memory.swap.max=0、pids.max、cpu.max、memory.peak/events）；
3. seccomp 黑名单；
4. rlimit（CORE/CPU/AS/FSIZE）；
5. 只读根 + 私有 tmpfs + 独立进程组。

PID namespace 的一个关键处理：PID 1 会忽略默认信号，因此让 helper 做 PID 1，
真实程序做 PID 2，由 PID 1 等待并转发状态和 rusage：

```cpp
if (context->pid_namespace) {
  const pid_t program = fork();
  if (program > 0) {
    int status = 0;
    rusage usage{};
    while (wait4(program, &status, 0, &usage) < 0 && errno == EINTR) {
    }
    ProgramReport report{1, status, 0, usage};
    ...
    _exit(0);
  }
}
```

父进程 wait 循环同时处理墙钟超时和取消：

```cpp
if (request.cancelled && request.cancelled()) {
  cancel_kill = true;
  kill_cgroup(cgroup);
  kill_group(pid);
  while (wait4(pid, &status, 0, &usage) < 0 && errno == EINTR) {
  }
  break;
}
if (elapsed_ms(started) >= limits.wall_ms) {
  deadline_kill = true;
  kill_cgroup(cgroup);
  kill_group(pid);
  while (wait4(pid, &status, 0, &usage) < 0 && errno == EINTR) {
  }
  break;
}
```

### 7.3 统一判定

[nodes/workers/public/cpp/src/sandbox/classify.cpp](../../nodes/workers/public/cpp/src/sandbox/classify.cpp) 是唯一判定表：

```cpp
if (evidence.setup_failed) return Decision{Verdict::SE, Reason::SYSTEM_ERROR};
if (evidence.oom_kill > 0) return Decision{Verdict::MLE, Reason::OOM_KILL};
if (evidence.wall_dog_fired) return Decision{Verdict::TLE, Reason::WALL_TIMEOUT};
if (evidence.wifsignaled && evidence.term_sig == SIGXCPU) {
  return Decision{Verdict::TLE, Reason::CPU_TIMEOUT};
}
if (evidence.wifsignaled && evidence.term_sig == SIGXFSZ) {
  return Decision{Verdict::WA, Reason::OUTPUT_LIMIT};
}
if (evidence.wifsignaled) return Decision{Verdict::RE, Reason::CRASH_SIGNAL};
if (evidence.wifexited && evidence.exit_code != 0) {
  return Decision{Verdict::RE, Reason::NONZERO_EXIT};
}
if (effective_memory_peak(evidence) > limits.mem_bytes) {
  return Decision{Verdict::MLE, Reason::MEM_PEAK_OVER};
}
if (evidence.cpu_ms > limits.cpu_ms) return Decision{Verdict::TLE, Reason::CPU_TIMEOUT};
if (evidence.out_size > limits.out_bytes) {
  return Decision{Verdict::WA, Reason::OUTPUT_LIMIT};
}
return std::nullopt;  // 需要比较输出
```

输出超限并入 `WA/OUTPUT_LIMIT`；内容不匹配为 `WA/ANSWER_MISMATCH`。两者 verdict 相同，reason 不同。

### 7.4 评测服务

[nodes/workers/public/cpp/src/worker/eval_service.cpp](../../nodes/workers/eval/cpp/eval_service.cpp)：

- `judge()`：普通评测，读取标准答案、运行、比较、判定；
- `run_raw()`：特判路径，只运行程序并保留 `.out` 给 Python 上传。

两者的取消接线都通过 `RunRequest`：

```cpp
request.cancelled = [&] {
  return registry_.cancelled(task.file_id, task.judge_id, task.sequence);
};
request.on_start = [&](int64_t host_pid) {
  registry_.attach(task.file_id, task.judge_id, task.sequence, host_pid, host_pid);
};

const auto run = sandbox::run(request);
registry_.detach(task.file_id, task.judge_id, task.sequence);
```

普通比较：

```cpp
const auto compare = runner::compare_common(actual, expected, limits.out_bytes);
if (compare.over_limit) {
  outcome.verdict = "WA";
  outcome.reason = "OUTPUT_LIMIT";
} else if (compare.matches) {
  outcome.verdict = "AC";
  outcome.reason = "NONE";
} else {
  outcome.verdict = "WA";
  outcome.reason = "ANSWER_MISMATCH";
}
```

### 7.5 取消注册表

[nodes/workers/public/cpp/src/worker/cancel_registry.cpp](../../nodes/workers/public/cpp/src/worker/cancel_registry.cpp) 同时负责：

- 记录提交级取消；
- 记录序号边界；
- 记录指定 `judge_id`；
- 杀掉仍在运行的进程组；
- 在启动前检查是否已取消。

```cpp
void CancelRegistry::cancel_submission(const std::string& file_id,
                                       std::optional<int64_t> boundary, std::string reason) {
  ...
  for (auto it = active_host_pids_.begin(); it != active_host_pids_.end();) {
    const auto sequence = key_sequence(it->first);
    const bool kill = state.all || (sequence && sequence.value() > *state.boundary);
    if (kill) {
      kill_group(it->second);
      it = active_host_pids_.erase(it);
    } else {
      ++it;
    }
  }
}
```

### 7.6 比较器

[nodes/workers/public/cpp/src/runner/comparator.cpp](../../nodes/workers/public/cpp/src/runner/comparator.cpp) 做归一化后比较，
支持输出上限和首个差异行提示：

```cpp
CompareResult compare_common(std::string_view actual, std::string_view expected,
                             int64_t out_limit) {
  CompareResult result;
  result.actual_bytes = static_cast<int64_t>(actual.size());
  if (result.actual_bytes > out_limit) {
    result.over_limit = true;
    result.detail = "output exceeded limit " + std::to_string(out_limit);
    return result;
  }
  result.matches = actual == expected;
  ...
}
```

---

## 8. C++ 与 Python 如何连接

```mermaid
sequenceDiagram
    participant A as Python Agent
    participant S as Unix Socket
    participant N as C++ Worker
    participant OS as Linux
    A->>S: uint32_be_len + JSON {cmd:"run", task, paths}
    S->>N: 有界队列 / worker 线程
    N->>OS: clone + namespaces + cgroup + rlimit + seccomp
    N->>OS: execv(program)
    OS-->>N: wait4 状态 + rusage
    N-->>A: JSON {verdict, reason, cpu_ms, wall_ms, ...}
```

边界：

- Python 负责对象下载/上传、缓存、NATS、Redis、数据库；
- C++ 负责执行、沙箱、计时、比较；
- 这样 C++ 不需要引入 NATS/S3/DB 客户端，执行热路径保持小而可控；
- Python Agent 可以在不重启 C++ Worker 的情况下处理队列重投和对象校验。

---

## 9. 调度算法

[nodes/control/python/algoos_algorithms/policies.py](../../nodes/control/python/algoos_algorithms/policies.py) 实现：

- FCFS；
- SJF；
- Aging-SJF；
- Earliest-Finish；
- Cache-aware。

Cache-aware 的节点选择不是只看负载：

```python
if strategy == "cache_aware":
    best: Assignment | None = None
    for case in cases:
        for node in alive:
            cached = _is_cached(case, node)
            transfer = 0.0 if cached else TRANSFER_PENALTY_MS
            score = estimate + transfer + node.load_score
            ...
```

`_is_cached` 同时看 bin_hash、bundle_hash 和显式 `cached_on`。

离线模拟器在 [nodes/control/python/algoos_algorithms/simulator.py](../../nodes/control/python/algoos_algorithms/simulator.py)，
按虚拟时钟推进，不 sleep，输出等待/周转/缓存命中等记录。指标在
[metrics.py](../../nodes/control/python/algoos_algorithms/metrics.py)：p50/p95/p99、makespan、吞吐、
Jain fairness、starvation。

模拟退火放置见 [nodes/control/python/algoos_algorithms/placement.py](../../nodes/control/python/algoos_algorithms/placement.py)。

---

## 10. 可靠性设计

| 问题 | 机制 | 代码 |
|---|---|---|
| 数据库成功但消息丢失 | transactional outbox | `outbox.py` |
| 消息重复 | 稳定 `msg_id` + JetStream 去重 + `processed_messages` | `outbox.py`、`aggregator.py` |
| 结果重复/冲突 | `eval_results.judge_id` 主键；保留首个，冲突记录 | `aggregator.py` |
| Agent 重启 | 每节点 durable；`special_result` 接受旧 session，以 judge_id 幂等 | `eval_agent.py` |
| 节点失联 | heartbeat + reaper 重置 DISPATCHED → READY | `heartbeat.py`、`reaper.py` |
| 用户取消 | cancel event + generation；进程组 kill | `submissions.py`、`sandbox.cpp` |
| 有序短路 | cancel boundary；只杀序号大于失败点的 case | `scheduler.py`、`cancel_registry.cpp` |
| 特判目标节点失联 | 心跳检查 → fallback topic → 控制面转 eval result | `special_agent.py`、`aggregator.py` |
| 编译节点扩展 | 共享 durable `compile-workers` | `compile_agent.py` |
| 特判节点扩展 | 共享 durable `special-workers` | `special_agent.py` |

---

## 11. 重要文件索引

| 文件 | 作用 |
|---|---|
| [protocol/policy_v1.json](../../protocol/policy_v1.json) | 协议、主题、限制、判定、策略的唯一来源 |
| [nodes/workers/public/python/algoos_protocol/models.py](../../nodes/workers/public/python/algoos_protocol/models.py) | Pydantic 消息模型和字段校验 |
| [nodes/workers/public/python/algoos_protocol/codec.py](../../nodes/workers/public/python/algoos_protocol/codec.py) | 严格 JSON、策略校验、normalize |
| [nodes/control/python/algoos_api/app.py](../../nodes/control/python/algoos_api/app.py) | HTTP API、鉴权、限流、Web 静态资源 |
| [nodes/control/python/algoos_control/submissions.py](../../nodes/control/python/algoos_control/submissions.py) | 提交、查询、取消、outbox 事件 |
| [nodes/control/python/algoos_control/outbox.py](../../nodes/control/python/algoos_control/outbox.py) | 事务性 outbox 发布 |
| [nodes/control/python/algoos_control/control_service.py](../../nodes/control/python/algoos_control/control_service.py) | 控制面常驻循环 |
| [nodes/control/python/algoos_control/compile_flow.py](../../nodes/control/python/algoos_control/compile_flow.py) | 编译结果处理、测试点生成 |
| [nodes/control/python/algoos_control/scheduler.py](../../nodes/control/python/algoos_control/scheduler.py) | 按心跳/缓存/策略派发 |
| [nodes/control/python/algoos_control/aggregator.py](../../nodes/control/python/algoos_control/aggregator.py) | 结果幂等、短路、fallback 转换 |
| [nodes/control/python/algoos_control/submission_state.py](../../nodes/control/python/algoos_control/submission_state.py) | 提交状态机、最终判定 |
| [nodes/control/python/algoos_control/reaper.py](../../nodes/control/python/algoos_control/reaper.py) | 失联节点上的 case 回收 |
| [nodes/data/python/algoos_data/object_store.py](../../nodes/data/python/algoos_data/object_store.py) | 内容寻址 S3 对象存储 |
| [nodes/workers/public/python/algoos_nodes/agent_base.py](../../nodes/workers/public/python/algoos_nodes/agent_base.py) | Agent 公共基类、取消、心跳 |
| [nodes/workers/public/python/algoos_nodes/compile_agent.py](../../nodes/workers/compile/agent/algoos_compile/agent.py) | 编译池队列消费 |
| [nodes/workers/public/python/algoos_nodes/eval_agent.py](../../nodes/workers/eval/agent/algoos_eval/agent.py) | 评测、缓存、特判上传/Relay |
| [nodes/workers/public/python/algoos_nodes/special_agent.py](../../nodes/workers/special/agent/algoos_special/agent.py) | checker 执行、回传/fallback |
| [nodes/workers/public/python/algoos_nodes/native_client.py](../../nodes/workers/public/python/algoos_nodes/native_client.py) | Unix Socket IPC 客户端 |
| [nodes/workers/public/cpp/src/worker/socket_server.cpp](../../nodes/workers/public/cpp/src/worker/socket_server.cpp) | 有界队列、内联取消、JSON 帧 |
| [nodes/workers/public/cpp/src/sandbox/sandbox.cpp](../../nodes/workers/public/cpp/src/sandbox/sandbox.cpp) | 五层沙箱、wait4、取消/墙钟 kill |
| [nodes/workers/public/cpp/src/sandbox/classify.cpp](../../nodes/workers/public/cpp/src/sandbox/classify.cpp) | 唯一判定表，输出超限为 WA |
| [nodes/workers/public/cpp/src/worker/eval_service.cpp](../../nodes/workers/eval/cpp/eval_service.cpp) | 普通评测/特判 raw 运行 |
| [nodes/workers/public/cpp/src/worker/compile_service.cpp](../../nodes/workers/compile/cpp/compile_service.cpp) | 编译、build key、CE/SE |
| [nodes/workers/public/cpp/src/worker/special_service.cpp](../../nodes/workers/special/cpp/special_service.cpp) | checker exit 0/1/其他 |
| [nodes/workers/public/cpp/src/worker/cancel_registry.cpp](../../nodes/workers/public/cpp/src/worker/cancel_registry.cpp) | 取消边界和进程组 kill |
| [nodes/workers/public/cpp/src/runner/comparator.cpp](../../nodes/workers/public/cpp/src/runner/comparator.cpp) | 归一化比较、差异行 |
| [nodes/control/python/algoos_algorithms/policies.py](../../nodes/control/python/algoos_algorithms/policies.py) | 五种调度策略和 cache-aware |
| [nodes/control/python/algoos_algorithms/simulator.py](../../nodes/control/python/algoos_algorithms/simulator.py) | 离散事件模拟 |
| [tests/support/algoos_testing/local_cluster.py](../../tests/support/algoos_testing/local_cluster.py) | 真实本机 2/2/2 测试集群 |
| [deploy/scripts/local_cluster.sh](../../deploy/scripts/local_cluster.sh) | 本机多进程集群启停 |

---

## 12. 如何达到项目目标

| 目标 | 实现方式 |
|---|---|
| 正确性 | `classify()` 单一判定表；比较器；policy + golden/schema；9 条真实集群集成测试 |
| 隔离 | cgroup v2、namespace、seccomp、rlimit、只读根、独立进程组；PID 1 helper |
| 可恢复 | outbox、JetStream durable、`processed_messages`、`judge_id` 幂等、reaper |
| 可扩展 | compile/eval/special 三种 Worker 池；共享 queue 或按心跳路由 |
| 可调度 | FCFS/SJF/Aging-SJF/Earliest-Finish/Cache-aware；有序短路窗口；模拟器和 SA |
| 可观察 | PostgreSQL 状态、`per_test` API、节点心跳、evidence manifest |
| 可测试 | `LocalCluster` 真实服务夹具、`verify_*` 脚本、集成测试、实验运行器 |
| 可部署 | Compose、systemd 模板、cloud-init、inventory、KVM 参考拓扑 |

当前准确的验证边界：

- 本机 2/2/2 多进程 + 真实 MinIO 容器通过；
- 四机 KVM（四个节点，含 control）的 systemd 部署和跨机主链路通过；
- 生产 cgroup/seccomp 逐项、跨机故障注入和正式性能实验未执行；
- 不能把本机结果写成生产或完整云端结论。

跨机拆分方式：API、Control、编译池、评测池、特判池、PostgreSQL/Redis/NATS/MinIO
可以分别放在不同主机；Worker 节点只需要 NATS/MinIO/Redis 和本地 Native Worker，
不需要 PostgreSQL 或共享文件系统。具体端口、环境文件和 systemd 单元见
[deployment.md](../../deployment.md) 第 2 节和
[cluster_deployment.md](../operations/cluster_deployment.md)。

---

## 13. 扩展点

1. **增加一个 Worker**：复制主机名/配置，保持 `<role>-NN`，启动对应模板单元或
   `local_cluster.sh` 的节点数量环境变量。
2. **增加题目**：在 `problems/<problem_id>/problem.json` 添加测试文件和可选 checker，
   运行 `algoos import-problems`。
3. **增加调度策略**：在 `algoos_algorithms/policies.py` 的 `STRATEGIES` 和 `assign`
   中实现，更新 policy 和测试。
4. **调整判定**：只改 `nodes/workers/public/cpp/src/sandbox/classify.cpp` 的优先级和
   `classify` 分支；同时更新 policy、Schema 和测试。当前输出超限固定为
   `WA/OUTPUT_LIMIT`；`WA` 同时承载内容不匹配，二者用 reason 区分。
5. **调整节点数量**：评测由心跳自动发现；编译/特判由共享 durable 自动分摊，
   不需要改调度器。
