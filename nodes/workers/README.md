# 执行池代码导读

每个目录对应一类可以独立部署的节点。一个节点内运行 Python Agent 和 C++ Worker，增加同角色 VM 就扩展该池。

| 目录 | 先读 Agent | 再读 C++ | 队列 |
|---|---|---|---|
| compile | `compile/agent/algoos_compile/agent.py` | `compile/cpp/compile_service.cpp` | 共享 `algoos.compile.task`，结果到 control |
| eval | `eval/agent/algoos_eval/agent.py` | `eval/cpp/eval_service.cpp` | 定向 `algoos.eval.task.<node_id>`，普通结果到 control，需特判时提交 special |
| special | `special/agent/algoos_special/agent.py` | `special/cpp/special_service.cpp` | 共享 `algoos.special.task`，定向回原 eval 或 fallback |

每池的 `config/` 有节点配置样例，`systemd/` 有 Worker/Agent 单元，`cpp/main.cpp` 创建本机 Unix socket 服务。公共 Agent 行为在 `nodes/workers/public/python/algoos_nodes/agent_base.py`，公共协议、沙箱和 IPC 服务在 `nodes/workers/public/cpp/`。CLI 直接使用各池的正式包，公共包只维护跨池功能。

使用根 CMake 构建时，三个产物仍输出至 `build/cpp/algoos-{compile,eval,special}`。单独 `cmake -S nodes/workers/public/cpp -B build/cpp` 同样可用。Python 的根 `pyproject.toml` 统一打包三个池，`uv sync` 会安装新包路径。制作模板时在来宾运行 `install_node.sh --install-only <role>`，克隆机完成身份注入后再启用实例。

选手 C 与 C++ 的标准由 `protocol/policy_v1.json` 统一定义。API、Agent 和 CMake 生成的原生允许清单使用同一份配置。源码对象以哈希存放，编译时根据 profile 使用对应源文件扩展名、编译器和 `-std=` 参数。
