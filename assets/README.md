# 安装介质与比赛资料

- `os/` 保存 Debian 安装 ISO，供离线来宾安装使用。
- `contests/` 保存比赛题包、C/C++ 提交源码压缩包、提交记录与来源索引。展开的评测数据已逐文件与压缩包比对后清理，题面和题解 Markdown 保留。
- 正式题包转换直接读取 `contests/codeforces991/problems.zip`，在临时目录展开、校验并转换到指定输出位置。远程回放直接读取 `sources.zip`。
- 2055 的片段题包在 `problems.zip`，18 份参考源码及原索引在 `reference_sources.zip`；该场的官方测试完整性仍以来源索引为准。

查看[五场比赛索引](contests/codeforces_archives.md)与[Debian 离线部署说明](../deploy/offline/README.md)。

`assets/` 下的 ZIP 使用普通 Git 跟踪。服务器克隆包含这些文件的分支后，即可直接读取题包和源码包，无需 Git LFS。Debian 安装 ISO 在各机单独准备，放在 `assets/os/`，由 `.gitignore` 排除。
