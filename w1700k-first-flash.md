# W1700K ImmortalWrt 首次刷机 / 完整重装（含救砖）

**先选一种情况，只做对应的步骤。**

| 你的 W1700K | 怎么刷 | 下载几个文件 |
| --- | --- | --- |
| 首次刷机、旧分区布局或布局不明 | [拆机接 TTL，做第 1～4 步](#1-准备) | 2 个：引导和安装包 |
| 能进后台，兼容 UBI2 2.0 | [网页升级](#升级与迁移) | 1 个：升级包 |
| 系统无法启动，已装 Reset 救援 | [按键救援](#按键救援) | 1 个：升级包 |

**旧版加装 Reset 救援**：需[完整重装一次](#1-准备)，普通升级不会安装救援功能。

## 1. 准备

**首次刷机和完整重装会清除原有系统与配置。先把本机原厂数据和配置备份到电脑。**

- 核对机型 Quantum Fiber / Gemtek W1700K 和[硬件要求](installer/README.md#硬件要求)。NAND 规格不符或不明就停止。
- 准备 Windows 电脑、网线、3.3V USB-TTL。工具：[PuTTY 中文版](https://github.com/larryli/putty) · [Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)。
- [下载固件](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)：选同一次发布的 **`chainload-uboot.itb`（引导）** 和 **`initramfs-installer.itb`（安装包）**。新建 `C:\tftp`，只放这次下载的两个文件。

<details>
<summary>核对完整文件名</summary>

```text
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-chainload-uboot.itb
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb
```

网页升级和按键救援另用 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb`，不要放进 TFTP 目录。

</details>

## 2. 连接与设置

**路由器先断电。必须使用 3.3V TTL，不接 VCC，不用 RS-232。**

网口朝向自己，从左到右：

```text
1    2     3     4     5
TX   GND   VCC   N/A   RX
```

只接这三根线：

```text
W1700K TX  → TTL RX
W1700K GND → TTL GND
W1700K RX  → TTL TX
```

电脑直连**黄色 1G LAN 口**，暂时关掉 Wi-Fi、VPN 和虚拟网卡。

| 设置 | 填写内容 |
| --- | --- |
| 有线网卡 IPv4 | `192.168.1.10`，掩码 `255.255.255.0`，网关和 DNS 留空 |
| Tftpd64 | `Current Directory` 选 `C:\tftp`，`Server interfaces` 选 `192.168.1.10`，允许通过专用网络防火墙 |
| PuTTY | 选串口（Serial），COM 号看设备管理器 → 端口。速度 `115200`，数据位 `8`，停止位 `1`，校验和流控都选 `None`，打开串口 |

## 3. 刷入系统

在原厂 U-Boot 中刷入 Chainloader，再启动 Installer 安装系统。无法进入原厂 U-Boot 时，本教程不适用。

### 写入 Chainloader

**① 传文件**

把本次发布的 Chainloader（`chainload-uboot.itb` 结尾）改名为 `tclinux.bin`。Installer 不改名。

通电，第一次看到 `Hit any key to stop autoboot` 就按 Enter 或空格。

**只在原厂 U-Boot 操作，不能在替换版 U-Boot 中执行。认不准就停止。**

快速逐行输入，不要合并。此时不要执行 `saveenv`，后面保存时可能会一并保存这两个地址。

```text
setenv serverip 192.168.1.10
setenv ipaddr 192.168.1.1
```

立即传输：

```text
tftpboot 0x89000000 tclinux.bin
```

核对请求名 `tclinux.bin` 和加载地址 `0x89000000`。传输字节数须与原文件一致且不超过 `0x100000`（1 MiB）。**任一项不符或下载失败时不要擦写。** [排查 TFTP](#遇到问题)

**② 核对启动命令**

运行 `printenv bootcmd bootcmd_orig`，把输出保存到电脑。

- 已有 `bootcmd_orig` 就保留原值。
- 没有备份且确认 `bootcmd` 是原厂值，才执行 `setenv bootcmd_orig "$bootcmd"`。不确定就停止。

逐行执行，**每步确认成功后再继续；如有报错，停在原厂 U-Boot，不要重启，保留串口日志。**

```text
setenv one flash read 0x600000 0x100000 \$loadaddr
setenv two "; bootm"
setenv bootcmd "$one$two"
printenv bootcmd
```

输出应与下行完全一致，包含 `$loadaddr`。**任何一处不同都不要擦写。**

`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`

**③ 写入引导，全程不要断电**

核对一致后擦除：

```text
flash erase 0x600000 0x100000
```

擦除成功后写入：

```text
flash write 0x600000 0x100000 0x89000000
```

写入成功后才保存：

```text
saveenv
```

`saveenv` 成功后，移除 `C:\tftp` 里的 `tclinux.bin`，保留 Installer，保持 Tftpd64 运行。

**重启后只有约 3 秒，准备选 `Boot installer via TFTP.`**

```text
reset
```

### 启动 Installer

立即用方向键选中 **`Boot installer via TFTP.`**，按 Enter。核对 Tftpd64 请求的文件名与本次 Installer 一致。

<details>
<summary>错过菜单或请求名不对？</summary>

- 错过菜单：重启进入 Chainloader 菜单即可，无需重刷。
- 默认请求 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb`。若请求旧名称，复制本次 Installer，改成请求名后重选菜单。不要使用之前下载的文件。

</details>

```text
Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)
```

**确认安装会清空整个 UBI 分区，包括配置和 `provisioning` 卷。**

确认加载的是本次下载的 Installer，输入 `yes` 并按 Enter 开始安装；输入 `no` 取消。**安装期间不要断电。**

```text
[installer] Install complete. Rebooting...
```

看到这行，等自动重启。**不用再刷升级包。** 若只进入命令行、报错或未自动重启，保留串口日志，不要盲目重刷。

## 4. 登录后台

1. 保持连接黄色 1G LAN 口，电脑恢复**自动获取 IP 和 DNS**。
2. 打开 `192.168.8.1`，用户名 `root`，初始密码：留空。
3. 设置管理员密码，再配置上网和 Wi-Fi。**刷机到此结束。**

## 按键救援

仅限已装 Reset 引导（Chainloader）和网页救援系统（Recovery）的 UBI2 2.0 设备。普通升级不会更新它们。进入救援页面不会自动刷机。

1. [下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)，文件名以 `squashfs-sysupgrade.itb` 结尾。
2. 救援系统免密。**拔掉其他网线**，电脑直连黄色 1G LAN 口，自动获取 IP 和 DNS。
3. **先通电 → 红灯亮起按住 Reset → 变蓝松手。** 不要按住 Reset 通电，也不要在正常系统中长按。错过红灯就重新上电。
4. 蓝灯慢闪后打开 `http://192.168.1.1`，用 `root` 登录，确认主机名是 `w1700k-rescue`。
5. 在 **系统 → 备份与更新** 上传升级包。**不保留配置，不支持强刷。** 校验通过才确认，期间不要断电。重启后改用 `192.168.8.1` [登录后台](#4-登录后台)。

进不去或校验失败，接 TTL 看日志。[完整重装](#1-准备)会清空整个 UBI，包括 `provisioning` 卷。

## 升级与迁移

仅限修正版 Chainloader、设备标识 `gemtek,w1700k-ubi` 且 UBI2 兼容版本为 2.0 的设备。旧布局或布局不明，请[完整重装](#1-准备)。

1. 备份配置，[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)，只选 `squashfs-sysupgrade.itb` 结尾的文件。
2. 在 **系统 → 备份与更新** 上传，建议取消「保留配置」。从 OpenWrt 迁移时不保留配置，也不要整包恢复旧配置。
3. 校验通过再确认，等自动重启，期间不要断电。**校验失败时不要强制刷写。**

可选：SSH 执行 `sysupgrade -T -n <镜像路径>`，仅校验，不刷写。

## 遇到问题

<details>
<summary>串口无输出</summary>

检查 COM 号、`115200` 和流控 `None`，确认 TX/RX 交叉连接、GND 接好。

</details>

<details>
<summary>TFTP 失败或一直显示 T T T</summary>

**TFTP 失败**：检查电脑 IP、Tftpd64 网卡、目录、文件名和防火墙。若错过原厂传输窗口，且尚未擦写，断电重启，再次中断原厂启动，重设两个临时 IP，立即执行 `tftpboot` 命令。

</details>

<details>
<summary>后台打不开</summary>

1. 确认已经重启，电脑已恢复自动获取地址。没拿到地址就重插网线。
2. 用 `ipconfig` 查看有线网卡通过 DHCP 获得的 IPv4 默认网关，试着打开该地址。
3. 仍不通就看 TTL 串口启动日志。进入正式系统后可用 `ip -4 addr show br-lan` 查地址。不要直接重刷。

</details>

原厂数据损坏时，只能用本机的原厂备份恢复。

[返回项目首页](README.md) · [OpenWrt 设备资料](https://openwrt.org/toh/gemtek/mxf-w1700k)
