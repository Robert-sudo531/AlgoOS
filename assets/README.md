# 安装介质与比赛资料

- `os/` 保存 Debian 安装 ISO，供离线来宾安装使用。
- `contests/` 保存比赛题包、C/C++ 提交源码压缩包、提交记录与来源索引。展开的评测数据已逐文件与压缩包比对后清理，题面和题解 Markdown 保留。
- 正式题包转换直接读取 `contests/codeforces991/problems.zip`，在临时目录展开、校验并转换到指定输出位置。远程回放直接读取 `sources.zip`。
- 2055 的片段题包在 `problems.zip`，18 份参考源码及原索引在 `reference_sources.zip`；该场的官方测试完整性仍以来源索引为准。

查看[五场比赛索引](contests/codeforces_archives.md)与[Debian 离线部署说明](../deploy/offline/README.md)。

ISO 与压缩包属于本地实验物料，默认由 .gitignore 排除。备份与交接时应一并保存这些文件。
