# Exact native-fix source fixtures

Source-only deterministic gzip/tar. The archive and each member are SHA-256-bound in `manifest.json`.

- `immortalwrt-clock/`: 21 native clock patches verified at ImmortalWrt `717aa637`, plus the separately checked SPI-only `610-01` in `immortalwrt/`. The pristine clock driver is identical in Linux `v6.18.66` and `v6.18.68`. Two historical `legacy-clock/` inputs cover refusal of old or mixed patch sets.
- ImmortalWrt `717aa637c7fd3301c0255a890b8e9b7811ab4493` supplies the mt76 recipe and native EEPROM patch. The mt76 files come from its hash-verified `8ff5a5a13ace9dc7156bd53644243b30d9ef7df9` archive. Function hashes cover the fixes formerly carried by `915–919`, including the updated NPU lock and refill ordering from `b0df9dce`.
- The EIP93 definition in `crypto.mk` matches `717aa637`; unrelated package definitions differ. The post-924 NPU file retains its recorded source identity.
- `platform.sh.fixture` is the unmodified AN7581 `target/linux/airoha/an7581/base-files/lib/upgrade/platform.sh` from `3fa0682…`. The test pins its SHA-256 and runs the prepared platform check with a normal FIT and a read-only helper stub; no sysupgrade is executed.

`tests/test_native_fixes.py` runs the production guards and replays the reached native and local patches with zero fuzz. It does not run kernel code, hardware I/O or a firmware build. Refresh only from exact reviewed upstream inputs; do not update hashes to accept an unexplained change.
