# W1700K ImmortalWrt

[简体中文](README.md) | English

Firmware for the Quantum Fiber / Gemtek W1700K, built from the [official ImmortalWrt master branch](https://github.com/immortalwrt/immortalwrt/tree/master).

## Firmware downloads

[Download firmware](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-) · **[First installation and reinstallation](w1700k-first-flash.en.md)** · [Reset button recovery](w1700k-first-flash.en.md#reset-button-recovery) · [Upgrades and migration](w1700k-first-flash.en.md#upgrades-and-migration)

**Installation and full reinstallation erase the system and settings.** Open the case for TTL access. Use the first two files from the same release and [check NAND geometry](installer/README.en.md#hardware-requirements) before writing.

| Filename suffix | When to use it |
| --- | --- |
| `chainload-uboot.itb` | Install or reinstall the Chainloader from stock U-Boot. |
| `initramfs-installer.itb` | Boot the Installer from the Chainloader to initialize or rebuild UBI2 and install the full system and Recovery. |
| `squashfs-sysupgrade.itb` | Upgrade, migrate or recover using the Reset button on a compatible UBI2 2.0 system. |

Direct upgrades require the corrected Chainloader. Reset button recovery requires a Reset-capable Chainloader and web Recovery. Routine upgrades update neither component.

## Features

- Airoha NPU/PPE hardware acceleration.
- Temperature and fan status on the overview page.
- Configurable Wi-Fi transmit power up to 30 dBm, subject to band and region limits.
- Simplified Chinese language support for LuCI and the Aurora theme.

## Preinstalled apps

| App | Purpose |
| --- | --- |
| [Airoha SoC](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-npu) | Check SoC and NPU status. |
| [Fan control](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-fancontrol) | Set the temperature curve and fan speed. |
| [FlowSense](https://github.com/yahuisme/packages/tree/main/luci-app-airoha-flowsense) | Manage network traffic and hardware acceleration. |
| [WiFi 7](https://github.com/yahuisme/packages/tree/main/luci-app-wifi7) | Manage wireless radios and MLO. |
| [EasyMesh](https://github.com/yahuisme/packages/tree/main/luci-app-easymesh) | Set up controllers and agents and check backhaul status. Disabled by default. |
| [HomeProxy](https://github.com/yahuisme/packages/tree/main/luci-app-homeproxy) | Manage proxy connections. Includes sing-box-tiny. Requires configuration. |
| Aurora settings | Customize the theme and interface. |
| Web terminal | Access the command line in a browser. |
| Wake on LAN | Wake devices on your local network. |

Update the Aurora theme, settings app and Chinese language pack through [Aurora's signed APK repository](https://github.com/eamonxg/luci-theme-aurora).

## Default settings

These defaults apply after a first installation or an upgrade without retained settings. Set an administrator password and change the Wi-Fi password immediately after signing in.

- Web interface: [192.168.8.1](http://192.168.8.1/)
- Username: `root`. Leave the password blank on first login.
- Wi-Fi password: `12345678`

Wi-Fi presets apply only if the router detects all three radio bands in the expected configuration on first boot. The default region is `US`. Select the correct region for local regulations. Configured power is not a measurement of actual output.

| Setting | 2.4 GHz | 5 GHz | 6 GHz |
| --- | --- | --- | --- |
| Radio | Enabled | Enabled | Disabled |
| SSID | `W1700K` | `W1700K` | `W1700K-6G` |
| Encryption | WPA2-PSK | WPA2-PSK | WPA3-SAE |
| Channel | 1 | 36 | 37 |
| Mode | EHT20 | EHT160 | EHT320 |
| Configured power | 25 dBm | 25 dBm | 25 dBm |

## Builds and releases

Builds run daily or manually via [GitHub Actions](https://github.com/yahuisme/w1700k-immortalwrt/actions/workflows/W1700K.yaml). Only the latest firmware is retained. Build records are kept for 30 days.

[W1700K UBI2 installation and recovery](installer/README.en.md) · [Patch notes and sources (Chinese)](user/w1700k-patches/SOURCES.md) · [ARM64 build environment (Chinese)](docker/README.md)
