# W1700K ImmortalWrt 首次刷机 / 完整重装（含救砖）

## 先选刷机方式

| 设备当前状态 | 操作入口 | 需要下载 |
| --- | --- | --- |
| 首次刷机、旧分区布局或布局不明 | [拆机接 TTL，按第 1～4 步安装](#1-准备) | 引导和安装包 |
| 能进后台，已安装修正版引导，兼容 UBI2 2.0 | [升级与迁移](#升级与迁移) | 升级包 |
| 系统无法启动，已装 Reset 救援 | [按键救援](#按键救援) | 升级包 |

**旧版加装 Reset 救援**：需[完整重装一次](#1-准备)，普通升级不会安装救援功能。

## 1. 准备

> [!WARNING]
> 首次刷机和完整重装会清除原有系统与配置。
> 确认机型为 Quantum Fiber / Gemtek W1700K，并核对[硬件要求](installer/README.md#硬件要求)。NAND 规格不符或不明时，不要写入 Chainloader。

### 设备与工具

- Windows 电脑、网线、3.3V USB-TTL 转接器。
- [PuTTY 中文版](https://github.com/larryli/putty)：查看串口输出、输入命令。
- [Tftpd64 官方下载](https://github.com/PJO2/tftpd64/releases/)：在电脑上提供刷机文件。

### 下载引导和安装包

在[固件发布页](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)选择**同一次发布**的两个文件。新建 `C:\tftp`，只放这次下载的两个文件。

| 下载文件名结尾 | 用途 |
| --- | --- |
| `chainload-uboot.itb` | 引导（Chainloader），由原厂 U-Boot 写入，重启后提供启动菜单 |
| `initramfs-installer.itb` | 安装包（Installer），由 Chainloader 通过 TFTP 加载，内含完整系统和救援系统 |

<details>
<summary>核对完整文件名</summary>

```text
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-chainload-uboot.itb
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb
```

网页升级和按键救援另用 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb`，不要放进 TFTP 目录。

</details>

### 缩短两个文件名

为缩短串口命令，在电脑的 `C:\tftp` 目录中，删掉两个文件名共同的前缀 `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-`。改好后，目录中应只有这两个文件：

```text
chainload-uboot.itb
initramfs-installer.itb
```

## 2. 连接与设置

### 接线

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

用网线将电脑直连 W1700K 的**黄色 1G LAN 口**。路由器暂不通电。

### 电脑有线网卡

暂时关闭 Wi-Fi、VPN 和虚拟网卡。打开有线网卡的 IPv4 属性，手动填写：

```text
IP 地址：  192.168.1.10
子网掩码： 255.255.255.0
默认网关： 留空
DNS：      留空
```

### Tftpd64

- `Current Directory`：选择 `C:\tftp`。
- `Server interfaces`：选择有线网卡的 `192.168.1.10`。
- 防火墙弹出提示时，允许 Tftpd64 通过专用网络。

### PuTTY

在 Windows「设备管理器 → 端口」中找到 USB-TTL 对应的 COM 号，按下列参数设置 PuTTY：

```text
连接类型：串口（Serial）
串口：    实际 COM 号，例如 COM3
速度：    115200
数据位：  8
停止位：  1
校验：    无（None）
流控：    无（None）
```

点击「打开」，保持串口窗口和 Tftpd64 运行。

## 3. 刷入系统

在原厂 U-Boot 中刷入 Chainloader，再启动 Installer 安装系统。无法进入原厂 U-Boot 时，本教程不适用。

### 写入 Chainloader

> [!WARNING]
> 以下命令不能在替换版 U-Boot 中执行。已进入 Chainloader 菜单或无法确认环境时，请停止。

**① 先下载引导。** 原厂 TFTP 只有几秒的启动窗口。先复制下面三行，再通电。看到 `Hit any key to stop autoboot` 时按回车，确认进入原厂 U-Boot（通常显示 `ECNT>`）后立即粘贴。若最后一行完整但尚未执行，再按回车。

```text
setenv serverip 192.168.1.10
setenv ipaddr 192.168.1.1
tftpboot 0x89000000 chainload-uboot.itb
```

确认 Tftpd64 收到 `chainload-uboot.itb` 请求，串口显示加载地址为 `0x89000000`，`Bytes transferred` 的字节数与本地文件大小一致且不超过 `0x100000`（1 MiB）。**丢字、漏行、核对不符或下载失败时不要擦写。** [排查 TFTP](#遇到问题)

**② 设置启动命令，检查比对功能。** 等串口回到原厂提示符，再逐行输入。保留反斜杠和英文双引号。

```text
setenv one flash read 0x600000 0x100000 \$loadaddr
setenv two "; bootm"
setenv bootcmd "$one$two"
printenv bootcmd
cmp.b 0x89000000 0x89000000 1
```

核对两项输出，**丢字、漏行、报错或不符时不要擦写**：

- `bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`，其中 `$loadaddr` 必须原样显示。
- `cmp.b` 显示 `Total of 1 byte(s) were the same`。这里只用同一地址试一次命令，不代表固件已校验。

**③ 写入并读回核对。** 保持 Tftpd64 运行，确认 `initramfs-installer.itb` 仍在目录中。

> [!WARNING]
> **逐条执行，不要整段粘贴。** 每次只复制一条命令，核对串口回显的地址和长度后再按回车。等上一条成功并返回提示符才继续。擦写期间不要断电；报错、丢字或无法确认成功时，立即停止，保留串口日志，不要重启或重复执行。

1. 擦除：`flash erase 0x600000 0x100000`
2. 写入：`flash write 0x600000 0x100000 0x89000000`
3. 读回：`flash read 0x600000 0x100000 0x81800000`
4. 比对：`cmp.b 0x89000000 0x81800000 0x100000`
   **必须显示 `Total of 1048576 byte(s) were the same`**，即整个 1 MiB 区域一致。字节数不符或有差异都不要保存、不要重启。
5. 保存启动设置：`saveenv`
6. 确认保存成功后才重启：`reset`

### 启动 Installer

这次**不要中断原厂倒计时**。Chainloader 菜单出现后约 3 秒内，用方向键选 **`Boot installer via TFTP.`** 并按回车。

在 Tftpd64 中确认请求的是 `initramfs-installer.itb`，传输字节数与本次下载的安装包一致。不符或传输失败，不要确认安装。[旧版请求完整文件名？](#遇到问题)

### 确认安装

**安装会清空整个 UBI，包括配置和 `provisioning` 卷。安装期间不要断电。**

看到 `Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)`，输入 `yes` 并按 Enter 安装，输入 `no` 取消。

显示 `[installer] Install complete. Rebooting...` 后等路由器自动重启，**不用再刷升级包**。若报错或未自动重启，保留串口日志，不要盲目重刷。

## 4. 登录后台

刷机时用的是 `192.168.1.x` 网段，正式系统的后台地址是 **`192.168.8.1`**。

1. 保持连接黄色 1G LAN 口，将电脑的有线网卡恢复为**自动获取 IP 和 DNS**。
2. 浏览器打开 `192.168.8.1`，用户名 `root`，初始密码：留空。
3. 登录后立即设置管理员密码，再配置上网和 Wi-Fi。

---

## 按键救援

仅限已装 Reset 引导（Chainloader）和网页救援系统（Recovery）的 UBI2 2.0 设备。普通升级不会更新它们。进入救援页面不会自动刷机。

1. [下载升级包](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-)，文件名以 `squashfs-sysupgrade.itb` 结尾。
2. 救援系统免密。**拔掉其他网线**，电脑直连黄色 1G LAN 口，自动获取 IP 和 DNS。

### 通过 Reset 进入救援系统

| 指示灯 | 操作 |
| --- | --- |
| 通电前 | 松开 Reset，给路由器通电 |
| 红灯亮起 | 按住 Reset |
| 变为蓝灯 | 松开 Reset |
| 蓝灯慢闪 | 打开 `http://192.168.1.1`，用 `root` 登录 |

不要按住 Reset 通电，也不要在正常系统中长按。错过红灯就重新上电。

### 刷入升级包

1. 确认主机名是 `w1700k-rescue`。
2. 在 **系统 → 备份与更新** 上传升级包。**不保留配置，不支持强刷。**
3. 校验通过才确认，期间不要断电。
4. 重启后改用 `192.168.8.1` [登录后台](#4-登录后台)。

进不去或校验失败，接 TTL 看日志。[完整重装](#1-准备)会清空整个 UBI，包括 `provisioning` 卷。

## 升级与迁移

**升级前确认以下条件全部满足：**

- 已安装修正版 Chainloader。
- 设备标识为 `gemtek,w1700k-ubi`。
- UBI2 兼容版本为 2.0。

旧布局或布局不明，请[完整重装](#1-准备)。

### 网页升级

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

**TFTP 失败**：检查电脑 IP、Tftpd64 网卡、目录、文件名和防火墙。若尚未擦写且未保存环境，可断电重启，再次中断原厂启动，立即输入前三行下载命令。串口丢字或漏行时改为逐行输入。

**错过菜单**：重启后再选安装项，无需重刷 Chainloader。

</details>

<details>
<summary>旧版 Chainloader 请求完整文件名</summary>

若请求名与本次下载的 Installer 原文件名完全一致，把 `C:\tftp` 中的 `initramfs-installer.itb` 改回该原名，再选 `Boot installer via TFTP.`。确认文件名和传输字节数都与本次下载一致后再安装，不要混用旧文件。

</details>

<details>
<summary>后台打不开</summary>

1. 确认已经重启，电脑已恢复自动获取地址。没拿到地址就重插网线。
2. 用 `ipconfig` 查看有线网卡通过 DHCP 获得的 IPv4 默认网关，试着打开该地址。
3. 仍不通就看 TTL 串口启动日志。进入正式系统后可用 `ip -4 addr show br-lan` 查地址。不要直接重刷。

</details>

原厂数据损坏时，只能用本机的原厂备份恢复。

[返回项目首页](README.md) · [OpenWrt 设备资料](https://openwrt.org/toh/gemtek/mxf-w1700k)
