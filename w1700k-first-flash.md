# W1700K ImmortalWrt 首次刷机和重装

简体中文 | [English](w1700k-first-flash.en.md)

适用于 Quantum Fiber / Gemtek W1700K。**首次拆机接 TTL，后续升级和按键救援无需再次拆机。**

<a id="先选刷机方式"></a>

## 选择刷机方式

| 设备状态 | 操作 | 文件名后缀 |
| --- | --- | --- |
| 原厂系统、旧分区布局或布局不明、需加装按键救援 | [首次刷机和重装](#1-准备) | `chainload-uboot.itb` 和 `initramfs-installer.itb` |
| 能登录系统，已安装修正版 Chainloader，布局兼容 UBI2 2.0 | [升级与迁移](#升级与迁移) | `squashfs-sysupgrade.itb` |
| 系统无法启动，已安装支持 Reset 的引导和网页救援系统 | [按键救援](#按键救援) | `squashfs-sysupgrade.itb` |

按键救援只重刷系统。重建整个 UBI 分区，仍需接 TTL 完整重装。

## 1. 准备

> [!WARNING]
> 首次刷机和完整重装会清除原有系统与配置，包括 `provisioning` 卷。请妥善保管本机的原厂分区和校准数据备份，不能用其他设备的备份替代。
>
> 写入前必须核对[硬件要求](installer/README.md#硬件要求)。NAND 规格不符或不明时，不要写入 Chainloader。安装程序在写入引导后才检查硬件。

- 硬件：Windows 电脑、网线、3.3V USB-TTL 转接器及驱动。
- 工具：[PuTTY 中文版](https://github.com/larryli/putty)（串口）、[Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)（传输文件）。

断网前保存本页，便于离线复制命令。

### 下载引导和安装包

从[固件发布页](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)下载**同一次发布**的两个文件。在 Windows 中显示文件扩展名，避免改成 `.itb.itb`。

新建 `C:\tftp`，只放这两个文件，按下表改名：

| 文件 | 发布文件名后缀 | TFTP 文件名 |
| --- | --- | --- |
| 引导（Chainloader） | `…-chainload-uboot.itb` | `chainload-uboot.itb` |
| 安装包（Installer） | `…-initramfs-installer.itb` | `initramfs-installer.itb` |

**断网前核对两个文件的 SHA-256。** 校验值不符或无法核对时，停止操作。

<details>
<summary>在 Windows 上核对 SHA-256 和完整文件名</summary>

在电脑的 PowerShell 中执行，不要粘贴到串口：

```powershell
Get-FileHash -Algorithm SHA256 C:\tftp\*.itb | Format-List Path, Hash
```

按上表对应关系，将两条 `Hash` 与发布页 **Assets** 中原文件的 `sha256:` 后 64 位逐一比对，忽略大小写。改名不影响校验值。

原文件名：

```text
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-chainload-uboot.itb
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb
```

网页升级和按键救援用 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb`。

</details>

## 2. 连接与设置

### 接线

**先给路由器断电。必须使用 3.3V TTL，不接 VCC，不用 5V TTL 或 RS-232。**

将网口朝向自己，排针从左到右排列如下。若无法确认方向，请勿接线。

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

拔掉其他网线。电脑直连路由器的 **黄色 1G LAN 口**，暂不通电。

### 电脑有线网卡

记下原设置，暂时关闭 Wi-Fi、VPN 和虚拟网卡。手动设置有线网卡的 IPv4：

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

在「设备管理器 → 端口」查看 USB-TTL 的 COM 号。在 PuTTY 的「会话」中选择串口、填写 COM 号和速度，再到「连接 → 串口」核对其余参数。

```text
连接类型：串口（Serial）
串口：    实际 COM 号，例如 COM3
速度：    115200
数据位：  8
停止位：  1
校验：    无（None）
流控：    无（None）
```

点「打开」，保持 PuTTY 和 Tftpd64 运行。以下命令在串口中输入，不使用 SSH。

## 3. 刷入系统

在原厂 U-Boot 中刷入 Chainloader，再启动 Installer 安装系统和网页救援环境。请保持 TTL 连接，直到安装完成并自动重启。

### 写入 Chainloader

> [!WARNING]
> 无法进入原厂 U-Boot 时，本教程不适用。以下命令不能在替换版 U-Boot 中执行。已进入 Chainloader 菜单或无法确认环境时，立即停止。

**一次复制一个命令框，不带换行。** 在 PuTTY 中右键粘贴，核对整行回显后按回车。确认成功并返回提示符后再继续。

不要一次粘贴多行，串口可能丢字。分号后的命令在前一条报错时仍可能执行，任一项报错就停止操作。**丢字时不要按回车**，先清空当前行。长命令可展开逐条版，只输入未执行的命令。

#### 下载引导到内存

原厂 TFTP 下载窗口很短。通电前先复制下面第一条长命令（设置两个临时 IP 并下载引导）。若串口曾丢字，先展开逐条版，只复制其中第一条。

1. 给路由器通电，看到 `Hit any key to stop autoboot` 时按回车。
2. 确认进入原厂 U-Boot（通常为 `ECNT>`），立即粘贴，核对后按回车。

```text
setenv serverip 192.168.1.10 ; setenv ipaddr 192.168.1.1 ; tftpboot 0x89000000 chainload-uboot.itb
```

<details>
<summary>逐条版（与上方二选一）</summary>

```text
setenv serverip 192.168.1.10
```

```text
setenv ipaddr 192.168.1.1
```

```text
tftpboot 0x89000000 chainload-uboot.itb
```

</details>

下载完成后核对三项。`#` 只表示传输进度。

- Tftpd64 请求名：`chainload-uboot.itb`
- 串口加载地址：`0x89000000`
- `Bytes transferred`：与本地文件属性中「大小」的字节数一致，且不超过 `0x100000`（1 MiB）

**丢字、核对不符或下载失败时不要擦写。** [一直显示 T T T？查看超时处理](#遇到问题)

#### 设置并核对启动命令

分两次粘贴。保留反斜杠、英文双引号和引号内的 `; bootm`。此时不要保存环境。

```text
setenv one flash read 0x600000 0x100000 \$loadaddr ; setenv two "; bootm"
```

```text
setenv bootcmd "$one$two" ; printenv bootcmd
```

<details>
<summary>逐条版（与上方二选一）</summary>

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

</details>

**所有命令均无报错，且输出与下行完全一致，才继续。** `$loadaddr` 须原样显示：

`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`

以下命令只检查 `cmp.b` 是否可用，不验证引导文件：

```text
cmp.b 0x89000000 0x89000000 1
```

应显示 `Total of 1 byte(s) were the same`。**以上任一项不符，不要擦写。**

#### 写入并回读 Chainloader

擦除前再次确认[本机 NAND 规格](installer/README.md#硬件要求)符合要求，Tftpd64 正在运行且目录中有 `initramfs-installer.itb`。

> [!WARNING]
> 从这里开始逐条执行，核对地址和长度后再回车。擦写期间不要断电。报错、丢字或结果不明时，停止操作并保留串口日志，不要重启或重试。

**① 擦除引导区域**

```text
flash erase 0x600000 0x100000
```

**② 擦除成功后，写入 Chainloader**

```text
flash write 0x600000 0x100000 0x89000000
```

**③ 写入成功后，读回到另一处内存**

```text
flash read 0x600000 0x100000 0x81800000
```

**④ 读回成功后，比对整个 1 MiB 引导区域**

```text
cmp.b 0x89000000 0x81800000 0x100000
```

必须显示 **`Total of 1048576 byte(s) were the same`**。否则不要保存、不要重启。

#### 保存启动设置并重启

```text
saveenv
```

确认保存成功后才重启。**这次不要按键中断原厂启动。**

```text
reset
```

### 启动 Installer

1. **不要中断原厂倒计时**。等 Chainloader 菜单出现。
2. 在约 3 秒的菜单倒计时内，用方向键选择 `Boot installer via TFTP.`，按回车。

> [!WARNING]
> 安装会清空整个 UBI，包括现有系统、配置和 `provisioning` 卷。安装期间不要断电。

串口出现以下提示时，先核对传输结果：

`Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)`

Tftpd64 请求名应为 `initramfs-installer.itb`（[请求完整原名时的处理](#遇到问题)），传输字节数须与本地安装包一致。

- 传输失败或核对不符：**不要确认安装**。若正在等待回答，输入 `no` 取消。看到 `Installer stopped (exit 0)` 并进入串口诊断终端是正常的，不会自动重试。
- 核对无误且同意清空 UBI：输入 `yes` 并按 Enter。

看到 `[installer] Install complete. Rebooting...` 后，关闭 Tftpd64，等待自动重启。安装包已包含正式系统，**无需再刷升级包**。

若报错或未自动重启，保持通电，保留串口日志，不要重复确认、格式化或重刷。

## 4. 登录后台

1. 保持电脑直连黄色 1G LAN 口，网卡改回**自动获取 IP 和 DNS**。
2. 电脑获取新地址后，打开 `192.168.8.1`。用户名：`root`，初始密码：留空。
3. 核对机型和版本，立即设置管理员密码并修改 Wi-Fi 密码，再接入外网。

---

## 按键救援

仅限已安装支持 Reset 的 Chainloader 和网页救援系统的 UBI2 2.0 设备。普通升级不会更新这两项。救援会清除系统和配置，不重建整个 UBI。

[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)（文件名以 `squashfs-sysupgrade.itb` 结尾）。

断网前[核对升级包的 SHA-256](#verify)。不符或无法核对时，不要刷写。

救援系统无需密码。**拔掉其他网线**，电脑直连黄色 1G LAN 口，设为自动获取 IP 和 DNS。

| 指示灯 | 操作 |
| --- | --- |
| 通电前 | 松开 Reset，给路由器通电 |
| 第一次亮红灯（3 秒窗口） | 按住 Reset，保持到红灯转蓝再松开 |
| 蓝灯慢闪 | 打开 `http://192.168.1.1`，用 `root` 登录 |

不要按住 Reset 通电，也不要在正常系统中长按。错过红灯时请松手，等下次开机再试。

1. 核对主机名。只有显示 `w1700k-rescue` 时，才在 **系统 → 备份与更新** 上传升级包。
2. **不保留配置。** 救援系统不支持强刷。校验通过后确认，等待自动重启，期间不要断电。
3. 重启不代表刷写成功。到 `192.168.8.1` [登录后台](#4-登录后台)，核对固件版本。若仍显示 `w1700k-rescue` 或版本不符，停止刷写，接 TTL 查日志。

无法进入救援或校验失败，接 TTL 查日志。[完整重装](#1-准备)会清空 UBI，包括 `provisioning` 卷。

## 升级与迁移

直接升级或从 OpenWrt 迁移，须同时满足以下条件：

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

两行应依次显示 `gemtek,w1700k-ubi` 和 `2.0`。这只能核对当前系统报告的型号和兼容版本，**不能证明已刷入修正版 Chainloader**。请核对当初实际写入的 `chainload-uboot.itb` 来源。本项目从 `r44751-26.12.30_02.21.52` 起包含 [2 GiB 内存修正](https://github.com/yahuisme/w1700k-immortalwrt/commit/8668d39306bd8d1326e7efaccef743593f88e109)。普通升级不会更新引导。

</details>

旧布局或布局不明、任一项不符或无法确认时，不要直接升级，请[完整重装](#1-准备)。

1. 导出当前配置，[下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-) `…-squashfs-sysupgrade.itb`，并[核对 SHA-256](#verify)。不符或无法核对时停止。
2. 在 **系统 → 备份与更新** 上传升级包。建议取消勾选「保留设置并继续使用当前配置」。**从 OpenWrt 迁移时不保留配置，也不要整包恢复旧配置。**
3. **校验失败时不要强制刷写。** 校验通过后确认，等待自动重启，期间不要断电。
4. 若保留配置，用原管理地址登录并核对版本；否则按[首次登录步骤](#4-登录后台)操作。

可选：在当前系统通过 SSH 执行 `sysupgrade -T -n <镜像路径>`，仅校验，不刷写。校验通过不代表引导和分区布局符合要求。

<a id="verify"></a>

### 校验升级包（Windows）

1. 打开 PowerShell，输入 `Get-FileHash -Algorithm SHA256` 和一个空格，拖入升级包后按回车。
2. 在发布页 **Assets** 找到同名文件。将 `Hash` 与 `sha256:` 后的 64 位字符逐一核对，忽略大小写。

[返回按键救援](#按键救援) · [返回升级与迁移](#升级与迁移)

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

- 仅限引导已写入、比对并保存成功，且尚未开始安装。错过菜单可重启；下载失败后若提示按键，按提示返回菜单即可。[重新选安装项](#启动-installer)，无需重刷引导。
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
