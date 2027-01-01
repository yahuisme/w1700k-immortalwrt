# W1700K 补丁说明与来源

基于 ImmortalWrt `master`。按组件和编号查找补丁，原作者和提交信息见补丁头部。不同组件可能使用相同编号。

## 引导与升级

| 组件 | 补丁 | 用途与来源 |
| --- | --- | --- |
| Chainloader | [U-Boot DRAM](../default/999-w1700k-dram.patch) | 回移 [OpenWrt #28067](https://github.com/openwrt/openwrt/pull/28067)，将 W1700K 内存声明从 8 GiB 修正为 2 GiB，保留 Linux 可用内存范围 |
| Chainloader | [U-Boot `999`](../default/999-w1700k-recovery.patch) | 改编自 Stepan Mazurov 的 [w1700k-boot `0002`](https://github.com/smazurov/w1700k-boot/blob/069ef6f9fa07cb0b5dfffc5ee2f7a9eac80fccda/patches/0002-uboot-airoha-align-the-Gemtek-W1700K-chainloader-wit.patch)：按键启动救援系统，不自动修复或写入 UBI；TFTP 安装菜单默认请求 `initramfs-installer.itb` |
| 原生升级 | `006` | W1700K 与同平台机型共用 `fit_check_image`；本项目 |
| 原生升级 | `007` | 限时重试移除 W1700K FIT 块设备，等待异步释放；本项目 |
| 原生升级 | `008` | 在 `007` 后应用。W1700K 正式 FIT 升级只使用已挂接的 UBI，不自动格式化；正式升级和救援均在首次删卷失败时停止。仅救援在删卷前核验 FIT 长度、容量和卷清单，按清点结果保留 `provisioning` 或在已核验的末号建卷；本项目 |
| UBI | `941` | 内核导出 `bad_peb_reserve_deficit`。Installer 在重新挂接后、救援在删卷前扣除尚未补足的坏块预留，不重复扣除已有预留；本项目 |

## 无线与信道分析

| 组件 | 补丁 | 用途与来源 |
| --- | --- | --- |
| mt76 | `911` | 刷新发射功率限制；适配 Yanghan Ye 的 OpenW1700k `0011` |
| mt76 | `910` | 未配置打孔时关闭强制打孔，保留非零位图；[mt76 #1229](https://github.com/openwrt/mt76/pull/1229) |
| mt76 | `913`、`914` | 保留原生 TX-free 截断清理，补齐报文长度及分片检查；归还 RRO 丢弃路径的缓冲区；[OpenW1700k 原修复][C] / [后续修正][D]（`913`）、本项目（`914`） |
| cfg80211 | `999` | 与 [SBE1V1K `973`](https://github.com/yahuisme/sbe1v1k-immortalwrt/commit/5f597f8ac70d185e9c7589138ad95d600b1a1ef5) 一致：DFS 信道可用性检查（CAC）默认 10 秒，长于 10 秒的规则值按 10 秒运行。保留更短的值、雷达处理和命中后的禁用计时；10 秒可能低于当地法规要求 |
| 无线功率 | `610` | 保留 US 高频 5 GHz 与 6 GHz 的本地规则；[OpenW1700k][A] |
| 无线功率 | `920`、`921` | 非 MLO AP 按 BSS 设置功率、小数 dBm 向零取整；本项目、[OpenWrt `cf4cc7b`](https://github.com/openwrt/openwrt/commit/cf4cc7b5492a1b4e8b3df9a3377cebfb1e80d1f3) |
| 无线扫描 | wifi-scripts `922` | 按显式射频索引和频段过滤扫描缓存，保留共享接口的所有结果；[OpenWrt #28029](https://github.com/openwrt/openwrt/pull/28029) |
| 无线扫描 | iwinfo `998`、`999` | 按射频扫描，按工作频率查询功率上限，禁用且无工作频率时按所属频段和固定信道查询；参考 [iwinfo #56](https://github.com/openwrt/iwinfo/pull/56) 在单射频 AP 写入扫描结果前过滤其他频段，运行中的 AP 直接扫描，失败时不关闭 AP 或重载 hostapd；基于[原生多射频补丁](https://github.com/openwrt/openwrt/blob/dab12e766366dceb149e70aa1155005b6a571299/package/network/utils/iwinfo/patches/100-multi_radio.patch)及 [OpenW1700k][B] |
| 无线扫描 | rpcd `100` | 为 `iwinfo.scan` 增加可选的 `strict` 参数，区分扫描失败和结果为空，保留默认调用行为；本项目 |
| LuCI | `998` | 单 PHY 多射频的信道分析，忽略已切走标签的延迟激活事件；Gilly1970 |
| LuCI | `999` | 驱动列表缺少已保存的功率时，保留该值，避免保存其他设置时误删；本项目 |

### 无线功率限制

- `920` 要求共享 PHY 上的所有活动射频均为非 MLO AP，不支持按 MLO 链路调节功率。`0 dBm` 是固定值，未设置才用自动功率。
- `610` 是对指定频段的规则调整，不代表当地法规许可或实测输出。

## 平台、网口与温控

| 组件 | 补丁 | 用途与来源 |
| --- | --- | --- |
| Airoha | `002`、`940` | CPUFreq 资源与 PLL 回退，不超频；[OpenW1700k][B] |
| Airoha | `624` | LAN2 接收校准采用逐位搜索，避免除零并限制重试次数；[OpenWrt #27411](https://github.com/openwrt/openwrt/pull/27411) |
| Airoha | `625`–`627` | WAN 和 LAN2 的 USXGMII 带内协商完成后才报告链路就绪；在线变速时重新建立链路并更新速率适配，可能短暂中断 PPPoE；[OpenWrt #27412](https://github.com/openwrt/openwrt/pull/27412/commits/1a5eb431adaa0377e118b8f5a4c56b273094daef) |
| Airoha | `628` | 取消 AN7581 链路建立后的额外 TXPCS 复位，保留初始化复位和信号恢复；[OpenWrt #27413](https://github.com/openwrt/openwrt/pull/27413/commits/44fe0e24210567e3a1fbd22fb593d6f781714614) |
| Airoha | `745`、`746` | E2 PCS 接收校准、PHY 复位顺序；[OpenW1700k][A] / [后续版本][B] |
| Airoha | `925` | 先写命令再通知 NPU；[OpenWrt #26812 首个提交](https://github.com/openwrt/openwrt/pull/26812/commits/49661833555b360e024950cf0a1466f0cd027cd5) |
| Airoha | `926` | 仅确认当前无线 RX 队列的 NPU 中断，保留另一队列的待处理中断；[Linux 7dd7820c60](https://github.com/torvalds/linux/commit/7dd7820c60718d3beebe94dca67a6883cb9d7229) |
| Airoha | `927` | 消费者探测失败或解绑时清理 NPU 和 PPE 设备链接；[Linux f3c90fdda1](https://github.com/torvalds/linux/commit/f3c90fdda1eae4766265e6d86b559c107285cfc6) |
| 风扇 | `003` | 只初始化识别到的 NCT7802，写入失败时尝试恢复自动控制；[OpenWrt #26929](https://github.com/openwrt/openwrt/pull/26929) |
| NPU | `010` | 为 MT7996 的 TX 缓冲区索引预留 56 KiB，避免初始化覆盖 BA 区；[OpenWrt #27405](https://github.com/openwrt/openwrt/pull/27405) |
| 温度监测 | `004` | 停用未接线的 RTD2，避免显示虚假高温，保留自动风扇控制；[OpenWrt #27037](https://github.com/openwrt/openwrt/pull/27037) |
| EIP93 | `005` | 补 CBC 软件包依赖；[OpenWrt #26863](https://github.com/openwrt/openwrt/pull/26863) |

## 系统与软件包

| 组件 | 补丁 | 用途与来源 |
| --- | --- | --- |
| curl | `009` | 仅在启用独立 GnuTLS 变体时引入该变体的固定编译依赖；[上游配方](https://github.com/immortalwrt/packages/blob/1b1c520da8b5249c6c902e42bf6685c21c5e4d55/net/curl/Makefile#L111-L119)，本项目修正 |
| watchdog | `001` | 协商超时后同步喂狗周期；本项目 |
| UCI | `100` | 提交失败时保留原配置，暂存写入失败时返回错误；本项目，基于 [UCI `74f6277`](https://github.com/openwrt/uci/tree/74f6277aabffc943d026f406df57c22595134c42) |
| 防火墙 | [FullCone](../default/firewall4-fullcone.patch) | 适配原生 FullCone；探测失败或区域有地址限制时回退到普通 masquerade |

[应用顺序与输入检查](../default/custom.sh) · [补丁回归测试](tests/README.md) · [变更历史](https://github.com/yahuisme/w1700k-immortalwrt/commits/main/user/w1700k-patches)

[A]: https://github.com/OpenWRT-fanboy/OpenW1700k/commit/bce05fa86b222741d8afcef2e5468a9481679041
[B]: https://github.com/OpenWRT-fanboy/OpenW1700k/commit/972634e64d19cba0095b662a0bfd9561ebef635c
[C]: https://github.com/OpenWRT-fanboy/OpenW1700k/commit/23df1d78c6476d4a301ecd56aab65f4c6be86542
[D]: https://github.com/OpenWRT-fanboy/OpenW1700k/commit/12650fa28dfedccb20d726780c06c8fa45074b18
