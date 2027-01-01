# W1700K ImmortalWrt first installation and reinstallation

[简体中文](w1700k-first-flash.md) | English

Quantum Fiber / Gemtek W1700K. **First installation requires opening the case and connecting TTL. Later upgrades and Reset button recovery do not.**

## Choose a procedure

| Current setup | Procedure | Filename suffixes |
| --- | --- | --- |
| Stock firmware, an old or unknown partition layout, or a device that needs Reset button recovery added | [First installation or full reinstallation](#1-preparation) | `chainload-uboot.itb` and `initramfs-installer.itb` |
| Working system with the corrected Chainloader and a compatible UBI2 2.0 layout | [Upgrades and migration](#upgrades-and-migration) | `squashfs-sysupgrade.itb` |
| System will not boot, but a Reset-capable Chainloader and web Recovery are installed | [Reset button recovery](#reset-button-recovery) | `squashfs-sysupgrade.itb` |

Reset button recovery only reflashes the system. Rebuilding the entire UBI partition still requires a full reinstallation over TTL.

## 1. Preparation

> [!WARNING]
> First installation and full reinstallation erase the existing system and settings, including the `provisioning` volume. Keep backups of this unit's original partitions and calibration data safe. Never substitute backups from another device.
>
> Check the [hardware requirements](installer/README.en.md#hardware-requirements) before writing anything. **Do not write the Chainloader if the NAND specifications are unknown or incompatible.** The Installer checks the hardware only after the Chainloader has been written.

- Hardware: Windows PC, Ethernet cable, 3.3 V USB-to-TTL adapter and its driver.
- Software: [PuTTY for Windows](https://www.chiark.greenend.org.uk/~sgtatham/putty/latest.html) for the serial console and [Tftpd64](https://github.com/PJO2/tftpd64/releases/) for file transfers.

Save this guide offline before changing network settings.

### Download the Chainloader and Installer

Download both files from **the same release** on the [firmware releases page](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-). Show file extensions in Windows to avoid names ending in `.itb.itb`.

Create `C:\tftp`, put only these two files in it and rename them as follows:

| Component | Release filename suffix | TFTP filename |
| --- | --- | --- |
| Chainloader | `…-chainload-uboot.itb` | `chainload-uboot.itb` |
| Installer | `…-initramfs-installer.itb` | `initramfs-installer.itb` |

**Verify both SHA-256 digests before going offline.** Stop if either digest differs or you cannot verify it.

<details>
<summary>Check SHA-256 digests and full filenames on Windows</summary>

Run this in PowerShell on the PC, not in the serial console:

```powershell
Get-FileHash -Algorithm SHA256 C:\tftp\*.itb | Format-List Path, Hash
```

Use the table above to match each `Hash` to the 64 characters after `sha256:` for the original file under **Assets** on the release page. Letter case does not matter. Renaming a file does not change its digest.

Original filenames:

```text
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-chainload-uboot.itb
immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-installer.itb
```

For web upgrades and Reset button recovery, use `immortalwrt-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb`.

</details>

## 2. Connections and settings

### Wiring

**Disconnect power first. Use 3.3 V TTL. Do not connect VCC or use 5 V TTL or RS-232.**

With the Ethernet ports facing you, the pins run from left to right as shown below. If you cannot confirm the orientation, do not connect the adapter.

```text
1    2     3     4     5
TX   GND   VCC   N/A   RX
```

Connect only these three wires:

```text
W1700K TX  → TTL RX
W1700K GND → TTL GND
W1700K RX  → TTL TX
```

Unplug all other Ethernet cables. Connect the PC directly to the **yellow 1 Gbps LAN port**. Leave the router powered off.

### Ethernet adapter

Note your original settings. Temporarily disable Wi-Fi, VPNs and virtual network adapters. Set the PC's Ethernet IPv4 settings manually:

```text
IP address:      192.168.1.10
Subnet mask:     255.255.255.0
Default gateway: Leave blank
DNS:             Leave blank
```

### Tftpd64

- **Current Directory**: `C:\tftp`
- **Server interfaces**: `192.168.1.10`
- If Windows Firewall prompts you, allow Tftpd64 on private networks.

### PuTTY

Find the adapter's COM port under **Device Manager → Ports (COM & LPT)**. In PuTTY, open **Session**, select **Serial** and enter the COM port and speed. Check the remaining settings under **Connection → Serial**.

```text
Connection type: Serial
Serial line:     Your COM port (for example, COM3)
Speed:           115200
Data bits:       8
Stop bits:       1
Parity:          None
Flow control:    None
```

Click **Open**. Leave PuTTY and Tftpd64 running. Enter the commands below in the serial console, not over SSH.

## 3. Install the system

Write the Chainloader from stock U-Boot, then boot the Installer to install the full system and web Recovery. Keep the TTL adapter connected until installation finishes and the router restarts automatically.

### Write the Chainloader

> [!WARNING]
> This procedure requires access to the original stock U-Boot. Do not run these commands in a replacement U-Boot. Stop if you are already in the Chainloader menu or cannot identify the environment.

**Copy one command box at a time without a trailing newline.** Right-click in PuTTY to paste. Check the entire echoed line before pressing Enter. Wait for success and the prompt before continuing.

Pasting multiple lines can drop characters. Commands separated by semicolons can continue after an error. **If characters are missing, do not press Enter.** Clear the line. For long commands, expand the alternative below the block. Skip commands already completed. Stop on any error.

#### Download the Chainloader into RAM

Stock U-Boot allows little time to start TFTP. Before powering on, copy the first line below to set both IP addresses and start the download. If your serial connection has dropped characters before, expand the alternative and copy only its first command.

1. Power on the router. Press Enter when `Hit any key to stop autoboot` appears.
2. Confirm you are in stock U-Boot (usually `ECNT>`). Paste immediately, check the echo and press Enter.

```text
setenv serverip 192.168.1.10 ; setenv ipaddr 192.168.1.1 ; tftpboot 0x89000000 chainload-uboot.itb
```

<details>
<summary>Alternative: enter one command at a time</summary>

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

Check all three items after the download. A `#` indicates progress, not completion.

- Requested filename in Tftpd64: `chainload-uboot.itb`
- Load address in the serial console: `0x89000000`
- `Bytes transferred`: exactly the byte count under **Size** in the local file's properties and no more than `0x100000` (1 MiB)

**Do not erase or write anything if characters are missing, a check fails or the transfer is incomplete.** [Seeing repeated T T T messages?](#troubleshooting)

#### Set and check the boot command

Paste the two lines separately. Preserve the backslash, straight double quotes and the quoted `; bootm`. Do not save the environment yet.

```text
setenv one flash read 0x600000 0x100000 \$loadaddr ; setenv two "; bootm"
```

```text
setenv bootcmd "$one$two" ; printenv bootcmd
```

<details>
<summary>Alternative: enter one command at a time</summary>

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

**Continue only if there were no errors and the output matches exactly**, including the literal `$loadaddr`:

`bootcmd=flash read 0x600000 0x100000 $loadaddr; bootm`

The next command only checks that `cmp.b` is available. It does not verify the Chainloader file:

```text
cmp.b 0x89000000 0x89000000 1
```

Expect `Total of 1 byte(s) were the same`. **If any check above fails, do not erase or write anything.**

#### Write and read back the Chainloader

Before erasing, recheck the [NAND requirements](installer/README.en.md#hardware-requirements). Make sure Tftpd64 is still running and `initramfs-installer.itb` is in its directory.

> [!WARNING]
> From here on, run one command at a time. Check each address and length before pressing Enter. Keep power connected during erase and write operations. If a command reports an error, characters go missing or the result is unclear, stop and save the serial log. Do not restart or retry.

Recheck the [NAND requirements](installer/README.en.md#hardware-requirements) before erasing.

**1. Erase the Chainloader region**

```text
flash erase 0x600000 0x100000
```

**2. After a successful erase, write the Chainloader**

```text
flash write 0x600000 0x100000 0x89000000
```

**3. After a successful write, read it back to a different RAM address**

```text
flash read 0x600000 0x100000 0x81800000
```

**4. After a successful read, compare the entire 1 MiB region**

```text
cmp.b 0x89000000 0x81800000 0x100000
```

You must see **`Total of 1048576 byte(s) were the same`**. Otherwise, do not save or restart.

#### Save the boot settings and restart

```text
saveenv
```

Restart only after the save succeeds. **Let stock U-Boot start without interruption this time.**

```text
reset
```

### Boot the Installer

1. This time, **do not interrupt the stock boot countdown**. Wait for the Chainloader menu.
2. During the roughly three-second menu countdown, use the arrow keys to select `Boot installer via TFTP.` and press Enter.

> [!WARNING]
> Installation erases all of UBI, including the existing system, settings and `provisioning` volume. Keep power connected throughout installation.

When the serial console shows the following prompt, check the transfer before answering:

`Initialize/reinstall UBI2 on mtd2 and erase its contents? (yes/no)`

Check that Tftpd64 requested `initramfs-installer.itb` (see [Troubleshooting](#troubleshooting) if it requested the full original name). The transferred byte count must match the local Installer file size.

- If the transfer failed or either check fails, **do not confirm installation**. If the prompt is waiting for an answer, enter `no` to cancel. `Installer stopped (exit 0)` and a serial diagnostic shell are expected after cancellation. The Installer will not retry automatically.
- If both checks pass and you agree to erase UBI, type `yes` and press Enter.

When you see `[installer] Install complete. Rebooting...`, close Tftpd64 and wait for the automatic restart. The Installer already contains the full system. **You do not need to flash a separate upgrade image.**

If you see an error or the router does not restart automatically, leave it powered on and save the serial log. Do not confirm again, format or reflash.

## 4. First login

1. Keep the PC connected directly to the yellow 1 Gbps LAN port. Restore **automatic IP and DNS settings** on the Ethernet adapter.
2. After the PC receives a new address, open `192.168.8.1`. Sign in as `root` with a blank password.
3. Verify the model and version. Set the administrator password and change the Wi-Fi password immediately, before connecting to the internet.

---

## Reset button recovery

This requires UBI2 2.0 with a Reset-capable Chainloader and web Recovery already installed. Routine upgrades update neither component. Recovery erases the system and settings but does not rebuild all of UBI.

[Download the upgrade image](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-) ending in `squashfs-sysupgrade.itb`.

[Verify the SHA-256 digest](#verify) before going offline. Stop if it differs or you cannot verify it.

Recovery has no password. **Unplug all other Ethernet cables.** Connect the PC directly to the yellow 1 Gbps LAN port with automatic IP and DNS settings.

| Indicator | What to do |
| --- | --- |
| Before power-on | Leave Reset released and power on the router. |
| First red light (three-second window) | Press and hold Reset. Release it when the light changes from red to blue. |
| Slowly flashing blue | Open `http://192.168.1.1` and sign in as `root`. |

Do not hold Reset while powering on or press and hold it when the normal system is running. If you miss the red light, release the button and try again on the next boot.

1. Verify that the hostname is `w1700k-rescue`, then upload the upgrade image under **System → Backup / Flash Firmware**.
2. **Do not keep settings.** Recovery does not allow forced flashing. Confirm only after validation succeeds. Wait for the automatic restart without disconnecting power.
3. A reboot alone does not confirm success. [Sign in](#4-first-login) at `192.168.8.1` and check the firmware version. If you still see `w1700k-rescue` or the version is wrong, stop flashing and check the TTL logs.

If you cannot enter Recovery or validation fails, connect TTL to check the logs. A [full reinstallation](#1-preparation) erases UBI, including the `provisioning` volume.

## Upgrades and migration

A direct upgrade or migration from OpenWrt requires **all three** of the following:

- The corrected Chainloader is installed.
- The board identifier is `gemtek,w1700k-ubi`.
- The UBI2 compatibility version is 2.0.

<details>
<summary>How can I check whether a direct upgrade is possible?</summary>

Run these read-only commands in the current system's web terminal or over SSH:

```sh
cat /tmp/sysinfo/board_name
uci -q get 'system.@system[0].compat_version'
```

The two lines should show `gemtek,w1700k-ubi` and `2.0`, respectively. This only checks the board and compatibility version reported by the running system. **It does not prove the corrected Chainloader is installed.** Check the source of the `chainload-uboot.itb` you actually flashed. This project includes the [2 GiB memory fix](https://github.com/yahuisme/w1700k-immortalwrt/commit/8668d39306bd8d1326e7efaccef743593f88e109) starting with `r44751-26.12.30_02.21.52`. Routine upgrades do not update the Chainloader.

</details>

If the layout is old or unknown, or you cannot confirm every requirement, do not upgrade directly. Follow the [full reinstallation procedure](#1-preparation).

1. Export your current configuration and [download the upgrade image](https://github.com/yahuisme/w1700k-immortalwrt/releases?q=W1700K-ImmortalWrt-) ending in `…-squashfs-sysupgrade.itb`. [Verify the SHA-256 digest](#verify). Stop if it differs or cannot be verified.
2. Upload the image under **System → Backup / Flash Firmware**. We recommend clearing **Keep settings and retain the current configuration**. **When migrating from OpenWrt, do not keep settings or restore an entire old configuration backup.**
3. **Never force an image that fails validation.** After validation succeeds, confirm and wait for the automatic restart. Keep power connected.
4. If you kept settings, sign in at the previous address and verify the version. Otherwise, follow the [first login steps](#4-first-login).

Optional: Run `sysupgrade -T -n <image-path>` over SSH on the current system to test the image without flashing it. A successful test does not confirm the Chainloader or partition layout.

<a id="verify"></a>

### Verify the upgrade image on Windows

1. Open PowerShell. Type `Get-FileHash -Algorithm SHA256` followed by a space, drag the upgrade image into the window and press Enter.
2. Compare `Hash` with the 64 characters after `sha256:` for the same file under **Assets** on the release page. Ignore letter case.

[Back to recovery](#reset-button-recovery) · [Back to upgrades and migration](#upgrades-and-migration)

## Troubleshooting

<details>
<summary>Repeated T T T during the Chainloader download</summary>

`T T T` indicates a TFTP timeout. Stock U-Boot has a short window for starting the transfer. Slow input can miss it. **Do not erase or write anything if the download is incomplete.**

- No request in Tftpd64: Check the yellow 1 Gbps LAN port, [Ethernet adapter settings](#ethernet-adapter) and [Tftpd64 settings](#tftpd64).
- File not found: Check `C:\tftp\chainload-uboot.itb` for a double extension.
- `#` only indicates progress. `Bytes transferred` must match the local file size in bytes.

**Is it safe to power-cycle?**

- Only if you have not erased or written anything and have not run `saveenv`: You can power-cycle, [interrupt stock boot](#write-the-chainloader), set both temporary IP addresses again and run `tftpboot`.
- If you have erased, written or saved the environment, or you are unsure: **Keep power connected**, save the serial log and do not restart.

</details>

<details>
<summary>No serial output, no input or missing characters</summary>

- No output or input: Check [PuTTY settings](#putty). Before the first write, disconnect power to check [TX, RX and GND](#wiring).
- If the echo reads `tftpboot89000000` or `tftpbootx89000000`, characters are missing. Do not press Enter. If the command already failed and returned to `ECNT>` with both IP addresses set during this boot, re-enter only the download command. Check the spaces and `0x` prefix.

</details>

<details>
<summary>Missed the Chainloader menu or Installer file not found</summary>

- Proceed only if the Chainloader write, comparison and save succeeded and installation has not started. If you missed the menu, restart. If the download failed and the console prompts for a key, press it to return to the menu instead. [Select the Installer again](#boot-the-installer) without rewriting the Chainloader.
- Restore the PC copy's original filename only if Tftpd64 requests the exact full Installer filename from the same release. Select the menu item again and verify the filename and byte count before confirming.

</details>

<details>
<summary>Cannot open 192.168.8.1 after installation</summary>

Restore automatic IP and DNS settings as described under [First login](#4-first-login). Run `ipconfig` and open the IPv4 default gateway assigned by DHCP to the Ethernet adapter. If it still does not respond, check the TTL boot log rather than flashing again.

</details>

<details>
<summary>Damaged factory data</summary>

Stop writing. Restore factory data only from this unit's own original backup.

</details>

[Back to the project README](README.en.md) · [OpenWrt device reference](https://openwrt.org/toh/gemtek/mxf-w1700k)
