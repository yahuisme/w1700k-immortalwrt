# W1700K ImmortalWrt 首次刷机和重装

> [!TIP]
> **首次拆机接 TTL，后续升级和按键救援无需再次拆机。**
>
> 本项目的 U-Boot 引导（Chainloader）支持按 Reset 启动网页救援系统。按本教程装好两者后，平时在后台升级；即使系统无法启动，只要引导和救援系统正常，也能用网线连接电脑，在浏览器里重刷系统。

## 先选刷机方式

| 当前情况 | 操作 | 下载 |
| --- | --- | --- |
| 首次刷机、旧分区布局或布局不明、加装 Reset 救援 | [拆机接 TTL，按第 1～4 步安装](#1-准备) | 引导和安装包 |
| 已安装修正版引导，兼容 UBI2 2.0，能进后台 | [网页升级或迁移](#升级与迁移) | 升级包 |
| 系统无法启动，已装 Reset 救援 | [按键救援，网页重刷](#按键救援) | 升级包 |

网页重刷只更新系统。要重建整个 UBI 分区，仍需接 TTL，按第 1～4 步完整重装。

## 1. 准备

> [!WARNING]
> **首次刷机和完整重装会清除原有系统与配置，包括 `provisioning` 卷。**
> 先确认机型为 Quantum Fiber / Gemtek W1700K，并核对[硬件要求](installer/README.md#硬件要求)。NAND 规格不符或不明时，不要写入 Chainloader。

准备 Windows 电脑、网线、3.3V USB-TTL 转接器，下载 [PuTTY 中文版](https://github.com/larryli/putty) 和 [Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)。

改网卡设置前，先在电脑上保存本页，方便离线复制命令。

### 下载引导和安装包

从[固件发布页](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)下载**同一次发布**的两个文件。新建 `C:\tftp`，只放这两个文件，按下表改名：

| 文件 | 下载时认准结尾 | 重命名为 |
| --- | --- | --- |
| 引导 | `…-chainload-uboot.itb` | `chainload-uboot.itb` |
| 安装包（含系统和救援） | `…-initramfs-installer.itb` | `initramfs-installer.itb` |

Windows 请先显示文件扩展名，避免改成 `.itb.itb`。

<details>
<summary>核对完整文件名</summary>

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

**逐条执行，不要整段粘贴。** 每次只复制一条，不带换行。回显无误再按回车，命令成功且提示符重新出现后再输下一条。

**① 下载引导**

原厂 TFTP 启动窗口很短。备好下面三条命令，只复制第一条，再通电。看到 `Hit any key to stop autoboot` 按回车，确认进入原厂 U-Boot（通常显示 `ECNT>`）后立即逐条输入：

```text
setenv serverip 192.168.1.10
```

```text
setenv ipaddr 192.168.1.1
```

```text
tftpboot 0x89000000 chainload-uboot.itb
```

- Tftpd64 请求名：`chainload-uboot.itb`；串口加载地址：`0x89000000`。
- `Bytes transferred` 字节数须与本地文件一致，且不超过 `0x100000`（1 MiB）。

**丢字、核对不符或下载失败时不要擦写。** 一直显示 `T T T`？[查看超时排查方法](#遇到问题)。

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

必须显示 **`Total of 1048576 byte(s) were the same`** 才能保存。否则不要保存、不要重启。

```text
saveenv
```

确认保存成功后才重启：

```text
reset
```

### 启动 Installer

重启后**不要中断原厂倒计时**。Chainloader 菜单出现后约 3 秒内，用方向键选 `Boot installer via TFTP.` 并按回车。

> [!WARNING]
> 安装会清空整个 UBI，包括现有系统、配置和 `provisioning` 卷。安装期间不要断电。

看到 `Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)` 时：

1. 在 Tftpd64 核对请求文件名 `initramfs-installer.itb` 和传输字节数。不符或传输失败，不要确认安装。
2. 确认与本地安装包一致后，在串口输入 `yes` 并按 Enter。输入 `no` 取消。

显示 `[installer] Install complete. Rebooting...` 后等待自动重启，无需再刷升级包。报错或未重启时保持通电，保留串口日志，不要重刷。

## 4. 登录后台

1. 保持连接黄色 1G LAN 口，网卡从手动 `192.168.1.10` 改回**自动获取 IP 和 DNS**。
2. 打开 `192.168.8.1`，用户名 `root`，初始密码：留空。
3. 立即设置管理员密码，再配置上网和 Wi-Fi。

---

## 按键救援

仅限已安装 Reset 引导和网页救援系统的 UBI2 2.0 设备。按键救援通过网线和浏览器操作，无需拆机、TTL 或 Tftpd64。普通升级不会更新引导和救援系统。

[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)（文件名以 `squashfs-sysupgrade.itb` 结尾）。救援系统免密，**拔掉其他网线**，电脑直连黄色 1G LAN 口，自动获取 IP 和 DNS。

| 指示灯 | 操作 |
| --- | --- |
| 通电前 | 松开 Reset，给路由器通电 |
| 第一次亮红灯（3 秒窗口） | 按住 Reset，红灯转蓝时松开 |
| 蓝灯慢闪 | 打开 `http://192.168.1.1`，用 `root` 登录 |

不要按住 Reset 通电，也不要在正常系统中长按。错过第一次红灯，松开 Reset，重新上电再试。

1. 确认主机名为 `w1700k-rescue`，在 **系统 → 备份与更新** 上传升级包。
2. **不保留配置，不支持强刷。** 校验通过再确认，期间不要断电。
3. 重启后到 `192.168.8.1` [登录后台](#4-登录后台)。

进不去或校验失败，接 TTL 看日志。[完整重装](#1-准备)会清空整个 UBI，包括 `provisioning` 卷。

## 升级与迁移

仅适用于已安装修正版 Chainloader、设备标识为 `gemtek,w1700k-ubi` 且 UBI2 兼容版本为 2.0 的设备。旧布局或布局不明，请[完整重装](#1-准备)。

1. 备份配置，[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)（文件名以 `squashfs-sysupgrade.itb` 结尾）。
2. 在 **系统 → 备份与更新** 上传，建议取消「保留配置」。从 OpenWrt 迁移时不保留配置，也不要整包恢复旧配置。
3. **校验失败时不要强制刷写。** 通过后确认，等待自动重启，期间不要断电。

可选：SSH 执行 `sysupgrade -T -n <镜像路径>`，仅校验，不刷写。

## 遇到问题

<details open>
<summary>下载引导时，为什么串口一直显示 T T T？</summary>

`T T T` 表示 TFTP 超时，原厂 U-Boot 正在重试。它能正常发起传输的时间很短，进入 `ECNT>` 后操作太慢就可能错过窗口。网络或文件设置不对也会超时。**不要继续擦写。**

先看 Tftpd64 日志：

- **没有请求**：确认电脑直连黄色 1G LAN 口，有线网卡和 Tftpd64 都选用 `192.168.1.10`，防火墙允许 Tftpd64 通信。
- **有请求但找不到文件**：核对 `C:\tftp` 下的文件名与请求的 `chainload-uboot.itb` 完全一致，注意隐藏的双扩展名 `.itb.itb`。
- **出现过 `#` 后卡住**：`#` 只表示传输进度。只有 `Bytes transferred` 与本地文件字节数一致，才算下载完成。

确认本次**尚未擦写且未执行 `saveenv`**，才可重新上电。提前备好[下载引导的三条命令](#写入-chainloader)，中断原厂启动后立即逐条执行：重新设置两个临时 IP，再运行 `tftpboot`。不要整段粘贴。

已经开始擦写、执行过 `saveenv` 或不确定进度时，保持通电，保留串口日志，不要按上面的方法重试。

</details>

<details>
<summary>串口没有输出、显示乱码，或能看不能输入</summary>

先核对 [PuTTY 设置](#putty)：COM 号、`115200`、8N1、流控 `None`。仅在首次接线、尚未开始刷写时，才可断电核对[接线](#接线)，确认使用 3.3V TTL、GND 共地、不接 VCC。没有输出先查路由器 TX → TTL RX；不能输入先查路由器 RX → TTL TX。

</details>

<details>
<summary>命令变成 tftpboot89000000 或 tftpbootx89000000</summary>

串口漏了空格或 `0x`，下载没有开始。回显不完整时不要按回车。若已报错并回到 `ECNT>`，且本次开机已设好两个 IP，只重输 `tftpboot 0x89000000 chainload-uboot.itb`。不要带换行，核对空格、地址和文件名后再按回车。

</details>

<details>
<summary>错过 Chainloader 菜单，或找不到安装包</summary>

- **错过菜单**：若引导已写入、比对和保存均成功，且尚未开始安装，正常重启即可。不要中断原厂倒计时，等 Chainloader 菜单出现再选 `Boot installer via TFTP.`，无需重刷引导。
- **找不到文件**：查看 Tftpd64 日志中的完整请求名。仅当旧版引导请求的名称与同次发布的 Installer 原名完全一致时，才把电脑上的 `initramfs-installer.itb` 改回原名，再选安装项。核对文件名和传输字节数后再确认，不要混用旧包。

</details>

<details>
<summary>输入 yes 后，ubidetach 提示 Resource busy</summary>

`prepare UBI` 阶段出现此错误，表示 UBI 设备仍被占用，无法分离。保持通电，保留完整串口日志和安装包版本。不要手动格式化、重复确认或重刷引导。

</details>

<details>
<summary>按 Reset 没进救援网页，还是启动了正常系统</summary>

先确认已安装本项目的 Reset 引导和网页救援系统。只刷升级包不会补装这两项。

按[指示灯时序](#按键救援)再试：通电时先松开 Reset，第一次亮红灯时按住，转蓝再松开。蓝灯慢闪后访问 `http://192.168.1.1`。若仍进不去，接 TTL 查看启动日志。

</details>

<details>
<summary>安装后打不开 192.168.8.1</summary>

1. 等设备自动重启，电脑直连黄色 1G LAN 口，把刷机用的固定 IP 改回自动获取 IP 和 DNS。
2. 在 Windows 运行 `ipconfig`，查看有线网卡通过 DHCP 获得的 IPv4 默认网关，尝试访问该地址。没拿到地址就重插网线。
3. 仍不通时查看 TTL 串口启动日志，确认已进入正式系统。在正式系统中可用 `ip -4 addr show br-lan` 查看实际地址。不要仅因网页打不开就重刷。

</details>

<details>
<summary>提示原厂数据损坏</summary>

停止写入，保留串口日志。只能使用本机的原厂备份恢复，不要使用其他设备的备份。

</details>

[返回项目首页](README.md) · [OpenWrt 设备资料](https://openwrt.org/toh/gemtek/mxf-w1700k)
