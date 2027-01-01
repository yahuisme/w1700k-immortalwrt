# W1700K UBI2 安装与救援
简体中文 | [English](README.en.md)

已安装修正版 Chainloader、设备标识为 `gemtek,w1700k-ubi` 且 UBI2 兼容版本为 2.0 时，可直接[升级或从 OpenWrt 迁移](../w1700k-first-flash.md#升级与迁移)，无需完整重装。

首次安装、UBI2 布局旧／不明或需要重建 UBI 时，请接 TTL，按[首次刷机和重装](../w1700k-first-flash.md)操作。完整重装会清除原有系统与配置。

## 硬件要求

仅支持擦除块为 128 KiB、页大小为 2 KiB 的 NAND。**规格不符或不明时，不要写入 Chainloader。** Installer 的硬件预检在写入引导之后才运行。

- **只有原厂串口**：查看本机上电日志。若未列出两项参数，根据本机 NAND 的完整芯片型号核对厂商规格书。不能只看总容量或参考其他机器的日志。
- **能登录本机 Linux**：先从 `/proc/mtd` 确认目标 NAND 对应的 `mtdX`，再读取下表中的 [sysfs 属性](https://github.com/torvalds/linux/blob/v6.18/Documentation/ABI/testing/sysfs-class-mtd)。不要照搬其他设备的编号。

| 参数 | 本机路径（`X` 为实际编号） | 要求值（字节） |
| --- | --- | --- |
| 擦除块 | `/sys/class/mtd/mtdX/erasesize` | `131072` |
| 页大小 | `/sys/class/mtd/mtdX/writesize` | `2048` |

无法确认目标 NAND，或任一参数无法核实时，按规格不明处理。

## 镜像与安装

| 组件 | 作用和限制 |
| --- | --- |
| Chainloader | 由原厂 U-Boot 启动。只读访问 UBI，支持按 Reset 启动救援系统，也可从串口菜单通过 TFTP 加载 Installer。 |
| Installer | 经串口确认并校验原厂数据后重建 UBI2，按实际镜像大小创建 `recovery` 卷，写入救援镜像和同次构建的完整系统。 |
| Recovery | 从内存运行，只配置黄色千兆 LAN 口。使用原生 FIT 升级流程，无法确定 FIT 长度时不删卷；未找到已挂接的 UBI 时停止，不自动格式化。 |

[按键救援](../w1700k-first-flash.md#按键救援)参考 [smazurov/w1700k-boot](https://github.com/smazurov/w1700k-boot/tree/069ef6f9fa07cb0b5dfffc5ee2f7a9eac80fccda)。普通升级不会更新 Chainloader 或 Recovery。

### 写入保护

- **普通升级**：运行本版正式系统时，W1700K 的 FIT 升级只使用已挂接的 UBI。无法确认目标时不自动挂接或格式化；任一删卷失败后不再删卷、建卷或写卷。此前已完成的删除不会回滚。
- **确认前**：Installer 检查原生升级工具，并从 `mtd2` 的 3512 个物理块中扣除已知坏块和至少 4 个 UBI 内部用块，估算容量上界。不要求旧 UBI 可用。只有收到完整的 `yes` 确认行才继续。
- **格式化前**：校验原厂数据后，若旧卷仍由 `fit0` 占用，先核对内存根、挂载状态和底层设备，再用 `fitblk` 释放映射。释放失败、等待超时或 `ubidetach` 失败时停止，不强制卸载或自动重试。
- **重新挂接后、首次建卷前**：确认 `ubi0` 对应 `mtd2`，无旧卷且至少有 6 个卷位。以实际空闲块数减去坏块预留缺口，再核对同一预算：两个环境卷和 `factory` 各 1 个逻辑擦除块（LEB），Recovery 与完整 FIT 分别按 126976 字节向上取整，`rootfs_data` 至少 17 LEB。信息无效或容量不足即停止。**此时已格式化，不能恢复旧数据。**
- **写入后**：用 BusyBox `cmp -n` 按写入长度回读比对，忽略卷尾填充，不在内存中复制整个卷。

### 构建与产物

[构建脚本](../scripts/build_installer.py) · [内嵌镜像校验](../scripts/installer_payload.py)

1. 先封存正式升级包和 Chainloader，再复用同次源码、工具链和软件包构建 Recovery 与 Installer。
2. 脚本恢复正式配置、配方、overlay 和输出。任一项恢复失败，脚本都会停止。不要用临时软件包或根文件系统继续编译正式固件。
3. 恢复成功后，脚本先将 Installer 放入输出目录，再写入 `installer.json`，记录 Installer 及内嵌镜像的大小和 SHA-256。缺少这份记录时，组装未完成。

组装期间按 `Ctrl+C` 或收到 `SIGTERM` 时，脚本会等当前 `make` 退出再恢复。若构建源码根目录下的 `.installer-*` 仍含 `formal-*` 备份，脚本会报告路径并拒绝重试。先确认构建进程已停止，保留备份并核对正式文件，不要直接删除备份重跑。

发布页只提供三个 ITB 文件。

<details>
<summary>临时镜像与 FIT 格式</summary>

Installer 和 Recovery 仅支持有线网络，不含 Wi-Fi 驱动和无线固件。两者保留硬件修复、有线驱动、SSH、UBI 和刷写工具，不含 Aurora、日常应用或默认设置。正式系统的 Wi-Fi 功能不变。仅 Recovery 包含 LuCI、Bootstrap 主题和简体中文。

Chainloader 默认使用 `conf-uboot`，启动 Linux 时选择 `config-1`。正式升级包的文件系统位于 FIT 外部数据区，起始位置和长度均按 4 KiB 对齐。Installer 只用内置 initramfs，不接受独立 ramdisk。

</details>

安装逻辑源自 Kenneth Kasilag / hurrian 的 W1700K UBI Installer，按 [GPL-3.0](LICENSE) 保留。本项目维护分区预检、原厂数据校验、写入回读和失败处理。

## 隔离测试

先将 `TMPDIR` 指向可写的私有临时目录。在仓库根目录使用系统 Python，需要 root、BusyBox、python3-libfdt、python3-yaml、device-tree-compiler、u-boot-tools：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/installer -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_installer_*.py' -v
```

运行测试使用 chroot 内的普通文件模拟设备，擦写、重启、同步和等待均被拦截，不访问主机设备。这些结果不代表真实 NAND 刷写或硬件启动验收。
