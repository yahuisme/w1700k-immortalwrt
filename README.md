# W1700K ImmortalWrt

简体中文 | [English](README.en.md)

适用于 Quantum Fiber / Gemtek W1700K，基于 [ImmortalWrt 官方 master 分支](https://github.com/immortalwrt/immortalwrt/tree/master)。

## 固件下载

[下载固件](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-) · **[首次刷机和重装](w1700k-first-flash.md)** · [按键救援](w1700k-first-flash.md#按键救援) · [升级与迁移](w1700k-first-flash.md#升级与迁移)

**首装和完整重装会清空系统与配置。** 需拆机接 TTL，按下表前两行下载同版文件，写入前[核对 NAND 规格](installer/README.md#硬件要求)。

| 文件名后缀 | 用途 |
| --- | --- |
| `chainload-uboot.itb` | 在原厂 U-Boot 中首次刷入或重刷 Chainloader |
| `initramfs-installer.itb` | 由 Chainloader 启动，初始化或重建 UBI2，安装完整系统和救援系统 |
| `squashfs-sysupgrade.itb` | 兼容 UBI2 2.0 的系统升级、迁移或按键救援 |

升级须已安装修正版 Chainloader。按键救援须已安装支持 Reset 的引导和网页救援系统。普通升级不会更新引导或救援系统。

## 固件特性

- 支持 Airoha NPU/PPE 硬件加速。
- 首页显示温度和风扇状态。
- 无线发射功率最高可配置为 30 dBm，实际可选值受频段和区域限制。
- 预装中文 LuCI 和 Aurora 主题。

## 预装应用

| 应用 | 功能 |
| --- | --- |
| [Airoha SoC](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-npu) | 查看 SoC 和 NPU 状态 |
| [风扇控制](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-fancontrol) | 设置温控曲线和风扇转速 |
| [FlowSense](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-flowsense) | 管理网络流量和硬件加速 |
| [WiFi 7](https://github.com/yahuisme/packages/tree/main/luci-app-wifi7) | 管理无线射频和 MLO |
| [EasyMesh](https://github.com/yahuisme/packages/tree/main/luci-app-easymesh) | 配置主路由和子路由，查看回程连接，默认关闭 |
| [HomeProxy](https://github.com/yahuisme/packages/tree/main/luci-app-homeproxy) | 管理代理连接，内置 sing-box-tiny，需自行配置 |
| Aurora 配置 | 调整主题和界面设置 |
| 网页终端 | 在浏览器中使用命令行 |
| 网络唤醒 | 远程唤醒局域网设备 |

Aurora 主题、配置应用和中文包可通过 [Aurora 项目的签名 APK 源](https://github.com/eamonxg/luci-theme-aurora)更新。

## 默认设置

适用于全新安装或不保留配置的升级。首次登录请设置管理员密码并修改 Wi-Fi 密码。

- 管理地址：[192.168.8.1](http://192.168.8.1/)
- 登录账号：`root`，初始密码留空
- Wi-Fi 密码：`12345678`

首次启动时检测到全部三个频段才会应用下表预设。请按当地法规调整区域（默认 `US`）。功率为配置值，非实测值。

| 项目 | 2.4 GHz | 5 GHz | 6 GHz |
| --- | --- | --- | --- |
| 状态 | 开启 | 开启 | 关闭 |
| SSID | `W1700K` | `W1700K` | `W1700K-6G` |
| 加密 | WPA2-PSK | WPA2-PSK | WPA3-SAE |
| 信道 | 1 | 36 | 37 |
| 模式 | EHT20 | EHT160 | EHT320 |
| 配置功率 | 25 dBm | 25 dBm | 25 dBm |

## 构建与发布

每日构建，也可手动运行 [Actions](https://github.com/yahuisme/w1700k-immortalwrt/actions/workflows/W1700K.yaml)。仅保留最新一版固件，构建记录保留 30 天。

[W1700K UBI2 安装与救援](installer/README.md) · [补丁说明与来源](user/w1700k-patches/SOURCES.md) · [ARM64 构建环境](docker/README.md)
