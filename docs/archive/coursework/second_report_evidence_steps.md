# 第二次汇报：本机运行与截图操作单

日期：2026-11-24。对应当前 **19 页 PPT**《AlgoOS_版式修订版》；操作依据是根目录 [deployment.md](../../../deployment.md)。本文是操作步骤，尚未记录本次复跑成功。

先完成“启动 → 健康检查 → A+B 正确提交 → 编译错误 → 截图 → 停止”。这些足够补主要演示，不必在汇报前跑完整实验矩阵。下面命令从同一个终端依次执行；出现错误先停在该步，保留输出。

**取材目标先按“3张核心截图＋3张小表”准备**：服务健康、AC详情、CE详情三图；恢复／去重、功能验证、六份提交对照三表。表格可从已有记录制作，来源日期随表保留。不是每条命令都需要截图，下文逐步注明。

## 0. 先处理的汇报修改

已核对 PPT、正稿和现有运行记录：主要内容一致，版式清楚，六份提交与九项集成测试的数字正确。PPT 和原正稿本次保留不动；带换页提示的副本是同目录的 `正稿_含换页提示.docx`，使用实际幻灯片页码。

| 位置 | 汇报前怎么处理 |
| --- | --- |
| 页脚编号 | 实际共有19页，包含4张章节页、1张致谢页。旧页脚仍是“02/14”等逻辑编号，统一成实际页码；本单和换页提示都按实际页码。 |
| P7 提交链路 | 特判分支的检查程序目前悬在流程下方，补一条“检查结果 → 聚合”的回传箭头。下方空框可放本次 AC 查询结果，或删除空框保留流程图。 |
| P8、P11、P12、P13 | 分别补可靠性记录、集成测试摘要、指标采集表、实际展示图。后文给出取证操作；无需每页放一整张终端图。 |
| P9、P16、P18、P19 | 调度取舍与下一轮实验可保留示意图、路线图或参数表。尚未实施的实验用“下一轮采集／实验计划”表达，把多余 `RESULT SLOT` 空框移除。 |
| P13、P15 | 按实际填写本次部署、浏览器操作和成员复现状态；完成之后再换成本次日期的截图。 |
| P14 章节页 | 三个标签建议改为“部署复现／验证重点／实验计划”，衔接随后的进度与下一步。 |
| 正稿与讲述 | 第10段的已有记录版和现场演示版选一版排练；标题前的 `###` 可在最终排版时去掉，原文保留供查阅。章节页短暂停留，不新增长段口播。 |

建议你讲 **P1–13**，应用负责人从 **P14** 接入，讲 **P15–16** 和 **P17** 谢幕；P18–19答疑按专长回答。应用负责人可结合现有方案补充以下具体部署顺序，约40–60秒：

> 接下来先确认目标虚拟机的网络、端口和资源配额，准备数据库、消息队列、对象存储和 Redis；再按角色启动控制端、编译、评测和特判服务，检查连通与心跳；最后复跑正确提交、编译错误和恢复场景，核对结果。环境稳定以后，再用固定负载开展节点和策略对照。

这段是后续部署安排；实际完成情况由应用负责人复跑后补充。封面当前日期为2026-11-25，按最终汇报日期确认。定稿时再准备一份离线录屏，并共同排练交接和翻页。

## 1. 进入目录，创建本次证据文件夹

```bash
cd /media/robert/WindowsD/active/2026-27_autumn_courses/innovation_training
git status --short --branch
export REPORT_EVIDENCE="$PWD/artifacts/verification/$(date -u +%Y%m%dT%H%M%SZ)_report_lhy"
mkdir -p "$REPORT_EVIDENCE"
mkdir -p "$REPORT_EVIDENCE/images" "$REPORT_EVIDENCE/tables" "$REPORT_EVIDENCE/videos"
git rev-parse HEAD | tee "$REPORT_EVIDENCE/git_commit.txt"
date -Is | tee "$REPORT_EVIDENCE/run_date.txt"
printf '%s\n' "$REPORT_EVIDENCE"
set -o pipefail
```

`REPORT_EVIDENCE` 是本次保存位置，记下最后打印的路径。此处不切换分支、不提交、不合并；已有讲稿、PPT 等改动保留。

**本步产出：** `git_commit.txt`、`run_date.txt` 和三个素材子目录。**无需截图**，提交号和日期用于给后面的图表注明来源。

后面的 PNG 保存到 `images/`，表格原始数据或整理稿放 `tables/`，录屏放 `videos/`。可以用系统截图工具手动保存；终端先放大字体，保留命令与相关结果，裁掉无关桌面和长篇滚屏。截图右下角或PPT页脚写明运行日期与版本，账号、口令和令牌留在画面之外。

## 2. 检查前置环境

逐条运行：

```bash
uname -m
python3 --version
g++ --version
cmake --version
ninja --version
uv --version
pkg-config --modversion json-c libseccomp
docker version
docker compose version
```

需要 Linux x86_64、Python 3.13+、g++ 16+、CMake 3.28+、Ninja、uv、json-c/libseccomp 开发库，以及可访问的 Docker 和 Compose。`docker version` 应同时显示 Client 和 Server。

- 缺命令、Docker 无 Server 或权限不足：保存出错文字，先补对应环境，再继续。本单不要求自动安装软件。
- 第一次部署需下载依赖和镜像，给这一步预留时间。
- 端口已被其他服务占用时，不要随手结束进程；先记录哪个端口冲突。

**本步产出：** 确认各工具版本及 Docker Server 可用；需要时把版本文本记入备注。**无需主演示截图。** 若导师需要环境说明，可选拍 `00_environment.png`：只保留系统、Python、编译器与 Docker 版本，放答疑或备注，不占正文主图。

## 3. 准备配置、依赖与 C++

```bash
cp -n deploy/compose/.env.example deploy/compose/.env
uv sync
export PATH="$PWD/.venv/bin:$PATH"
cmake -S cpp -B build/cpp -G Ninja -DCMAKE_BUILD_TYPE=RelWithDebInfo
cmake --build build/cpp --parallel 2
./build/cpp/algoos-core-tests | tee "$REPORT_EVIDENCE/core_tests.txt"
echo $?
```

预期构建成功、最后退出码 `0`。普通用户可能看到 `skip: sandbox test requires root`，如实保留并把该项标为未验证；这里按普通用户流程运行。

`cp -n` 保留已有配置。若已有 `.env` 曾改过账号、端口，要按部署指南同步相应 `ALGOOS_*` 环境变量；不要把配置内容贴进截图。若 CMake 提示旧缓存来自其他路径，保留报错后处理，不直接删除仓库文件。

**本步产出：** C++ 构建产物与 `core_tests.txt`。**无需主演示截图。** 可选拍 `00_core_tests.png`：终端显示测试命令、最后的通过／跳过信息、退出码；跳过信息一并保留。仅作为P11测试记录的备用图。

## 4. 启动并检查服务

```bash
bash deploy/scripts/local_cluster.sh start 2>&1 | tee "$REPORT_EVIDENCE/start.txt"
echo $?
bash deploy/scripts/local_cluster.sh status | tee "$REPORT_EVIDENCE/status.txt"
uv run algoos doctor | tee "$REPORT_EVIDENCE/doctor.txt"
bash deploy/scripts/check_health.sh | tee "$REPORT_EVIDENCE/health.txt"
uv run algoos nodes | tee "$REPORT_EVIDENCE/nodes.json"
```

预期：启动退出 `0`；`doctor` 四项通过；API 健康检查通过；节点列表通常有 `compile-01/02`、`eval-01/02`、`special-01/02`，状态 `ALIVE`。这是**一台机器上的多进程节点**。若自行改过节点数量，按实际数量说明。

刚启动可等几秒再运行 `nodes`。不能仅凭脚本最后一行“ready”判断所有环节成功。

**本步产出与截图：**

| 文件 | 画面怎么拍 | 放哪页 |
| --- | --- | --- |
| **`01_health.png`（核心）** | 运行 `uv run algoos doctor` 和 `bash deploy/scripts/check_health.sh` 后，截取命令、四项服务检查结果与API健康结果；让通过状态和服务名称清晰可读。 | P13演示的小图；P15说明本次复现时可引用。 |
| `01_nodes.png`（可选） | 截 Web 的“节点心跳”表，保留节点ID、角色、状态和槽位；或截 CLI 节点列表的清晰部分。数量以实际运行结果为准。 | P13备用；P6架构说明时可作实际配置补图。 |

健康与节点能在一屏清楚显示时，也可合为 `01_health_nodes.png`；放不下就分开拍。不要为合图把终端文字缩得难以阅读。

失败时先查看相关日志：

```bash
tail -n 40 work/cluster/logs/api.log
tail -n 40 work/cluster/logs/control.log
```

保存报错摘要，避免把含凭据的配置或整段环境变量上传。需要停止时直接跳到第 8 步。

## 5. 导入题目，完成 AC 与 CE 两份提交

### 5.1 导入

```bash
uv run algoos import-problems | tee "$REPORT_EVIDENCE/import.txt"
uv run algoos problems | tee "$REPORT_EVIDENCE/problems.json"
```

预期能看到 `a_plus_b`。先用自带 A+B 样例取得清晰证据，竞赛题可另行补跑。

**本小步产出：** `import.txt`、`problems.json`。**无需截图**；题目列表留作核对材料。

### 5.2 正确提交 AC

```bash
uv run algoos submit --problem a_plus_b --file examples/a_plus_b.cpp --evaluation-mode all_cases --strategy fcfs > "$REPORT_EVIDENCE/ac_submit.json"
cat "$REPORT_EVIDENCE/ac_submit.json"
REPORT_AC_ID=$(uv run python -c 'import json,sys; print(json.load(open(sys.argv[1]))["file_id"])' "$REPORT_EVIDENCE/ac_submit.json")
uv run algoos status "$REPORT_AC_ID" | tee "$REPORT_EVIDENCE/ac_result.json"
```

若仍在 `QUEUED/COMPILING/EVALUATING`，等一两秒，重新运行最后一行查询。预期最终 `status=FINAL`、`verdict=AC`，`per_test` 中两个点都为 AC。节点分配以实际 `node_id` 为准，不预先承诺一人一点。超过约一分钟仍无结果，查看 API、控制面和对应节点日志。

**本小步产出：** `ac_submit.json`、终态的 `ac_result.json`。先保存数据，第6步优先拍 Web AC 详情。**CLI备用图 `02_ac_result.png`** 应保留提交号、最终AC、两个测试点的AC及执行节点；可在编辑器打开JSON，收起不相关字段后截图。Web图清晰时，这张CLI图无需重复拍。

### 5.3 编译错误 CE

```bash
uv run algoos submit --problem a_plus_b --file examples/compile_error.cpp --evaluation-mode all_cases > "$REPORT_EVIDENCE/ce_submit.json"
cat "$REPORT_EVIDENCE/ce_submit.json"
REPORT_CE_ID=$(uv run python -c 'import json,sys; print(json.load(open(sys.argv[1]))["file_id"])' "$REPORT_EVIDENCE/ce_submit.json")
uv run algoos status "$REPORT_CE_ID" | tee "$REPORT_EVIDENCE/ce_result.json"
```

同样查询到终态后保存。预期 `verdict=CE`、有 `compile_log`，且 `per_test=[]`，即未派发评测测试点。

**本小步产出：** `ce_submit.json`、终态的 `ce_result.json`。第6步优先拍 Web CE 详情。**CLI备用图 `03_ce_result.png`** 应保留提交号、CE、`compile_log`中的语法错误诊断和`per_test=[]`。Web不可用时，用这张图和AC的CLI图替代，放P13；P7可复用一张局部图。

两个结果都查到终态后，保存一份限定为本次 CLI 两例的摘要；这一步只读取刚才保存的结果，不再启动服务：

```bash
uv run python - <<'PY'
import json, os
from datetime import datetime, timezone
from pathlib import Path
root = Path(os.environ["REPORT_EVIDENCE"])
ac = json.loads((root / "ac_result.json").read_text())
ce = json.loads((root / "ce_result.json").read_text())
checks = {
    "ac_two_points": ac.get("status") == "FINAL" and ac.get("verdict") == "AC"
        and len(ac.get("per_test", [])) == 2
        and all(p.get("verdict") == "AC" for p in ac["per_test"]),
    "ce_without_eval": ce.get("verdict") == "CE" and ce.get("per_test") == [],
}
manifest = {
    "scope": "report_cli_ac_ce_only", "data_source": "cluster",
    "executed_by": "lhy", "recorded_at": datetime.now(timezone.utc).isoformat(),
    "git_commit": (root / "git_commit.txt").read_text().strip(),
    "checks": checks, "status": "PASSED" if all(checks.values()) else "INCOMPLETE",
    "browser_verification": "待人工补充", "screenshots": "待人工补充",
}
(root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(manifest, ensure_ascii=False, indent=2))
PY
```

若显示 `INCOMPLETE`，回到对应查询步骤检查；服务健康、浏览器和截图的完成情况仍按实际单独记录。

**本小步产出：** `manifest.json`，作为本次两例验证的文字摘要。**无需截图**，保留文件即可。

## 6. 打开 Web，取得直观截图

浏览器打开 `http://127.0.0.1:8080/`，在“提交记录”点击刚才的提交编号，依次检查：

1. AC 详情：最终判定、测试点、执行节点、CPU、墙钟和内存。
2. CE 详情：编译诊断，没有测试点运行记录。
3. 节点心跳：角色、状态与最近心跳。

**本步产出与截图：**

| 文件 | 截图时必须能看见什么 | 放哪页 |
| --- | --- | --- |
| **`04_web_ac.png`（核心）** | 展开本次AC提交的“结果详情”。保留提交号、题目、最终判定和两个测试点；表中尽量包含测试点ID、执行节点、判定、CPU、墙钟、内存及单位。点击页面空白处去掉遮挡，适当滚动或调整窗口，使详情表清晰。 | P13主图；P7可复用局部。 |
| **`05_web_ce.png`（核心）** | 展开本次CE提交。保留提交号、CE、编译诊断，及没有运行测试点的详情区域。长诊断截能看清语法错误的部分，完整文本仍保存在JSON里。 | P13与AC对照，可交替放映；P7编译失败分支可引用。 |

两张图都放到 `images/`。无需把提交列表、节点表和全部页面同时塞进一张图；节点表可另拍 `01_nodes.png`。若两张大图放在P13显得太小，AC作主图，CE做局部小图或通过录屏切换。

想证明“浏览器提交”也已复现：在页面选 `a_plus_b`、FCFS、全部测试点，把 `examples/a_plus_b.cpp` 内容粘到源码框，点击“提交评测”，等待 AC 后再截图。否则只写“浏览器查到了本次 CLI 提交结果”。

页面暂时打不开或请求返回 401 时，保留终端提交与查询证据即可。当前静态页面未自动附带 Bearer 令牌；如果环境启用了 API 令牌，可先用已配置相同令牌的 CLI 验证，不为演示随意改鉴权配置。

数值缺失时保留页面的 `—`。CPU/墙钟单位为 ms，页面内存显示 MiB；内存字段不等于已完成真实 OOM 验证。页面底部模拟区要保留“离散事件模拟”标题。

录屏控制在 60–90 秒：健康/节点 → AC 详情 → CE 详情。录之前先完整操作一遍。

**视频产出：** `videos/01_demo.mp4`，清楚展示上述顺序。P13现场演示时备用；录屏与截图使用同一次运行，口播说明采用了哪种展示方式。

## 7. 有余力再补专项或真实轨迹

这部分不是主演示的前置。先停止第 4 步的常驻集群，再一次运行一个命令；每项结束后检查结果，再决定下一项。

```bash
bash deploy/scripts/local_cluster.sh stop
PYTHONPATH=python uv run python scripts/verify_special_flow.py --actor lhy
```

输出目录在 `artifacts/verification/<时间>_special_flow/`，预期 `manifest.json` 为 `status=PASSED`、`exit_code=0`。这次复跑可用于 **P11 功能验证**：特判、用户取消、有序短路。

**可选图 `06_special.png`：** 在编辑器打开本次 `manifest.json`，截通过状态和有代表性的场景结果，如checker返回AC／WA、用户取消、短路。放P11备用。正文优先使用功能验证小表，不必贴整页JSON。

可靠性单独运行：

```bash
PYTHONPATH=python uv run python scripts/verify_reliability_flow.py --actor lhy
```

检查对应 `reliability_flow/manifest.json` 是否通过，再为 **P8 可靠性**补缓存、去重、重启、失联重派、fallback 的证据。单张截图选最清楚的一例即可，不把日志铺满一页。

**可选图 `07_reliability.png`：** 打开本次可靠性 `manifest.json`，搜索 `rows_before`、`rows_after`，让两个数值和对应场景名称一起可见，截出重复结果前后行数一致的部分。P8用它支撑“两个测试点重复回传后仍为两条结果”。也可据这些字段制作恢复／去重表，取代JSON截图。数值以实际输出为准。

若要重跑 P11 的集成测试：

```bash
uv run pytest -q -m integration
```

以本次实际通过项数为准；当前仓库旧记录是 9 项，不把同一组专项测试和集成项相加。

**可选图 `08_integration.png`：** 截测试命令和最后的 `passed / skipped / failed` 汇总。若采用原有9项记录，打开第9步所链接的旧 `pytest.log` 截 `9 passed` 一行，并保留“2026-11-16”来源标注。放P11的小图或答疑，不用截满全部测试日志。

若要为 **P12 数据**补一组六份提交的真实轨迹：

```bash
PYTHONPATH=python uv run python -m experiments.runner --count 6 --strategy cache_aware --actor lhy
```

末尾会打印 `artifacts/experiments/<时间>_cluster_cache_aware/`。打开该目录：

- `manifest.json`：确认 `data_source=cluster`、`record_count=6`、`correctness.matched=correctness.expected=6`，且无超时错误记录。
- `runs.csv`：从实际六行提取样例、预期、实际、派发数、节点。该配置前六份都是 A+B，覆盖 AC/WA/CE/RE/TLE/WR。
- `summary.json`：可展示“已能采集哪些指标”，不把一轮小样本写成正式提速结论。

上述专项脚本/运行器会自行启动临时集群并在结束后停止。P9 缓存调度图仍可用示意图，不要求这次补性能收益图。正式多策略、多节点、重复实验留到后续。

**轨迹产出：** 本次 `runs.csv`、`summary.json`、`manifest.json`。P12优先把CSV整理成可编辑的六行判定表，列为“样例／预期／实际”；如需加指标小表，用 `summary.json` 的实际值，逐项注明指标名和单位，并写明“一轮、所用策略、样本数”。可选截 `09_metrics.png` 保存原始摘要，作为核对附件；PPT里使用整理后的表格更容易阅读。

第7步整体为可选：没跑就用第9步已有记录做表并标原日期，不把专项复跑作为获取三张核心图的前置。

## 8. 结束并回传结果

对第 4 步启动的常驻集群，运行：

```bash
bash deploy/scripts/local_cluster.sh stop | tee "$REPORT_EVIDENCE/stop.txt"
bash deploy/scripts/local_cluster.sh status
```

`stop` 保留容器卷中的数据；本次不使用 `clean` 或重置脚本。关闭浏览器不会停止后台服务。

**本步产出：** `stop.txt` 与结果汇总。**无需PPT截图**；若停止时报错，保存报错文字用于排查。

回传一小段汇总即可：

```text
版本：git_commit.txt 中的提交号；运行人/日期：……
环境检查：通过 / 卡在……
doctor 与节点：……
AC：……；CE：……；浏览器提交/查询：……
证据目录：……；截图/录屏：……
专项/真实轨迹：未运行 / 目录与实际结果……
已停止服务：是 / 否
```

## 9. 来不及复跑时，怎样用已有证据

这些均为 **2026-11-16 仓库记录**，PPT 页脚保留日期；本次失败或未完成不改写为成功。

| 放哪页 | 可使用的材料 |
| --- | --- |
| P8 可靠性 | [reliability manifest](../../../artifacts/verification/20261116T135725Z_reliability_flow/manifest.json)：重复结果行数 2→2，以及重启、重派等场景。 |
| P11 功能验证 | [special manifest](../../../artifacts/verification/20261116T135655Z_special_flow/manifest.json)；[集成日志](../../../artifacts/verification/20261116T135504Z_minio_integration/pytest.log)中的 9 passed。 |
| P12 数据 | [六份真实提交 CSV](../../../artifacts/experiments/20261116T140112Z_cluster_cache_aware/runs.csv)：全部 A+B，匹配预期 6/6；只一轮 cache_aware，不作为提速证明。 |
| P13 展示 | 同一 CSV 中 AC 派发 2 个点、涉及 eval-01/eval-02，CE 派发 0；可做简洁两行对照表。 |
| P15–16 进度与下一步 | 填本次完成与阻塞；目标 VM、跨机、完整隔离和正式实验继续保留计划。 |

本机模式默认关闭 cgroup/namespace/seccomp。复制来的旧截图、模拟图和本次真实运行要分别标明来源；无需为了填满页面补造实验图。

**本步产出：** 从已有文件整理三张可编辑表：`tables/01_recovery`、`tables/02_validation`、`tables/03_correctness`。可直接在PPT中制作，再把使用的字段、来源路径和日期记在备注；不用先将表格截成图片。具体表头和内容见文末汇总。

## 10. 三人讲述时怎样交接

建议系统负责人讲 **P1–13**；应用负责人从 **P14 章节页**接入 **P15 进度、P16 下一步、P17 谢幕**，讲自己做过的部署/操作复核和接下来的安排。**P18–19** 为答疑备用。分工按实际准备情况调整。

交接句：“前面介绍了系统链路和已有验证。接下来请应用负责人介绍成员复现与演示准备的实际情况，以及下一轮部署和实验安排。”

应用负责人只需报告实际运行、截图、问题和演示准备；尚未完成的事项写下一步，不需要为汇报新增方案开发。

## 11. 最终放入PPT的图表清单

**优先完成下面的3图3表。** Web不可用时，AC／CE两图换成CLI备用图即可，已有数据表仍可制作。以下页码均为实际19页PPT的页码。

| 材料 | 文件／制作方式 | 画面或表格内容 | PPT位置 |
| --- | --- | --- | --- |
| 图1 服务健康 | `images/01_health.png` | doctor四项服务与API健康结果，清楚显示本次检查成功。 | P13角落或演示开场；P15可引用。 |
| 图2 AC结果 | `images/04_web_ac.png`；备用`02_ac_result.png` | 提交号、AC、两个测试点、执行节点；Web图包含实际CPU／墙钟／内存字段。 | **P13主图**，P7可裁剪复用。 |
| 图3 CE结果 | `images/05_web_ce.png`；备用`03_ce_result.png` | CE、编译诊断、未运行测试点。 | **P13对照图**；可用录屏切换展示。 |
| 表1 恢复／去重 | `tables/01_recovery`，原生PPT表 | 列“场景／操作／实际结果”：例如重复回传前后结果数2→2；代理重启、失联重派和特判回退按manifest中已通过的场景填写。 | **P8可靠性**，原示意图可保留在旁边。 |
| 表2 功能验证 | `tables/02_validation`，原生PPT表 | 列“验证类别／覆盖内容／结果”：基线六类样例、特判与取消／短路、可靠性、真实MinIO集成。各批分别写结果，9项仅属于集成测试。 | **P11功能验证**，可配`08_integration.png`的小幅节选。 |
| 表3 六份提交 | `tables/03_correctness`，原生PPT表 | 列“样例／预期／实际”，六行依次AC、WA、CE、RE、TLE、WR；全部A+B，数据来自选定那次`runs.csv`。旁注日期、策略、运行次数与缓存命中率。 | **P12数据采集**，已有六行表可直接核对更新。 |

P13已有的两行“提交／判定／派发测试点数／节点”表可继续使用。若替换为本次结果，节点和派发数从本次 `ac_result.json`、`ce_result.json`核对，图片上的日期与表格一致。

其余页按下面处理，避免为每页填一个运行截图：

| 页码 | 需要的材料 | 是否需要新增运行截图 |
| --- | --- | --- |
| P1、P2、P5、P10、P14、P17 | 封面、章节页、致谢及讲述交接。 | 不需要。 |
| P3、P4、P6 | 排队场景、任务依赖和当前架构图。 | 保留现有可编辑示意图；P6可选加`01_nodes.png`。 |
| P7 | 提交链路图，补齐特判结果回到聚合的箭头。 | 可复用AC图局部，无需另跑一组。 |
| P8 | 恢复／去重表及一个具体例子。 | 表1已足够；有本次专项结果再加`07_reliability.png`。 |
| P9 | 缓存位置与排队长短的取舍示意。 | 不需要，保留“示意”标记。 |
| P11 | 功能验证分类表。 | 表2为主，测试日志节选为可选。 |
| P12 | 六份提交判定表；有需要再加实测指标小表。 | 表3为主，不必拍CSV编辑器整屏。 |
| P13 | 本次AC／CE画面或已有运行记录展示。 | 核心图2、图3放这里；录屏保存为`videos/01_demo.mp4`。 |
| P15 | 成员本次复现状态、目标环境准备情况。 | 以实际进度更新文字；图1可引用，已完成项才填完成。 |
| P16 | 部署与下一轮实验路线图。 | 不需要结果图，移除空的待补实验框。 |
| P18、P19 | 策略说明、实验控制参数、验证计划。 | 用已有表格；详细日志放备用材料。 |

最后检查：正文图表能读清，图表注明日期和来源，口播第10段与展示版本一致，PPT页脚与实际页码一致；把录屏和最终PPT一起带到汇报电脑。
