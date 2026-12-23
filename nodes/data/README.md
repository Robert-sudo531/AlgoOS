# 数据模块与 data VM

| 位置 | 内容 | 调用或运行位置 |
|---|---|---|
| [python/algoos_data/database.py](python/algoos_data/database.py) | Database、事务上下文、SQL 迁移 | control 内调用，通过 PostgreSQL 协议连接 data |
| [python/algoos_data/object_store.py](python/algoos_data/object_store.py) | ObjectStore、源码/二进制/测试对象键、哈希校验 | API、导入工具和各 Agent 内调用，通过 S3 API 连接 data |
| [python/algoos_data/broker.py](python/algoos_data/broker.py) | Broker、JetStream 发布与消费 | control 和 Agent 内调用，通过 NATS 连接 data |
| [migrations/](migrations/) | PostgreSQL 表、索引与迁移历史 | 由 control 的 Database.migrate() 执行 |
| [deploy/compose.yml](deploy/compose.yml) | PostgreSQL、MinIO、NATS、Redis 与持久卷 | 在 data VM 内启动 |

```mermaid
classDiagram
    class Database {
        +connect()
        +transaction()
        +migrate()
    }
    class ObjectStore {
        +source_key(digest)
        +put(key, bytes)
        +fetch_verified(kind, digest)
    }
    class Broker {
        +publish(subject, payload, msg_id)
        +pull(subject, durable)
    }
    class PostgreSQL
    class MinIO
    class JetStream
    Database --> PostgreSQL
    ObjectStore --> MinIO
    Broker --> JetStream
```

PostgreSQL 保存提交元数据和结果，MinIO 保存源码正文与运行对象。一次提交通过 source_hash 将这两部分关联，查询流程见[代码导读](../../docs/design/implementation_logic.md#21-提交接口源码与数据库写入)。
