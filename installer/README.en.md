# W1700K UBI2 installation and recovery
[简体中文](README.md) | English

If you have the corrected Chainloader, board identifier `gemtek,w1700k-ubi` and UBI2 compatibility version 2.0, you can [upgrade or migrate from OpenWrt](../w1700k-first-flash.en.md#upgrades-and-migration) without reinstalling.

For a first installation, an old or unknown UBI2 layout, or a full UBI rebuild, connect a TTL adapter and follow the [first installation and reinstallation guide](../w1700k-first-flash.en.md). A full reinstallation erases the existing system and settings.

## Hardware requirements

Only NAND with **128 KiB erase blocks and 2 KiB pages** is supported. **Do not write the Chainloader if either specification is unknown or different.** The Installer's hardware checks run only after the Chainloader has been written.

- **Stock serial console only:** Check this unit's power-on log. If it does not list both values, look up the exact NAND chip part number in the manufacturer's datasheet. Total capacity or another unit's log is not sufficient.
- **Linux access on this unit:** Identify the target NAND device (`mtdX`) in `/proc/mtd`, then read the [sysfs attributes](https://github.com/torvalds/linux/blob/v6.18/Documentation/ABI/testing/sysfs-class-mtd) below. Do not reuse an index from another router.

| Parameter | Local path (replace `X` with the actual index) | Required value in bytes |
| --- | --- | --- |
| Erase block size | `/sys/class/mtd/mtdX/erasesize` | `131072` |
| Page size | `/sys/class/mtd/mtdX/writesize` | `2048` |

If you cannot identify the target NAND or verify both values, treat the specifications as unknown.

## Images and installation

| Component | Purpose and limitations |
| --- | --- |
| Chainloader | Starts from stock U-Boot. Accesses UBI read-only. Boots Recovery via the Reset button or loads the Installer over TFTP from the serial menu. |
| Installer | After serial confirmation and factory data validation, rebuilds UBI2, sizes the `recovery` volume to fit the image, and writes Recovery and the full system from the same build. |
| Recovery | Runs in RAM and configures only the yellow Gigabit LAN port. Uses the native FIT upgrade process. Does not delete volumes if it cannot determine the FIT length. Stops rather than formatting if no attached UBI device is found. |

[Reset button recovery](../w1700k-first-flash.en.md#reset-button-recovery) is based on [smazurov/w1700k-boot](https://github.com/smazurov/w1700k-boot/tree/069ef6f9fa07cb0b5dfffc5ee2f7a9eac80fccda). Routine upgrades do not update the Chainloader or Recovery.

### Write safeguards

1. Before asking for confirmation, the Installer loads and checks the native upgrade helpers without erasing or writing anything. It proceeds only after receiving a complete `yes` line.
2. During reinstallation, the kernel may still hold an old UBI volume through `fit0`. After validating factory data, the Installer checks for `fit0`. If present, it verifies the RAM root, mount state and backing device before releasing the mapping with `fitblk`. If release fails, the wait times out or `ubidetach` fails, it stops before formatting. It does not force an unmount or retry automatically.
3. After writing, the Installer uses BusyBox `cmp -n` to compare the bytes it wrote against the readback. It ignores volume padding and does not copy the entire volume into RAM.

### Builds and outputs

The build saves the final upgrade image and Chainloader first, then reuses the same sources, toolchain and packages for Recovery and the Installer. Each uses a separate temporary configuration with hardware fixes, drivers, Ethernet, SSH, UBI and flashing tools, but without Aurora, everyday apps or the project's normal presets. Of the two temporary images, only Recovery includes native LuCI, the Bootstrap theme and Simplified Chinese support.

- **Boot format:** The Chainloader's default FIT configuration is `conf-uboot`. It selects `config-1` when booting a Linux FIT. The final upgrade image stores the filesystem in the FIT external data area, with both offset and length aligned to 4 KiB. The outer Installer uses only the built-in initramfs and does not accept a separate ramdisk.
- **Build order:** The temporary images are built last. The build then restores the normal configuration, recipes, overlay and outputs. It does not resume building the full firmware with temporary package or rootfs state.
- **Build record:** After writing the Installer, the build generates `installer.json` with the sizes and SHA-256 digests of the embedded images and the Installer. If assembly stops after creating the image but before generating the record, assembly can be retried. Releases contain only three ITB files.

The installation logic comes from Kenneth Kasilag / hurrian's W1700K UBI Installer and remains under [GPL-3.0](LICENSE). This project maintains the partition checks, factory data validation, readback verification and error handling.

## Isolated tests

Set `TMPDIR` to a private, writable temporary directory. Run the following from the repository root using the system Python. Requirements: root privileges, BusyBox, python3-libfdt, python3-yaml, device-tree-compiler and u-boot-tools.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/installer -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_installer_*.py' -v
```

The tests use regular files inside a chroot to simulate devices. They intercept erase, write, reboot, sync and wait operations without accessing host devices. These tests do not verify physical NAND flashing or booting on hardware.
