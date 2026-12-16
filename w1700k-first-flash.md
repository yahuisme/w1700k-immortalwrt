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
> 首次刷机和完整重装会清除原有系统与配置。先把本机原厂数据和配置备份到电脑。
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

#### ① 进入原厂 U-Boot，传输引导

> [!WARNING]
> 以下命令只在原厂 U-Boot 中执行，不能在替换版 U-Boot 中执行。如果已经看到 Chainloader 菜单，或无法确认当前环境，请停止。

**先复制下面一整行，再给路由器通电。** 串口第一次出现 `Hit any key to stop autoboot` 时按 Enter 或空格。确认进入原厂 U-Boot 后立即粘贴执行，一次设置两个临时 IP 并下载 Chainloader 到内存。

```text
setenv serverip 192.168.1.10 ; setenv ipaddr 192.168.1.1 ; tftpboot 0x89000000 chainload-uboot.itb
```

此时不要执行 `saveenv`，后面保存时可能会一并保存这两个地址。

确认整行命令没有被截断、没有报错，传输完成后核对以下三项：

- Tftpd64 显示路由器请求的是 `chainload-uboot.itb`。
- 串口显示加载地址为 `0x89000000`。
- 传输字节数与下载的 Chainloader 文件大小一致，且不超过 `0x100000`（1 MiB）。

**任一项不符或下载失败时不要擦写。** [排查 TFTP](#遇到问题)

#### ② 备份并核对启动命令

查看启动命令，把输出保存到电脑：

```text
printenv bootcmd bootcmd_orig
```

- 已有 `bootcmd_orig` 就保留原值。
- 没有备份且确认 `bootcmd` 是原厂值，才执行 `setenv bootcmd_orig "$bootcmd"`。不确定就停止。

备份确认无误后，粘贴下面一整行，设置并显示新的启动命令：

```text
setenv one flash read 0x600000 0x100000 \$loadaddr ; setenv two "; bootm" ; setenv bootcmd "$one$two" ; printenv bootcmd
```

核对输出，`$loadaddr` 必须原样保留。**有报错、没有输出或任何一处不同都不要擦写。**

`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`

#### ③ 擦除、写入并保存

> [!WARNING]
> 全程不要断电。以下每条命令都要等上一条成功后再执行。若报错，停在原厂 U-Boot，不要重启，保留串口日志。

核对启动命令一致后擦除：

```text
flash erase 0x600000 0x100000
```

擦除成功后写入：

```text
flash write 0x600000 0x100000 0x89000000
```

写入成功后才保存启动命令，避免设备重启时尝试加载尚未写好的引导：

```text
saveenv
```

`saveenv` 成功后，移除 `C:\tftp` 里的 `chainload-uboot.itb`，保留 Installer，保持 Tftpd64 运行。

**重启后只有约 3 秒，准备在 Chainloader 菜单中选择 `Exit`。**

```text
reset
```

### 启动 Installer

立即用方向键选中 **`Exit`**，按 Enter 进入 Chainloader 命令行。看到 `U-Boot>` 提示符后再继续。

菜单里的 `Boot installer via TFTP.` 默认请求完整文件名。粘贴下面一整行，用短文件名启动 Installer。**不要执行 `saveenv`**。

```text
setenv installfile initramfs-installer.itb && run boot_installer
```

在 Tftpd64 中确认请求的是 `initramfs-installer.itb`，传输字节数与本次下载的安装包一致。**文件不符或传输失败时，不要确认安装。**

<details>
<summary>错过菜单或请求名不对？</summary>

- 错过菜单：重启进入 Chainloader 菜单即可，无需重刷。
- 仍请求长文件名或旧名称：在 Chainloader 命令行重新粘贴上面一整行。重启后也要重新执行。不要使用之前下载的文件。

</details>

#### 确认安装

等待串口出现以下提示：

```text
Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)
```

**确认安装会清空整个 UBI 分区，包括配置和 `provisioning` 卷。**

确认加载的是本次下载的 Installer，再选择：

- 输入 `yes` 并按 Enter 开始安装。**安装期间不要断电。**
- 输入 `no` 并按 Enter 取消安装。

#### 等待自动重启

安装成功后，串口会显示：

```text
[installer] Install complete. Rebooting...
```

等待路由器自动重启，**不用再刷升级包。**

若只进入命令行、报错或未自动重启，保留串口日志，不要盲目重刷。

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

**TFTP 失败**：检查电脑 IP、Tftpd64 网卡、目录、文件名和防火墙。若错过原厂传输窗口，且尚未擦写，断电重启，再次中断原厂启动，立即粘贴第 ① 步的整行命令。若串口粘贴被截断，可按分号分开输入，保留引号内的 `; bootm`。

</details>

<details>
<summary>后台打不开</summary>

1. 确认已经重启，电脑已恢复自动获取地址。没拿到地址就重插网线。
2. 用 `ipconfig` 查看有线网卡通过 DHCP 获得的 IPv4 默认网关，试着打开该地址。
3. 仍不通就看 TTL 串口启动日志。进入正式系统后可用 `ip -4 addr show br-lan` 查地址。不要直接重刷。

</details>

原厂数据损坏时，只能用本机的原厂备份恢复。

[返回项目首页](README.md) · [OpenWrt 设备资料](https://openwrt.org/toh/gemtek/mxf-w1700k)
