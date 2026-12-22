# W1700K ImmortalWrt 首次刷机和重装

> [!TIP]
> **首次拆机接 TTL，后续升级和按键救援无需再次拆机。**
> 按键救援需先安装支持 Reset 的引导和网页救援系统。

## 先选刷机方式

| 当前情况 | 操作 | 下载 |
| --- | --- | --- |
| 首次刷机、旧分区布局或布局不明、加装 Reset 救援 | [接 TTL 安装（第 1～4 步）](#1-准备) | 引导和安装包 |
| 能进后台，已装修正版引导且兼容 UBI2 2.0 | [升级与迁移](#升级与迁移) | 升级包 |
| 系统无法启动，已装 Reset 救援 | [按键救援](#按键救援) | 升级包 |

按键救援只重刷系统。重建整个 UBI 分区，仍需接 TTL 完整重装。

## 1. 准备

> [!WARNING]
> **首次刷机和完整重装会清除原有系统与配置，包括 `provisioning` 卷。**
> 先确认机型为 Quantum Fiber / Gemtek W1700K，并核对[硬件要求](installer/README.md#硬件要求)。NAND 规格不符或不明时，不要写入 Chainloader。
> 如有本机原厂分区或校准数据备份，请妥善保存。其他设备的备份不能替代本机数据。

- 硬件：Windows 电脑、网线、3.3V USB-TTL 转接器。
- 工具：[PuTTY 中文版](https://github.com/larryli/putty)（串口）和 [Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)（传文件）。

修改网卡前保存本页，方便离线复制命令。

### 下载引导和安装包

1. 从[固件发布页](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)下载**同一次发布**的引导和安装包。
2. 在 Windows 中显示文件扩展名，避免改成 `.itb.itb`。
3. 新建 `C:\tftp`，只放这两个文件，按下表改名：

| 文件 | 下载时认准结尾 | 重命名为 |
| --- | --- | --- |
| 引导 | `…-chainload-uboot.itb` | `chainload-uboot.itb` |
| 安装包（含系统和救援） | `…-initramfs-installer.itb` | `initramfs-installer.itb` |

4. **断网前核对两个文件的 SHA-256。** 任一摘要不符或无法核对，先不要刷写。

<details>
<summary>在 Windows 上核对 SHA-256 和完整文件名</summary>

在电脑的 PowerShell 中执行（不要粘贴到串口）：

```powershell
Get-FileHash -Algorithm SHA256 C:\tftp\*.itb | Format-List Path, Hash
```

按文件名将两条 `Hash` 分别与同次发布页 **Assets** 中对应原文件的 `sha256:` 后 64 位逐一比对，大小写不限。改名不影响摘要，传输字节数相同也不能代替此检查。

原文件名：

```text
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-chainload-uboot.itb
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb
```

网页升级和按键救援用 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb`。

</details>

## 2. 连接与设置

### 接线

**路由器先断电。必须使用 3.3V TTL，不接 VCC，不用 RS-232。**

网口朝向自己，排针从左到右：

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

电脑直连路由器的**黄色 1G LAN 口**，暂不通电。

### 电脑有线网卡

暂时关闭 Wi-Fi、VPN 和虚拟网卡，手动设置有线网卡的 IPv4：

```text
IP 地址：  192.168.1.10
子网掩码： 255.255.255.0
默认网关： 留空
DNS：      留空
```

### Tftpd64

- `Current Directory`：`C:\tftp`
- `Server interfaces`：`192.168.1.10`
- 防火墙弹窗：允许 Tftpd64 通过专用网络。

### PuTTY

在「设备管理器 → 端口」查看 USB-TTL 的 COM 号。

```text
连接类型：串口（Serial）
串口：    实际 COM 号，例如 COM3
速度：    115200
数据位：  8
停止位：  1
校验：    无（None）
流控：    无（None）
```

点击「打开」，保持 PuTTY 和 Tftpd64 运行。

## 3. 刷入系统

在原厂 U-Boot 中刷入 Chainloader，再启动 Installer 安装系统和网页救援环境。请保持 TTL 连接，直到安装完成并自动重启。

### 写入 Chainloader

> [!WARNING]
> 无法进入原厂 U-Boot 时，本教程不适用。以下命令不能在替换版 U-Boot 中执行。已进入 Chainloader 菜单或无法确认环境时，立即停止。

**逐条执行，不要整段粘贴。** 复制时不带换行，核对回显后按回车。命令成功、提示符返回后再输下一条。

**① 下载引导**

原厂 TFTP 下载窗口很短，先备好下面三条命令。

1. 复制第一条，再给路由器通电。
2. 看到 `Hit any key to stop autoboot` 时按回车。
3. 确认进入原厂 U-Boot（通常为 `ECNT>`），立即逐条输入：

```text
setenv serverip 192.168.1.10
```

```text
setenv ipaddr 192.168.1.1
```

```text
tftpboot 0x89000000 chainload-uboot.itb
```

下载完成后核对三项：

- Tftpd64 请求名：`chainload-uboot.itb`
- 串口加载地址：`0x89000000`
- `Bytes transferred`：与本地引导文件的字节数一致，且不超过 `0x100000`（1 MiB）

**丢字、核对不符或下载失败时不要擦写。** [一直显示 T T T？查看超时处理](#遇到问题)

**② 设置启动命令**（保留反斜杠和英文双引号）

```text
setenv one flash read 0x600000 0x100000 \$loadaddr
```

```text
setenv two "; bootm"
```

```text
setenv bootcmd "$one$two"
```

```text
printenv bootcmd
```

核对输出，`$loadaddr` 须原样显示：

`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`

擦写前检查 `cmp.b` 是否可用：

```text
cmp.b 0x89000000 0x89000000 1
```

应显示 `Total of 1 byte(s) were the same`。**以上任一项不符，不要擦写。**

**③ 写入并读回核对**

确认 Tftpd64 仍在运行，目录中有 `initramfs-installer.itb`。

> [!WARNING]
> 核对地址和长度后再回车。擦写期间不要断电。报错、丢字或结果不明时，停止操作并保留串口日志，不要重启或重试。

依次擦除、写入、读回、比对，每条成功后再继续：

```text
flash erase 0x600000 0x100000
```

```text
flash write 0x600000 0x100000 0x89000000
```

```text
flash read 0x600000 0x100000 0x81800000
```

```text
cmp.b 0x89000000 0x81800000 0x100000
```

必须显示 **`Total of 1048576 byte(s) were the same`**。否则不要保存、不要重启。

**④ 比对一致后保存并重启**

```text
saveenv
```

确认保存成功后才重启：

```text
reset
```

### 启动 Installer

1. 重启后，**不要中断原厂倒计时**。
2. 出现 Chainloader 菜单后，在约 3 秒内用方向键选 `Boot installer via TFTP.`，按回车。

> [!WARNING]
> 安装会清空整个 UBI，包括现有系统、配置和 `provisioning` 卷。安装期间不要断电。

看到 `Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)` 时，先核对两项：

- Tftpd64 请求名为 `initramfs-installer.itb`。
- 传输字节数与本地安装包一致。

**传输失败或核对不符，不要确认安装。** 输入 `no` 取消。

确认无误且同意清空 UBI，才在串口输入 `yes` 并按 Enter。

看到 `[installer] Install complete. Rebooting...` 后，关闭 Tftpd64，等待自动重启，无需再刷升级包。

报错或未重启：保持通电，保留串口日志，不要重复确认、格式化或重刷。

## 4. 登录后台

1. 保持电脑直连黄色 1G LAN 口，网卡改回**自动获取 IP 和 DNS**。
2. 打开 `192.168.8.1`，用户名 `root`，初始密码：留空。
3. 立即设置管理员密码并修改 Wi-Fi 密码，再配置上网。

---

## 按键救援

仅限已装 Reset 引导和网页救援系统的 UBI2 2.0 设备。普通升级不会更新这两项。

[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)（文件名以 `squashfs-sysupgrade.itb` 结尾）。

断网前核对升级包的 SHA-256，与发布页对应文件的摘要不符或无法核对时不要刷写。

救援系统免密。**拔掉其他网线**，电脑直连黄色 1G LAN 口，自动获取 IP 和 DNS。

| 指示灯 | 操作 |
| --- | --- |
| 通电前 | 松开 Reset，给路由器通电 |
| 第一次亮红灯（3 秒窗口） | 按住 Reset，红灯转蓝时松开 |
| 蓝灯慢闪 | 打开 `http://192.168.1.1`，用 `root` 登录 |

不要按住 Reset 通电，也不要在正常系统中长按。错过红灯就松开 Reset，重新上电。

1. 确认主机名为 `w1700k-rescue`，在 **系统 → 备份与更新** 上传升级包。
2. **不保留配置，不支持强刷。** 校验通过再确认，期间不要断电。
3. 重启后到 `192.168.8.1` [登录后台](#4-登录后台)。

无法进入救援或校验失败，接 TTL 查日志。[完整重装](#1-准备)会清空 UBI，包括 `provisioning` 卷。

## 升级与迁移

网页升级或从 OpenWrt 迁移前，须同时满足三项：

- 已安装修正版 Chainloader
- 设备标识为 `gemtek,w1700k-ubi`
- UBI2 兼容版本为 2.0

<details>
<summary>如何确认能否直接升级？</summary>

在当前系统的网页终端或 SSH 中执行以下只读命令：

```sh
cat /tmp/sysinfo/board_name
uci -q get 'system.@system[0].compat_version'
```

两行应依次显示 `gemtek,w1700k-ubi` 和 `2.0`。这只能核对当前系统报告的型号和兼容版本，**不能证明已刷入修正版 Chainloader**。请对照当初的刷机记录确认引导版本，普通升级不会更新引导。

</details>

旧布局或布局不明、任一项不符或无法确认时，不要直接升级，请[完整重装](#1-准备)。

1. 备份配置，[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)（文件名以 `squashfs-sysupgrade.itb` 结尾）。
2. 核对升级包的 SHA-256 与发布页对应文件一致后，在 **系统 → 备份与更新** 上传，建议取消「保留配置」。从 OpenWrt 迁移时不保留配置，也不要整包恢复旧配置。
3. **校验失败时不要强制刷写。** 通过后确认，等待自动重启，期间不要断电。

可选：SSH 执行 `sysupgrade -T -n <镜像路径>`，仅校验，不刷写。

## 遇到问题

<details>
<summary>下载引导时一直显示 T T T</summary>

`T T T` 表示 TFTP 超时。原厂 U-Boot 启动下载的时间窗口很短，输入太慢容易错过窗口。**下载未完成，不要擦写。**

- Tftpd64 没有请求：检查黄色 1G LAN 口、[网卡设置](#电脑有线网卡)和 [Tftpd64 设置](#tftpd64)。
- 找不到文件：核对 `C:\tftp\chainload-uboot.itb`，注意双扩展名。
- 出现 `#` 只是进度，`Bytes transferred` 须与本地文件字节数一致。

**能否重新上电？**

- 尚未擦写且未执行 `saveenv`：可重新上电，按[下载引导步骤](#写入-chainloader)中断原厂启动，重新设置两个临时 IP，再执行 `tftpboot`。
- 已擦写、已保存环境或进度不明：**保持通电**，保留串口日志，不要重启。

</details>

<details>
<summary>串口无输出、无法输入或丢字</summary>

- 无输出或无法输入：核对 [PuTTY 设置](#putty)。首次刷写前，断电检查 [TX、RX 和 GND](#接线)。
- 回显 `tftpboot89000000` 或 `tftpbootx89000000`：命令丢字，不要按回车。若已报错返回 `ECNT>` 且本次已设好两个 IP，只重输下载命令，核对空格和 `0x`。

</details>

<details>
<summary>错过 Chainloader 菜单或找不到安装包</summary>

- 引导已写入、比对并保存成功，尚未开始安装：重启后[重新选安装项](#启动-installer)，无需重刷引导。
- 仅当 Tftpd64 请求名与同次发布的 Installer 完整原名一致时，才把电脑上的安装包改回原名。再选安装项，核对文件名和传输字节数后再确认。

</details>

<details>
<summary>安装后打不开 192.168.8.1</summary>

按[登录步骤](#4-登录后台)恢复自动获取 IP 和 DNS。运行 `ipconfig`，访问有线网卡通过 DHCP 获得的 IPv4 默认网关。仍不通就查 TTL 串口启动日志，不要直接重刷。

</details>

<details>
<summary>原厂数据损坏</summary>

停止写入，只能用本机的原厂备份恢复。

</details>

[返回项目首页](README.md) · [OpenWrt 设备资料](https://openwrt.org/toh/gemtek/mxf-w1700k)
