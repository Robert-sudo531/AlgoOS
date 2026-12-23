# 固定的官方源码

本目录保留 DOMjudge 9.0.1 的完整官方发行包与校验文件，供新 clone 离线恢复相同源码；原始许可证、依赖和测试资料均在发行包中。下载来源为 [官方发行目录](https://www.domjudge.org/releases/)。该版本发行包按本项目要求单独允许纳入 Git，其他归档的忽略规则保持原样。

在仓库根目录运行：

```bash
python3 domjudge/fetch_upstream.py
python3 domjudge/fetch_upstream.py --verify
```

第一条恢复 `domjudge/upstream/domjudge-9.0.1/`，第二条逐文件检查展开结果与发行包一致。NTFS 无法表示上游某个故意构造的非法文件名时，完整源码原样存入 `~/.local/share/algoos/domjudge-upstream/`，项目目录建立本机链接；新 clone 重新运行脚本即可。展开目录和本机链接不入库，原始源码不改名、不裁剪。

镜像离线包保存在工作目录，并记录镜像 digest 与包哈希；实际容器运行版本以本批实验清单为准。上游源码阅读与容器运行镜像分别记录。
