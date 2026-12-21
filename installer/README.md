# W1700K ImmortalWrt UBI2 Installer

已安装修正版 Chainloader、设备标识为 `gemtek,w1700k-ubi` 且 UBI2 兼容版本为 2.0：升级 ImmortalWrt 或从 OpenWrt 迁移请走 [升级与迁移](../w1700k-first-flash.md#升级与迁移)，无需完整重装。

首次安装、UBI2 布局旧／不明或需要重建 UBI 时，请接 TTL，按[首次刷机和重装](../w1700k-first-flash.md)操作。完整重装会清除原有系统与配置。

本目录维护 W1700K UBI2 安装脚本，运行 overlay 与正式固件分离。安装逻辑源自 Kenneth Kasilag / hurrian 的 W1700K UBI Installer，按 [GPL-3.0](LICENSE) 保留；本项目维护分区预检、原厂数据校验、写入回读与失败停止机制。

## 硬件要求

仅支持擦除块为 128 KiB、页大小为 2 KiB 的 NAND。规格不符或不明时，不要写入 Chainloader；Installer 的预检在此之后才运行。

- **只有原厂串口**：先看本机上电日志。若未明确列出擦除块和页大小，须根据本机 NAND 的完整芯片型号核对厂商规格书。仅凭总容量或其他机器的日志不能判断。
- **能登录本机 Linux**：确认要刷写的 NAND 对应哪个 MTD 设备或分区，从 `/proc/mtd` 查对应的 `mtdX` 编号，再只读查看 [`/sys/class/mtd/mtdX/erasesize` 和 `/sys/class/mtd/mtdX/writesize`](https://github.com/torvalds/linux/blob/v6.18/Documentation/ABI/testing/sysfs-class-mtd)。本项目预检要求两项分别为 `131072` 和 `2048`（字节）。不要照搬其他设备的编号；无法确认对应 NAND 或读不到这两个值时，仍按规格不明处理。

## 镜像与安装

先构建并封存完整 sysupgrade 与 Chainloader，再复用同次源码、工具链和包，通过原生打包流程生成精简 Recovery 与 Installer。临时环境沿用本仓硬件兼容修复，保留驱动、有线网络、SSH、UBI 与刷写工具，不包含 Aurora、项目应用和日常设置。仅 Recovery 加入原生 LuCI、Bootstrap 和简体中文。

此步骤位于构建末尾：结束时恢复正式配置、配方、overlay 与输出，随后只收集和发布封存产物，不复用临时 package/rootfs 状态继续构建正式固件。

Installer 经串口确认后重建 UBI2，按实际镜像大小创建 `recovery` 卷，写入救援镜像和同次构建的完整系统。普通升级不更新 Chainloader 和 Recovery。

[按键救援](../w1700k-first-flash.md#按键救援)参考 [smazurov/w1700k-boot](https://github.com/smazurov/w1700k-boot/tree/069ef6f9fa07cb0b5dfffc5ee2f7a9eac80fccda)。Chainloader 只读访问 UBI，保留串口菜单手动 TFTP。Recovery 从内存运行，只配置黄色千兆 LAN 口，沿用原生 FIT 升级流程；找不到已挂接的 UBI 时停止，不自动格式化。

原厂 U-Boot 启动默认配置为 `conf-uboot` 的 Chainloader；Chainloader 明确选择 Linux FIT 的 `config-1`。正式 sysupgrade 的文件系统必须放在 FIT 外部数据区，起始位置和长度均按 4 KiB 对齐；外层 Installer 只使用内置 initramfs，不接受单独的 ramdisk。

Installer 在提示确认前加载并检查原生升级助手，不调用擦写操作。Installer 只接受完整的 `yes` 确认行；UBI 回读用 BusyBox `cmp -n` 比较实际写入长度，不创建内存中的回读副本，也不比较卷的填充字节。

完整重装时，即使根目录在内存里，内核也可能已通过 `fit0` 打开旧系统的 UBI 卷。确认安装且原厂数据校验通过后，若检测到 `fit0`，Installer 会核对内存根、挂载状态和底层设备，再用 `fitblk` 释放映射并等待内核清理。释放失败、超时或 `ubidetach` 失败都会在格式化前停止，不强制卸载或自动重试。没有旧 FIT 的首次安装无需此步骤。

`installer.json` 记录本次内嵌镜像与 Installer 的大小和 SHA-256，随构建记录保存，不作为 Release 附件。它在 Installer 镜像写完后才提交；如果中断只留下镜像，没有该记录，可重试组装。下载区仅发布三个 ITB。

## 隔离测试

在仓库根目录使用系统 Python；需要 root、BusyBox、python3-libfdt、python3-yaml、device-tree-compiler、u-boot-tools：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/installer -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_installer_*.py' -v
```

`TMPDIR` 必须指向可写的私有临时目录。运行测试使用 chroot 内的普通文件模拟设备，擦写、重启、同步和等待均被拦截，不访问主机设备。这些结果不代表真实 NAND 刷写或硬件启动验收。
