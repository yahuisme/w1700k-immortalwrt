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

- **Routine upgrades:** When running this version of the installed system, W1700K FIT upgrades require an existing UBI attachment. They never attach or format automatically. A failed volume removal stops further removals, creation and writes. Earlier removals are not rolled back.
- **Before confirmation:** The Installer checks the native upgrade helpers and estimates an upper bound from the 3512 physical blocks on `mtd2`, less known bad blocks and at least four internal UBI blocks. It does not require a working old UBI. Only a complete `yes` line authorizes installation.
- **Before formatting:** After verifying factory data, the Installer checks the RAM root, mounts and backing device before releasing any old `fit0` mapping with `fitblk`. A release failure, timeout or failed `ubidetach` stops installation. It never forces an unmount or retries automatically.
- **After attachment, before creating any volume:** The Installer checks that `ubi0` is on `mtd2`, empty and has at least six slots. It subtracts the outstanding bad-block reserve from actual free blocks and checks the same budget: one logical eraseblock (LEB) for each environment volume and one for `factory`, Recovery and the full FIT rounded up separately to 126976-byte LEBs, and at least 17 LEBs for `rootfs_data`. Invalid readings or insufficient space stop installation. **Formatting has already erased the old data at this point.**
- **After writing:** BusyBox `cmp -n` compares exactly the bytes written. It ignores volume padding and needs no full-volume copy in RAM.

### Builds and outputs

[Build script](../scripts/build_installer.py) · [Payload checks](../scripts/installer_payload.py)

1. Save the final upgrade image and Chainloader. Build Recovery and the Installer last, using the same sources, toolchain and packages.
2. The script restores the normal configuration, recipes, overlay and outputs. It stops if any restore fails. Do not resume a firmware build with temporary package or rootfs state.
3. After a successful restore, the script places the Installer in the output directory, then writes `installer.json` with sizes and SHA-256 digests for the Installer and embedded images. Without this record, assembly is incomplete.

If you press `Ctrl+C` or the script receives `SIGTERM` during assembly, it waits for the current `make` to exit before restoring files. If a `.installer-*` directory in the build source root still contains `formal-*` backups, the script reports the path and refuses to retry. Confirm the build processes have stopped, keep the backups and check the original files before retrying.

Releases contain three ITB files.

<details>
<summary>Temporary images and FIT layout</summary>

Installer and Recovery are Ethernet-only. They retain hardware fixes, Ethernet drivers, SSH, UBI and flashing tools, but omit Wi-Fi drivers and radio firmware, Aurora, everyday apps and normal presets. Wi-Fi in the installed system is unchanged. Only Recovery includes LuCI, Bootstrap and Simplified Chinese.

The Chainloader defaults to `conf-uboot` and selects `config-1` for Linux. The upgrade image stores its filesystem in the external FIT data area, with offset and length aligned to 4 KiB. The Installer uses the built-in initramfs, not a separate ramdisk.

</details>

The installation logic comes from Kenneth Kasilag / hurrian's W1700K UBI Installer and remains under [GPL-3.0](LICENSE). This project maintains the partition checks, factory data validation, readback verification and error handling.

## Isolated tests

Set `TMPDIR` to a private, writable temporary directory. Run the following from the repository root using the system Python. Requirements: root privileges, BusyBox, python3-libfdt, python3-yaml, device-tree-compiler and u-boot-tools.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests/installer -v
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_installer_*.py' -v
```

The tests use regular files inside a chroot to simulate devices. They intercept erase, write, reboot, sync and wait operations without accessing host devices. These tests do not verify physical NAND flashing or booting on hardware.
