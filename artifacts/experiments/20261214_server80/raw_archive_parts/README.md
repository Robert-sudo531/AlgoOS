# `server80_raw_complete_20261214.tar.gz` 分卷归档

原始全量备份 `server80_raw_complete_20261214.tar.gz` 体积为 **107.85 MiB**（113,090,648 字节），超出 GitHub 单文件 100 MiB 硬性上限，因此按每卷不超过 19.1 MiB 无损切分为 6 个分卷上传。

## 分卷清单

| 文件名 | 大小 | SHA-256 |
| :--- | :---: | :--- |
| `server80_raw_complete_20261214.tar.gz.part00` | 19.07 MiB (20,000,000 B) | `f4015ec55c2dae51bc8dc7f775388873c970efde109d9addb9d09b91c21167e8` |
| `server80_raw_complete_20261214.tar.gz.part01` | 19.07 MiB (20,000,000 B) | `6f3c390722fe977f30094575cbafb8ba3592e2acb0653378dbe8713fc70b082e` |
| `server80_raw_complete_20261214.tar.gz.part02` | 19.07 MiB (20,000,000 B) | `c501430b86568825c9b53d68a8775de384bbbd37b4b3f7958ef40434bce8cbe4` |
| `server80_raw_complete_20261214.tar.gz.part03` | 19.07 MiB (20,000,000 B) | `8de2431d3158ab078211cd7814bde79420c672930fcb6f2b7d91a76665ffa6dc` |
| `server80_raw_complete_20261214.tar.gz.part04` | 19.07 MiB (20,000,000 B) | `e955b7ea93abd31332c1670b4e0929852213530da3363218bd677261ded920d0` |
| `server80_raw_complete_20261214.tar.gz.part05` | 12.48 MiB (13,090,648 B) | `7054ce4d8b34bbe059a8c8c63217dc84de9897892f973796813c277acb5b2cb3` |

合并后目标文件：`server80_raw_complete_20261214.tar.gz`（113,090,648 字节，SHA-256：`80261476022907af5345f4b35085e5747bf5998203478dc0d103735dec61ca11`）。

## 合并与校验命令

### Linux / macOS
```bash
cd artifacts/experiments/20261214_server80/raw_archive_parts
cat server80_raw_complete_20261214.tar.gz.part00 \
    server80_raw_complete_20261214.tar.gz.part01 \
    server80_raw_complete_20261214.tar.gz.part02 \
    server80_raw_complete_20261214.tar.gz.part03 \
    server80_raw_complete_20261214.tar.gz.part04 \
    server80_raw_complete_20261214.tar.gz.part05 \
    > ../server80_raw_complete_20261214.tar.gz
sha256sum -c SHA256SUMS
```

### Windows (CMD)
```cmd
cd artifacts\experiments\20261214_server80\raw_archive_parts
copy /b server80_raw_complete_20261214.tar.gz.part00+server80_raw_complete_20261214.tar.gz.part01+server80_raw_complete_20261214.tar.gz.part02+server80_raw_complete_20261214.tar.gz.part03+server80_raw_complete_20261214.tar.gz.part04+server80_raw_complete_20261214.tar.gz.part05 ..\server80_raw_complete_20261214.tar.gz
certutil -hashfile ..\server80_raw_complete_20261214.tar.gz SHA256
```
