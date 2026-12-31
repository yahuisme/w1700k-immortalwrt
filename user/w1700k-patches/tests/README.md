# W1700K ImmortalWrt 补丁回归测试

在仓库根目录运行。需要 Python 3、Bash、GNU patch 和 Node.js。以下命令使用共享测试环境的 `/opt/test-tools`，不是仓库自带工具。

## 离线回归

共享环境下，所有测试在同一 cgroup 内串行运行，内存硬限不超过 4 GiB，禁用 swap。

```sh
/opt/test-tools/bin/run-bounded-test /opt/test-tools/run-in-repo "$PWD" \
  python3 -m unittest discover -s user/w1700k-patches/tests -v
```

默认使用仓库内的固定输入，无需下载。`test_iwinfo_scan.py` 的频段过滤回放另需原生 `ucode` 和指向未定制 ImmortalWrt 源码根目录的 `TXPOWER_SOURCE`。未提供对应输入时，该用例和 `test_regdb.py` 的[完整回放](#regdb-完整回放)会分别跳过。

| 测试 | 校验范围 |
| --- | --- |
| `test_patch_integrity.py` | 对照已复核清单，核对活跃补丁（含 FullCone）的路径和 SHA-256；有意修改时，先核对上游和行为回归，再更新对应摘要。 |
| `test_hostapd_context.py` | `920` 在固定旧、新源码上零 fuzz 应用；增删行和旧版输出不变，保留新版关闭流程。清单中的 OpenWrt 与 ImmortalWrt 修订均为历史源码来源。 |
| `test_txpower_retry.py` | `911` 每次收到有效 BSS 功率通知都刷新；相同用户设置不一定产生新通知，不做自动重试。 |
| `test_txfree_cleanup.py` / `test_rro_cleanup.py` | `913` 截断消息时完成已有回收与唤醒；`914` 在丢弃或 skb 分配失败时归还缓冲区。 |
| `test_iwinfo_scan.py` | 在固定 iwinfo 与官方 `100-multi_radio.patch` 上回放 `998` / `999`，校验射频选择、临时 STA 扫描和按实际频率生成的功率列表。 |
| `test_channel_analysis.py` | 执行实际 LuCI 扫描和 RPC 分批路径，校验本机频率、邻居缓存和频段选项卡。可用 `LUCI_CHANNEL_SOURCE` 指定与夹具字节匹配的 `modules/luci-mod-status`。 |
| `test_watchdog_timeout.py` | `001` 的 timeout / frequency 协商、挂起定时器、停止/恢复和 last-confirmed 回退。 |

夹具清单保留原始修订和校验和；历史 OpenWrt 输入用于重放已验证的源码差异，不代表继续构建 OpenWrt。测试覆盖补丁应用、源码约束和行为模型，不编译或运行内核 C，不进行真实射频扫描、ioctl 或硬件操作。

## regdb 完整回放

将以下两个路径替换为未定制的 ImmortalWrt 源码目录（含 regdb 配方和官方补丁）和配方指定的源码归档。

```sh
/opt/test-tools/bin/run-bounded-test /opt/test-tools/run-in-repo "$PWD" \
  env REGDB_SOURCE_IMMORTALWRT=/path/to/pristine/immortalwrt \
  REGDB_ARCHIVE=/path/to/wireless-regdb.tar.xz \
  python3 -m unittest discover -s user/w1700k-patches/tests -p test_regdb.py -v
```

测试校验归档的 `PKG_HASH`，在临时目录执行 `user/default/custom.sh` 的 regdb 检查与复制步骤，确认保留原生 `500`、`600`，拒绝缺失或改变的 `600`，然后零 fuzz 应用补丁链。当前链与旧 ImmortalWrt 链的完整 `db.txt` 必须逐字节一致。

历史 `610` 夹具原样提取自 [packages 集中补丁基线 `14cc379`](https://github.com/yahuisme/packages/commit/14cc379984cc45cf10c6ce228fb44944bfa4f6af) 中的 ImmortalWrt 快照。测试核对解压后的补丁字节，不依赖旧 checkout。

## 构建路径回归

在仓库根目录直接测试已签入的 `user/default`。`test_native_fixes.py` 和 `test_mt76_payloads.py` 用固定夹具回放平台与 mt76 补丁；`test_shared_patch_source.py` 检查完整定制流程。仓库 `tests/` 下的可选源码回放需区分以下输入：

- 完整定制：`TXPOWER_SOURCE` 指向**未定制**的 ImmortalWrt 源码根目录。按同一构建记录的 `revisions.json` 准备 `feeds/packages` 和 `feeds/luci`，分别提供 curl 的 `Makefile` 和原生 `flash.js`。可用 `DEVICE_FLASH_JS` 单独指定该文件；设置 `DEVICE_BASE_PO` 可同时使用原生简体中文翻译。
- 配置、DTS、迁移和缓存键：`W1700K_PREPARED_SOURCE` 指向已定制、含 `.config` 的 ImmortalWrt Git 工作树，`HEAD` 为定制前的官方提交。不要使用启动器提供的通用运行时目录。
- FullCone：`FIREWALL4_SOURCE` 指向独立的 firewall4 `3722eadc` 源码根目录（含 `root/`），模板回放需要 `ucode`。刷新测试另需从未定制的 ImmortalWrt `package/network/config/firewall4/` 指定 `FIREWALL4_NATIVE_RECIPE`（`Makefile`）和 `FIREWALL4_NATIVE_PATCH`（`patches/001-firewall4-add-support-for-fullcone-nat.patch`）。

跳过的测试不计入通过数。源码与夹具验证不替代固件构建或实机验收。
