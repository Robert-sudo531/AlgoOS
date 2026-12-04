# 节点代码导读

```text
nodes/
  control/
    python/       API、CLI、Web、在线调度、聚合与状态机
    systemd/      API 与 control 服务单元
  data/
    python/       PostgreSQL、MinIO、NATS 的客户端与访问封装
    migrations/   数据库表结构
    deploy/       data VM 上四项基础服务的 Compose
  workers/
    public/
      cpp/        三池共用的协议、沙箱、比较器与 socket 服务
      python/     公共 Agent、配置和跨语言协议
    compile/      编译 Agent、原生服务、配置、单元与编译配置测试
    eval/         评测 Agent、原生服务、配置与单元
    special/      特判 Agent、原生服务、配置与单元
```

从 [control](control/README.md) 阅读提交入口，从 [data](data/README.md) 阅读数据访问与表结构，从 [workers](workers/README.md) 阅读三个执行池。离线规划程序直接位于根目录的 [planning](../planning/README.md)。

目录表达模块归属。data 的 PostgreSQL、MinIO、NATS 和 Redis 服务部署在 data VM；数据访问客户端由需要它的 control 或 Agent 进程调用。每个 Python 包保留独立包名，根 pyproject.toml 统一打包与锁定依赖。
