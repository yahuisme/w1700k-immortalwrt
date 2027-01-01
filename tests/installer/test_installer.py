"""Run the real installer in a disposable chroot with BusyBox ash.

Requires root, busybox and its dynamic libraries; never exposes host /dev or
/sys. Hardware commands, sync, reboot and sleep are scripts, not applets.
"""
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SYSTEM = 'immortalwrt'
VENDOR_ECC = 'sys/class/mtd/mtd0/ecc_failures'
FACTORY_BLOB = 'tmp/factory-build/factory.bin'


class InstallerSourceTest(unittest.TestCase):
    def test_native_upgrade_sources_and_patch_order(self):
        fixtures = ROOT / 'tests/installer/fixtures' / SYSTEM
        rows = (fixtures / 'README.md').read_text().splitlines()
        for name in ('functions.sh', 'common.sh', 'fit.sh', 'nand.sh', 'uci.sh'):
            with self.subTest(helper=name):
                digest = hashlib.sha256((fixtures / name).read_bytes()).hexdigest()
                self.assertEqual([row.split('|')[3].strip() for row in rows
                                  if row.startswith(f'| {name} |')], [digest])
        custom = (ROOT / 'user/default/custom.sh').read_text()
        native = custom.split('native_patches=(', 1)[1].split(')', 1)[0].split()
        self.assertEqual(native[:3], ['006-w1700k-native-fit-check.patch',
                                      '007-w1700k-fit-release-retry.patch',
                                      '008-w1700k-recovery-volume-guard.patch'])

    def test_installer_overlay_is_self_contained(self):
        for name in ["installer/install.sh", "lib/preinit/00_installer"]:
            path = ROOT / "installer/files" / name
            self.assertTrue(path.is_file(), f"Missing migrated installer overlay: {path}")
            self.assertGreater(path.stat().st_size, 0)


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="installer-test-", dir=os.environ["TMPDIR"])
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Optional native ARM64 Installer BusyBox plus its musl from that
        # same image, already extracted into a private fixture directory.
        if target := os.environ.get('W1700K_INSTALLER_BUSYBOX_ROOT'):
            target = Path(target)
            for name in ('bin/busybox', 'lib/libc.so', 'lib/libgcc_s.so.1'):
                self.put(name, (target / name).read_bytes(), 0o755)
            (self.root / 'lib/ld-musl-aarch64.so.1').symlink_to('libc.so')
        else:
            self.put("bin/busybox", Path("/usr/bin/busybox").read_bytes(), 0o755)
            libs = subprocess.check_output(["ldd", "/usr/bin/busybox"], text=True)
            for token in libs.split():
                if token.startswith("/") and Path(token).is_file():
                    self.put(token, Path(token).read_bytes(), 0o755)
        for cmd in "sh ash head cat readlink basename mkdir mktemp hexdump dd strings grep cut tr sed wc cp printf cmp rm awk sha256sum".split():
            (self.root / "bin" / cmd).symlink_to("busybox")
        # Ubuntu ash has a sleep builtin which bypasses PATH stubs. Override
        # it only in the private scripts, never in the shipped installer.
        sleep_stub = b'sleep() { /bin/sleep "$@"; }\n'
        installer = (ROOT / "installer/files/installer/install.sh").read_bytes()
        self.put("installer/install.sh", installer.replace(b'#!/bin/sh\n', b'#!/bin/sh\n' + sleep_stub, 1), 0o755)
        self.put("preinit", sleep_stub + (ROOT / "installer/files/lib/preinit/00_installer").read_bytes())
        self.put("dev/null", b"")
        self.put("dev/zero", bytes(65536))
        raw = bytearray(0x600000)
        dsd = b"wan_mac=02:11:22:33:44:55\nlan_mac=02:11:22:33:44:66\nfan_id=FAN\nserial_number=SERIAL\n"
        raw[0x400000:0x400000+len(dsd)] = dsd
        raw[0x405000:0x406e00] = b"\x90\x79" + b"E" * (0x1e00-2)
        self.put("dev/mtd0", raw)
        for n, name, size, off in [(0,"vendor",0x600000,0),(1,"chainloader",0x100000,0x600000),(2,"ubi",0x1b700000,0x700000)]:
            for k,v in {"name":name,"size":size,"offset":off,"erasesize":131072}.items():
                self.put(f"sys/class/mtd/mtd{n}/{k}", str(v)+"\n")
        self.put('sys/class/mtd/mtd2/writesize', '2048\n')
        self.put('sys/class/mtd/mtd2/bad_blocks', '0\n')
        self.put(VENDOR_ECC, '0\n')
        self.put("proc/device-tree/compatible", b"gemtek,w1700k-ubi\0airoha,an7581\0")
        self.put("sys/class/ubi/ubi0/mtd_num", "2\n")
        for n in range(5):
            self.put(f"dev/ubi0_{n}", b"")
        self.put("dev/ubi0", b"")
        for suffix in ["initramfs-recovery", "squashfs-sysupgrade"]:
            self.put(f"installer/{SYSTEM}-airoha-an7581-gemtek_w1700k-ubi-{suffix}.itb", (suffix.encode()+b"\0")*100)
        self.refresh_manifest()
        for cmd in "sync reboot sleep ubiformat mknod".split():
            self.stub(cmd, 'echo "'+cmd+' $*" >> /calls\nexit 0\n')
        self.stub("ubinfo", "exit 1\n")
        self.real_upgrade_helpers()
        (self.root / "tmp").mkdir()

    def refresh_manifest(self):
        images = sorted((self.root / "installer").glob("*.itb"))
        self.manifest = ''.join(hashlib.sha256(image.read_bytes()).hexdigest() +
                                '  ' + image.name + '\n' for image in images)
        self.put("installer/payload.sha256", self.manifest)

    def put(self, p, data, mode=0o644):
        p = self.root / str(p).lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.is_symlink():
            p.unlink()
        p.write_bytes(data.encode() if isinstance(data, str) else data)
        p.chmod(mode)

    def stub(self, cmd, body):
        self.put("bin/"+cmd, "#!/bin/sh\n"+body, 0o755)

    def real_upgrade_helpers(self):
        for name, target in [("functions.sh", "functions.sh"), ("common.sh", "upgrade/common.sh"),
                             ("nand.sh", "upgrade/nand.sh"), ("fit.sh", "upgrade/fit.sh"),
                             ("uci.sh", "config/uci.sh")]:
            self.put("lib/" + target, (ROOT / 'tests/installer/fixtures' / SYSTEM / name).read_bytes())
        self.put("proc/mtd", 'mtd0: 00600000 00020000 "vendor"\nmtd1: 00100000 00020000 "chainloader"\nmtd2: 1b700000 00020000 "ubi"\n')
        self.stub("fw_printenv", "exit 1\n")  # Fresh env has no rootfs_data_max.
        self.stub("ubidetach", 'echo "ubidetach $*" >> /calls\nrm -rf /sys/class/ubi/ubi0*\n')
        self.fresh_attach()
        self.stub("ubirmvol", '''echo "ubirmvol $*" >> /calls
[ ! -f /tmp/fail-remove ] || [ "$3" != "$(cat /tmp/fail-remove)" ] || exit 8
for vol in /sys/class/ubi/ubi0_*; do
  if [ "$(cat "$vol/name")" = "$3" ]; then rm -rf "$vol"; exit 0; fi
done
exit 1
''')
        self.stub("ubimkvol", '''echo "ubimkvol $*" >> /calls
shift
id= name=
while [ "$#" -gt 0 ]; do
  case "$1" in -n) id="$2"; shift;; -N) name="$2"; shift;; esac
  shift
done
if [ -z "$id" ]; then
  id=0
  while [ -d "/sys/class/ubi/ubi0_$id" ]; do id=$((id + 1)); done
fi
mkdir -p "/sys/class/ubi/ubi0_$id"
echo "$name" > "/sys/class/ubi/ubi0_$id/name"
: > "/dev/ubi0_$id"
''')
        self.stub("ubiupdatevol", '''echo "ubiupdatevol $*" >> /calls
if [ "$2" = -s ]; then cat > "$1"; else cp "$2" "$1"; fi
''')

    def fresh_attach(self, **overrides):
        metrics = dict(mtd_num=2, eraseblock_size=126976, avail_eraseblocks=3400,
                       bad_peb_reserve_deficit=0, volumes_count=0, max_vol_count=128)
        metrics.update(overrides)
        self.stub('ubiattach', '''echo "ubiattach $*" >> /calls
mkdir -p /sys/class/ubi/ubi0
[ ! -e /sys/class/ubi/ubi0_3 ] || exit 1
''' + ''.join(f"echo '{value}' > /sys/class/ubi/ubi0/{name}\n"
              for name, value in metrics.items() if value is not None))

    def mapped_fit(self):
        self.put('proc/self/mountinfo', '1 0 0:1 / / rw - tmpfs tmpfs rw\n')
        self.put('sys/class/block/fit0/dev', '254:0\n')
        self.put('sys/class/block/ubiblock0_4/dev', '253:0\n')
        self.put('dev/fit0', b'')
        lower = self.root / 'sys/devices/platform/fitblk/lower_dev'
        lower.parent.mkdir(parents=True)
        lower.symlink_to('../../../class/block/ubiblock0_4')
        self.stub('fitblk', '''echo "fitblk $*" >> /calls
[ "$1" = /dev/fit0 ] && [ -s /tmp/factory-build/factory.bin ] || exit 2
: > /releasing
''')
        # Removal of the disk and closure of its backing device are asynchronous.
        self.stub('sleep', '''echo "sleep $*" >> /calls
if [ -f /releasing ]; then
  if [ -d /sys/class/block/fit0 ]; then
    rm -rf /sys/class/block/fit0
  else
    rm -f /sys/devices/platform/fitblk/lower_dev /releasing
  fi
fi
''')
        self.stub('ubidetach', '''echo "ubidetach $*" >> /calls
if [ -L /sys/devices/platform/fitblk/lower_dev ]; then
  echo 'error 16 (Resource busy)'
  exit 255
fi
rm -rf /sys/class/ubi/ubi0*
''')
        return lower

    def test_existing_fit_released_once_before_detach(self):
        self.mapped_fit()
        p = self.run_installer()
        self.assertIn('Sync complete', p.stdout)
        self.assertEqual(self.calls.splitlines()[:6], [
            'fitblk /dev/fit0', 'sleep 1', 'sleep 1', 'sleep 1',
            'ubidetach -p /dev/mtd2', 'ubiformat /dev/mtd2 -y'])
        self.assertEqual(self.calls.count('fitblk '), 1)
        self.assertEqual(self.calls.count('reboot'), 1)

    def test_fit_close_can_lag_sysfs_removal(self):
        self.mapped_fit()
        self.stub('fitblk', 'rm -rf /sys/class/block/fit0 /sys/devices/platform/fitblk/lower_dev\n: > /releasing\n')
        self.stub('ubidetach', '[ ! -e /releasing ] || exit 255\nrm -rf /sys/class/ubi/ubi0*\n')
        self.assertIn('Sync complete', self.run_installer().stdout)

    def test_mapped_fit_requires_consent_and_valid_factory(self):
        self.mapped_fit()
        self.assertIn('User aborted', self.run_installer('no\n').stdout)
        self.assertEqual(self.calls, '')
        self.put(VENDOR_ECC, 'bad\n')
        self.assertIn('stage=read factory data', self.run_installer().stdout)
        self.assertEqual(self.calls, '')

    def test_mounted_or_foreign_fit_is_not_released(self):
        lower = self.mapped_fit()
        ram = (self.root / 'proc/self/mountinfo').read_text()
        for mounts in ('', '1 0 0:2 / / rw - overlay overlay rw\n',
                       ram + '2 1 254:0 / /rom ro - squashfs /dev/root ro\n'):
            with self.subTest(mounts=mounts):
                self.put('proc/self/mountinfo', mounts)
                self.assertIn('Unsafe FIT mount state', self.run_installer().stdout)
                self.assertEqual(self.calls, '')
        self.put('proc/self/mountinfo', ram)
        (lower.parent / 'other/ubiblock0_4').mkdir(parents=True)
        self.put('sys/class/block/ubiblock1_4/dev', '253:1\n')
        for path in ('../../../class/block/ubiblock1_4', 'other/ubiblock0_4'):
            lower.unlink()
            lower.symlink_to(path)
            self.assertIn('Unexpected FIT backing device', self.run_installer().stdout)
            self.assertEqual(self.calls, '')

    def test_fit_release_failure_or_timeout_never_detaches(self):
        self.mapped_fit()
        for status, message in ((8, 'Cannot release'), (0, 'Timed out')):
            with self.subTest(status=status):
                self.put('calls', '')
                self.stub('fitblk', f'echo "fitblk $*" >> /calls\nexit {status}\n')
                p = self.run_installer()
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(message, p.stdout)
                self.assertNotIn('Formatting NAND', p.stdout)
                self.assertEqual(self.calls.splitlines(), ['fitblk /dev/fit0'] + ['sleep 1'] * (0 if status else 5))

    def test_detach_failure_stops_before_format(self):
        self.mapped_fit()
        self.stub('ubidetach', 'echo ubidetach >> /calls\nexit 255\n')
        p = self.run_installer()
        self.assertIn('stage=prepare UBI exit=255', p.stdout)
        self.assertNotIn('Formatting NAND', p.stdout)
        self.assertNotIn('ubiformat', self.calls)
        self.assertNotIn('reboot', self.calls)

    def test_real_helpers_first_migration_and_ttl_recovery_without_fit_sh(self):
        self.patch_native_nand()
        (self.root / 'lib/upgrade/fit.sh').unlink()
        # Prior failures do not invalidate reads whose counter stays unchanged.
        self.put(VENDOR_ECC, '4294967295\n')

        # No existing volume is required: first migration, damaged/unattached
        # UBI and attached layouts all reach the same rebuild path.
        for scenario in ["existing", "first-migration", "damaged-unattached", "attached-empty", "missing-fit"]:
            with self.subTest(scenario=scenario):
                for path in (self.root / "sys/class/ubi").glob("ubi0*"):
                    shutil.rmtree(path)
                attached = scenario in ["existing", "attached-empty", "missing-fit"]
                if attached:
                    self.put("sys/class/ubi/ubi0/mtd_num", "2\n")
                self.stub('ubinfo', f'exit {0 if scenario == "existing" else 1}\n')
                if scenario == "missing-fit":
                    self.put("sys/class/ubi/ubi0_2/name", "factory\n")
                self.put("calls", "")
                p = self.run_installer()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn("reboot returned", p.stdout)
                self.assertIn("stage=reboot", p.stdout)
                self.assertIn("reboot", self.calls)
                self.assertIn("Sync complete", p.stdout)
                self.assertEqual("Existing UBI layout detected" in p.stdout, scenario == "existing")
                self.assertIn("ubiformat /dev/mtd2 -y", self.calls)
                self.assertIn("ubiupdatevol /dev/ubi0_4 -s", self.calls)
                self.assertEqual("ubidetach" in self.calls, attached)
                image = self.root / f"installer/{SYSTEM}-airoha-an7581-gemtek_w1700k-ubi-squashfs-sysupgrade.itb"
                self.assertEqual((self.root / "dev/ubi0_4").read_bytes(), image.read_bytes())
                self.assertEqual((self.root / "sys/class/ubi/ubi0_4/name").read_text().strip(), "fit")
                self.assertEqual((self.root / "sys/class/ubi/ubi0_5/name").read_text().strip(), "rootfs_data")
                # On freshly formatted UBI, native nand_upgrade_fit creates the
                # actual FIT volume. A temporary create/remove pair is unnecessary.
                fit_creates = [line for line in self.calls.splitlines()
                               if line.startswith("ubimkvol ") and "-N fit" in line]
                self.assertEqual(fit_creates, [f"ubimkvol /dev/ubi0 -N fit -s {image.stat().st_size}"])
                self.assertNotIn("ubirmvol /dev/ubi0 -N fit", self.calls)

    def test_upgrade_helpers_must_load_before_confirmation_or_ubi_mutation(self):
        p = self.run_installer('no\n')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('User aborted', p.stdout)
        self.assertEqual(self.calls, '')
        nand = (self.root / 'lib/upgrade/nand.sh').read_bytes()
        cases = (
            ('lib/functions.sh', None, 'functions.sh'),
            ('lib/upgrade/common.sh', None, 'common.sh'),
            ('lib/upgrade/common.sh', b'broken() {\n', 'common.sh'),
            ('lib/upgrade/nand.sh', b'return 7\n', 'exit=7'),
            *(('lib/upgrade/nand.sh', nand + f'\nunset -f {name}\n'.encode(), name)
              for name in ('nand_upgrade_fit', 'nand_find_volume', 'nand_upgrade_prepare_ubi',
                           'nand_find_ubi', 'ubi_mknod', 'find_mtd_index', 'board_name')),
            ('proc/mtd', None, 'find_mtd_index'),
            ('proc/mtd', b'mtd3: 1b700000 00020000 "ubi"\n', 'find_mtd_index'),
            ('lib/upgrade/nand.sh', nand + b'\nfind_mtd_index() { echo 2; return 1; }\n', 'find_mtd_index'),
        )
        for path, replacement, diagnostic in cases:
            with self.subTest(path=path, diagnostic=diagnostic):
                self.real_upgrade_helpers()
                if replacement is None:
                    (self.root / path).unlink()
                else:
                    self.put(path, replacement)
                self.put('calls', '')
                p = self.run_installer()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertEqual(self.calls, '', p.stdout)
                self.assertIn('stage=load upgrade helpers', p.stdout)
                self.assertIn(diagnostic, p.stdout)
                self.assertNotIn('Initialize/reinstall', p.stdout)
                self.assertFalse((self.root / 'tmp/factory-build').exists())

    def test_installer_lost_attachment_after_recovery_never_reformats(self):
        self.stub('ubiupdatevol', '''echo "ubiupdatevol $*" >> /calls
cp "$2" "$1" || exit 1
if [ "$1" = /dev/ubi0_3 ]; then rm /sys/class/ubi/ubi0/mtd_num; fi
''')
        self.patch_native_nand()
        self.put('tmp/sysinfo/board_name', 'gemtek,w1700k-ubi\n')
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('stage=write fit', result.stdout)
        self.assertIn('ubiupdatevol /dev/ubi0_3', self.calls)
        self.assertEqual(self.calls.count('ubiformat '), 1, self.calls)
        self.assertEqual(self.calls.count('ubiattach '), 1, self.calls)
        self.assertNotIn('reboot', self.calls)

    def capacity_payloads(self):
        # Two separately rounded images: 2 + 3 LEBs, not 4 combined.
        for image, size in zip(sorted((self.root / 'installer').glob('*.itb')),
                               (126976 + 1, 2 * 126976 + 1), strict=True):
            image.write_bytes(b'X' * size)
        self.refresh_manifest()
        self.patch_native_nand()
        self.put('tmp/sysinfo/board_name', 'gemtek,w1700k-ubi\n')

    def test_installer_capacity_before_confirmation(self):
        self.capacity_payloads()
        self.mapped_fit()
        # 3512 PEBs minus four internal blocks; 2 env + factory + images + 17.
        exact = 3512 - 4 - (3 + 2 + 3 + 17)
        path = 'sys/class/mtd/mtd2/bad_blocks'
        self.put(path, f'{exact}\n')
        self.assertIn('User aborted', self.run_installer('no\n').stdout)
        for bad in (f'{exact + 1}\n', None, '0\n\n', '00\n', '0\x00\n', '18446744073709551616\n'):
            with self.subTest(bad=bad):
                if bad is None:
                    (self.root / path).unlink()
                else:
                    self.put(path, bad)
                result = self.run_installer()
                self.assertEqual(self.calls, '')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('stage=check NAND capacity', result.stdout)
                self.assertNotIn('Initialize/reinstall', result.stdout)
                self.assertFalse((self.root / 'tmp/factory-build').exists())

    def test_installer_capacity_before_first_volume(self):
        self.capacity_payloads()
        for changes in ({'avail_eraseblocks': 24}, {'avail_eraseblocks': 25, 'bad_peb_reserve_deficit': 1},
                        {'mtd_num': 3}, {'eraseblock_size': 131072}, {'max_vol_count': 5},
                        {'mtd_num': None}, {'eraseblock_size': None}, {'max_vol_count': None},
                        {'volumes_count': None}, {'avail_eraseblocks': 3513},
                        {'volumes_count': 1}, {'avail_eraseblocks': '026'}, {'avail_eraseblocks': None},
                        {'avail_eraseblocks': '18446744073709551616'}, {'bad_peb_reserve_deficit': None},
                        {'bad_peb_reserve_deficit': '-1'}, {'bad_peb_reserve_deficit': '0\n0'}):
            with self.subTest(changes=changes):
                self.put('sys/class/ubi/ubi0/mtd_num', '2\n')
                self.fresh_attach(**changes)
                self.put('calls', '')
                result = self.run_installer()
                self.assertEqual(self.calls.count('ubiformat '), 1, self.calls)
                self.assertEqual(self.calls.count('ubiattach '), 1, self.calls)
                self.assertNotRegex(self.calls, 'ubimkvol|ubiupdatevol|ubirmvol|reboot')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('stage=check attached UBI capacity', result.stdout)
        # Only the fresh attachment counts. The old UBI may have no free LEBs.
        self.put('sys/class/ubi/ubi0/avail_eraseblocks', '0\n')
        self.fresh_attach(avail_eraseblocks=26, bad_peb_reserve_deficit=1, max_vol_count=6)
        self.put('calls', '')
        result = self.run_installer()
        self.assertIn('Sync complete', result.stdout)
        self.assertEqual(self.calls.count('ubimkvol '), 6)
        self.assertIn('ubimkvol /dev/ubi0 -N rootfs_data -m', self.calls)
        self.assertEqual(self.calls.count('reboot'), 1)

    def test_installer_capacity_requires_verified_image_sizes(self):
        self.capacity_payloads()
        for output, status in [('1', 8), ('0', 0), ('18446744073709551616', 0), ('01', 0)]:
            with self.subTest(output=output, status=status):
                self.stub('wc', f'echo {output}; exit {status}\n')
                result = self.run_installer()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('stage=check NAND capacity', result.stdout)
                self.assertNotIn('Initialize/reinstall', result.stdout)
                self.assertEqual(self.calls, '')

    def test_real_helpers_fit_write_failure_stops_before_reboot(self):
        self.stub("ubiupdatevol", '''echo "ubiupdatevol $*" >> /calls
[ "$2" != -s ] || exit 8
cp "$2" "$1"
''')
        p = self.run_installer()
        self.assertEqual(p.returncode, 8, p.stdout)
        self.assertIn("stage=write fit", p.stdout)
        self.assertNotIn("reboot", self.calls)

    def test_confirmed_recovery_does_not_prompt_again_in_ubiformat(self):
        self.stub("ubiformat", '''echo "ubiformat $*" >> /calls
case " $* " in *" -y "*) exit 0;; esac
echo SECOND_FORMAT_PROMPT
read -r answer
[ "$answer" = y ]
''')
        p = self.run_installer("yes\n")
        self.assertIn("Sync complete", p.stdout)
        self.assertNotIn("SECOND_FORMAT_PROMPT", p.stdout)

    def test_failed_ubinfo_still_requires_confirmation(self):
        # Failed probe can mean corrupt or unattached UBI, not first install.
        shutil.rmtree(self.root / "sys/class/ubi/ubi0")
        for answer in ["no\n", ""]:
            with self.subTest(answer=answer):
                p = self.run_installer(answer)
                self.assertIn("User aborted", p.stdout)
                self.assertEqual(p.returncode, 0, p.stdout)
                self.assertNotIn("ubiformat", self.calls)

    def test_recovery_accepts_only_clean_validated_fit(self):
        (self.root / 'bin/ls').symlink_to('busybox')
        self.put('lib/upgrade/platform.sh', 'platform_check_image() { fit_check_image "$1"; }')
        self.put('lib/upgrade/zz-recovery.sh', (ROOT / 'installer/recovery/lib/upgrade/zz-recovery.sh').read_bytes())
        self.put('tmp/firmware.bin', b'\xd0\x0d\xfe\xedfixture')
        self.stub('fit_check_sign', 'test "$2" = /tmp/firmware.bin && test ! -e /tmp/bad')
        script = """. /lib/functions.sh; include /lib/upgrade
            ALLOW_BACKUP=1
            notify_firmware_no_backup() { ALLOW_BACKUP=0; }
            platform_check_image /tmp/firmware.bin
            echo $? $ALLOW_BACKUP"""
        for valid, board, bad, status in [(1, 'gemtek,w1700k-ubi', False, 0),
                                          (0, 'gemtek,w1700k-ubi', False, 74),
                                          (1, 'other', False, 74),
                                          (1, 'gemtek,w1700k-ubi', True, 74)]:
            with self.subTest(valid=valid, board=board, bad=bad):
                self.put('tmp/sysinfo/board_name', board)
                if bad:
                    self.put('tmp/bad', '')
                result = self.run_ash(f'VALID={valid}; ' + script)
                self.assertEqual(result.stdout.strip(), f'{status} 0')
                self.assertEqual(self.calls, '')

    def load_recovery(self):
        ls = self.root / 'bin/ls'
        if not ls.is_symlink():
            ls.symlink_to('busybox')
        self.put('lib/upgrade/zz-recovery.sh',
                 (ROOT / 'installer/recovery/lib/upgrade/zz-recovery.sh').read_bytes())
        for name, value in (('eraseblock_size', 126976), ('max_vol_count', 128),
                            ('volumes_count', 6), ('avail_eraseblocks', 64),
                            ('bad_peb_reserve_deficit', 0)):
            self.put(f'sys/class/ubi/ubi0/{name}', f'{value}\n')

    def patch_native_nand(self):
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / 'package/base-files/files/lib/upgrade/nand.sh'
            source.parent.mkdir(parents=True)
            source.write_bytes((self.root / 'lib/upgrade/nand.sh').read_bytes())
            patches = ROOT / 'user/w1700k-patches/patches'
            for name in ('007-w1700k-fit-release-retry.patch', '008-w1700k-recovery-volume-guard.patch'):
                result = subprocess.run(['patch', '-p1', '--batch', '--forward', '--fuzz=0', '-i', str(patches / name)],
                                        cwd=work, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.put('lib/upgrade/nand.sh', source.read_bytes())

    def upgrade_stage2(self, recovery=False):
        self.patch_native_nand()
        if recovery:
            self.load_recovery()
        else:
            (self.root / 'bin/ls').symlink_to('busybox')
            self.put('sys/class/ubi/ubi0/max_vol_count', '128\n')
        # The platform patch (006) changes stage 1 only. Use the real stage 2
        # dispatch, not a direct call to nand_upgrade_fit.
        self.put('lib/upgrade/platform.sh',
                 (ROOT / 'tests/fixtures/w1700k-native-fixes/platform.sh.fixture').read_bytes())
        self.put('tmp/sysinfo/board_name', 'gemtek,w1700k-ubi\n')
        self.put('sys/firmware/devicetree/base/chosen/rootdisk', b'\0\0\0\x01')
        self.put('sys/class/mtd/mtd2/of_node/volumes/fit/phandle', b'\0\0\0\x01')
        self.put('sys/class/mtd/mtd2/of_node/volumes/fit/volname', b'fit\0')
        for n, name in enumerate(('ubootenv', 'ubootenv2', 'factory', 'recovery', 'fit', 'rootfs_data')):
            self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
            self.put(f'sys/class/ubi/ubi0_{n}/reserved_ebs', '1\n')
            self.put(f'dev/ubi0_{n}', name.encode())
        for cmd in ('mount', 'umount', 'ubiblock', 'ubiformat', 'ubiattach'):
            self.stub(cmd, f'echo "{cmd} $*" >> /calls\nexit 1\n')
        self.stub('ubidetach', 'echo "ubidetach $*" >> /calls\n')
        for cmd in ('find', 'sort'):
            (self.root / 'bin' / cmd).symlink_to('busybox')
        self.stub('fit_check_sign', '/bin/busybox cmp /tmp/accepted "$2"')
        self.put('tmp/accepted', b'\xd0\x0d\xfe\xedfixture')
        self.put('tmp/firmware.bin', (self.root / 'tmp/accepted').read_bytes())
        # Model a non-returning reboot so the native success path cannot
        # fall through to nand_do_upgrade_failed in the test shell.
        return '''. /lib/functions.sh; include /lib/upgrade
reboot() { echo "reboot $*" >> /calls; exit 0; }
UPGRADE_OPT_ADD_PROVISIONING=1
platform_do_upgrade /tmp/firmware.bin'''

    def recovery_stage2(self):
        return self.upgrade_stage2(recovery=True)

    def test_formal_fit_stops_at_first_failed_removal(self):
        script = self.upgrade_stage2()
        names = ('fit', 'rootfs', 'rootfs_data')
        for failure in (*names, ''):
            with self.subTest(failure=failure):
                self.put('calls', '')
                self.put('tmp/fail-remove', failure)
                shutil.rmtree(self.root / 'sys/class/ubi/ubi0_127', ignore_errors=True)
                for n, name in enumerate(names, 4):
                    self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
                result = self.run_ash(script)
                mutations = [s for s in self.calls.splitlines() if s.startswith('ubi')]
                if failure:
                    stop = names.index(failure)
                    self.assertEqual(mutations, [f'ubirmvol /dev/ubi0 -N {name}' for name in names[:stop + 1]])
                    self.assertIn('sysupgrade failed', result.stdout)
                    for n in range(stop, len(names)):
                        self.assertEqual((self.root / f'sys/class/ubi/ubi0_{4 + n}/name').read_text(), names[n] + '\n')
                else:
                    self.assertIn('sysupgrade successful', result.stdout)
                    self.assertIn('ubimkvol /dev/ubi0 -N provisioning -n 127 -s 131072', mutations)
                    self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), (self.root / 'tmp/accepted').read_bytes())

    def test_formal_fit_lost_ubi_never_formats(self):
        script = self.upgrade_stage2()
        path = self.root / 'sys/class/ubi/ubi0/mtd_num'
        for identity in (None, '3\n', ''):
            with self.subTest(identity=identity):
                self.put('calls', '')
                if identity is None:
                    path.unlink()
                else:
                    path.write_text(identity)
                result = self.run_ash(script)
                self.assertIn('sysupgrade failed', result.stdout)
                self.assertIn('cannot confirm attached UBI', result.stdout)
                self.assertNotRegex(self.calls, 'ubiattach|ubiformat|ubidetach|ubirmvol|ubimkvol|ubiupdatevol')
                self.assertEqual((self.root / 'dev/ubi0_5').read_bytes(), b'rootfs_data')

    def test_other_fit_board_keeps_native_fallbacks(self):
        script = self.upgrade_stage2()
        self.put('tmp/sysinfo/board_name', 'quantum,q1000k-ubi\n')
        self.stub('ubirmvol', 'echo "ubirmvol $*" >> /calls; exit 8\n')
        self.run_ash(script)
        self.assertIn('ubirmvol /dev/ubi0 -N fit\nubirmvol /dev/ubi0 -N rootfs_data', self.calls)
        self.put('calls', '')
        (self.root / 'sys/class/ubi/ubi0/mtd_num').unlink()
        self.run_ash(script)
        self.assertIn('ubiattach -m 2\nubiformat /dev/mtd2 -y\nubiattach -m 2', self.calls)

    def test_recovery_stage2_rechecks_fit_before_any_volume_change(self):
        script = self.recovery_stage2()
        check = '''. /lib/functions.sh; include /lib/upgrade
notify_firmware_no_backup() { :; }
VALID=1; platform_check_image /tmp/firmware.bin'''
        image = (self.root / 'tmp/accepted').read_bytes()
        for changed in (b'UBI#fixture', image[:-1], image):
            with self.subTest(changed=changed):
                self.put('calls', '')
                self.put('tmp/firmware.bin', image)
                self.assertEqual(self.run_ash(check).returncode, 0)
                self.put('tmp/firmware.bin', changed)
                result = self.run_ash(script)
                if changed == image:
                    self.assertIn('sysupgrade successful', result.stdout)
                    self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), image)
                else:
                    self.assertNotRegex(self.calls, 'ubidetach|ubiformat|ubiattach|ubirmvol|ubimkvol|ubiupdatevol')
                    self.assertIn('sysupgrade failed', result.stdout)
                    self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), b'fit')
                self.assertEqual((self.root / 'dev/ubi0_2').read_bytes(), b'factory')
                self.assertEqual((self.root / 'dev/ubi0_3').read_bytes(), b'recovery')

    def check_recovery_cmp_rejected(self, body):
        script = self.recovery_stage2()
        self.stub('cmp', body)
        result = self.run_ash(script)
        self.assertIn('cmp -n', result.stdout)
        self.assertIn('sysupgrade failed', result.stdout)
        self.assertNotRegex(self.calls, 'ubidetach|ubiformat|ubiattach|ubirmvol|ubimkvol|ubiupdatevol')
        self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), b'fit')

    def test_recovery_stage2_requires_bounded_compare_before_removal(self):
        self.check_recovery_cmp_rejected('shift 2; exec /bin/busybox cmp "$@"')

    def test_recovery_stage2_rejects_cmp_always_equal(self):
        self.check_recovery_cmp_rejected('exit 0')

    def test_recovery_stage2_rejects_cmp_error_on_mismatch(self):
        self.check_recovery_cmp_rejected('/bin/busybox cmp "$@" || exit 2')

    def test_recovery_stage2_checks_written_fit_before_success(self):
        script = self.recovery_stage2()
        self.stub('ubiupdatevol', '''echo "ubiupdatevol $*" >> /calls
cat > "$1" || exit 1
case "$(cat /damage)" in
    short) head -c 5 /tmp/accepted > "$1";;
    mismatch) printf X | dd of="$1" bs=1 conv=notrunc;;
    padded) printf 'padding' >> "$1";;
esac
''')
        for damage in ('short', 'mismatch', 'padded'):
            with self.subTest(damage=damage):
                self.put('calls', '')
                self.put('damage', damage)
                # The mock UBI tools don't maintain these kernel counters.
                if (self.root / 'sys/class/ubi/ubi0_127').exists():
                    self.put('sys/class/ubi/ubi0/volumes_count', '7\n')
                    for n in (4, 5):
                        self.put(f'sys/class/ubi/ubi0_{n}/reserved_ebs', '1\n')
                result = self.run_ash(script)
                self.assertEqual(self.calls.count('ubiupdatevol '), 1, result.stdout)
                self.assertEqual('sysupgrade successful' in result.stdout, damage == 'padded', result.stdout)
                if damage != 'padded':
                    self.assertIn('FIT readback failed', result.stdout)
                    self.assertIn('sysupgrade failed', result.stdout)
        self.assertEqual((self.root / 'dev/ubi0_127').read_bytes(), b'')

    def test_recovery_stage2_does_not_restore_leftover_backup(self):
        script = self.recovery_stage2()
        self.put('tmp/sysupgrade.tgz', b'stale')
        result = self.run_ash(script)
        self.assertNotIn('mount -t ubifs', self.calls)
        self.assertIn('sysupgrade successful', result.stdout)
        self.assertEqual((self.root / 'tmp/sysupgrade.tgz').read_bytes(), b'stale')

    def test_recovery_upgrade_never_formats_unattached_ubi(self):
        self.patch_native_nand()
        self.load_recovery()
        self.stub('ubiattach', 'echo attach >> /calls; exit 1')
        self.put('tmp/firmware.bin', b'fixture')
        self.put('sys/class/ubi/ubi0_0/name', 'ubootenv')
        self.put('sys/class/ubi/ubi0_1/name', 'ubootenv2')
        self.put('sys/class/ubi/ubi0_2/name', 'factory')
        self.put('sys/class/ubi/ubi0_3/name', 'recovery')
        self.put('sys/class/ubi/ubi0_127/name', 'provisioning')
        self.put('sys/class/ubi/ubi0/volumes_count', '5\n')
        self.put('dev/ubi0_127', b'preserve')
        script = '. /lib/functions.sh; include /lib/upgrade; CI_KERNPART=fit; nand_upgrade_fit /tmp/firmware.bin cat'
        self.assertEqual(self.run_ash(script).returncode, 0)
        self.assertIn('ubiupdatevol /dev/ubi0_4 -s', self.calls)
        self.assertNotIn('ubiformat', self.calls)
        self.assertEqual((self.root / 'dev/ubi0_127').read_bytes(), b'preserve')
        self.put('calls', '')
        shutil.rmtree(self.root / 'sys/class/ubi/ubi0')
        self.assertNotEqual(self.run_ash(script).returncode, 0)
        self.assertEqual(self.calls, '')

    def test_recovery_requires_successful_fit_length_before_removal(self):
        self.patch_native_nand()
        self.load_recovery()
        (self.root / 'bin/zcat').symlink_to('busybox')
        image = b'\xd0\x0d\xfe\xedfixture'
        script = '. /lib/functions.sh; include /lib/upgrade; CI_KERNPART=fit; '
        # A plausible count must not mask either producer's nonzero exit.
        failed_wc = 'wc() { /bin/wc "$@"; return 8; }; '
        for cmd, fault in (('cat', failed_wc), ('zcat', failed_wc),
                           ('zcat', 'zcat() { /bin/zcat; return 8; }; '),
                           ('zcat', '')):
            with self.subTest(cmd=cmd, fault=fault):
                self.put('tmp/firmware.bin', image if cmd == 'cat' else gzip.compress(image))
                for n, name in enumerate(('ubootenv', 'ubootenv2', 'factory', 'recovery', 'fit', 'rootfs_data')):
                    self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
                    self.put(f'sys/class/ubi/ubi0_{n}/reserved_ebs', '1\n')
                self.put('calls', '')
                result = self.run_ash(script + fault + 'nand_upgrade_fit /tmp/firmware.bin ' + cmd)
                if fault:
                    self.assertEqual(self.calls, '')
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn('Recovery: cannot measure FIT image', result.stdout)
                else:
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertIn(f'ubiupdatevol /dev/ubi0_4 -s {len(image)} -', self.calls)
                    self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), image)

    def test_recovery_reuses_provisioning_inventory(self):
        self.patch_native_nand()
        self.put('tmp/sysinfo/board_name', 'gemtek,w1700k-ubi\n')
        self.put('tmp/firmware.bin', b'fixture')
        # All native removal targets sort before ID 87, so only the inventory
        # needs that name. Fail reads after the first removal in Recovery.
        script = """. /lib/functions.sh; include /lib/upgrade
cat() {
    case "$1" in
        */ubi0_87/name|*/max_vol_count)
            echo "${1##*/}" >> /reads
            if [ "$mode" = formal ]; then
                [ -s /calls ] || return 8
            else
                [ ! -s /calls ] || return 8
            fi;;
    esac
    /bin/cat "$@" || return 1
    case "$1" in */ubi0_87/name) [ "$mode" != unreadable ] || return 8;; esac
}
CI_KERNPART=fit
nand_upgrade_fit /tmp/firmware.bin cat"""
        for mode in ('existing', 'unreadable', 'missing', 'disabled', 'formal'):
            with self.subTest(mode=mode):
                self.put('calls', '')
                self.put('reads', '')
                shutil.rmtree(self.root / 'sys/class/ubi')
                self.put('sys/class/ubi/ubi0/mtd_num', '2\n')
                self.load_recovery()
                if mode == 'formal':
                    (self.root / 'lib/upgrade/zz-recovery.sh').unlink()
                existing = mode in ('existing', 'unreadable')
                self.put('sys/class/ubi/ubi0_87/name', 'provisioning\n' if existing else 'factory\n')
                self.put('dev/ubi0_87', b'preserve')
                self.put('sys/class/ubi/ubi0/volumes_count', '4\n')
                self.put('sys/class/ubi/ubi0/max_vol_count', '96\n')
                self.put('sys/class/ubi/ubi0/avail_eraseblocks', '2\n' if mode == 'missing' else '0\n')
                for n, name in enumerate(('fit', 'rootfs', 'rootfs_data')):
                    self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
                    self.put(f'sys/class/ubi/ubi0_{n}/reserved_ebs', '16\n' if n == 2 else '1\n')
                enabled = int(mode != 'disabled')
                result = self.run_ash(f'mode={mode}; UPGRADE_OPT_ADD_PROVISIONING={enabled}; ' + script)
                if mode == 'unreadable':
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn('cannot confirm UBI volume names', result.stdout)
                    self.assertEqual(self.calls, '')
                    continue
                self.assertEqual(result.returncode, 0, result.stdout)
                expected = [f'ubirmvol /dev/ubi0 -N {name}' for name in ('fit', 'rootfs', 'rootfs_data')]
                if mode in ('missing', 'formal'):
                    expected.append('ubimkvol /dev/ubi0 -N provisioning -n 95 -s 131072')
                self.assertEqual(self.calls.splitlines(), expected + [
                    'ubimkvol /dev/ubi0 -N fit -s 7', 'ubimkvol /dev/ubi0 -N rootfs_data -m',
                    'ubiupdatevol /dev/ubi0_0 -s 7 -'])
                reads = (self.root / 'reads').read_text().splitlines()
                self.assertCountEqual(reads, ['name', 'max_vol_count'])
                self.assertEqual((self.root / 'dev/ubi0_87').read_bytes(), b'preserve')

    def test_recovery_preflights_capacity_and_stops_on_failed_removal(self):
        self.patch_native_nand()
        self.load_recovery()
        self.put('tmp/sysinfo/board_name', 'gemtek,w1700k-ubi\n')
        image = b'\xd0\x0d\xfe\xed' + bytes(126973)  # Just over one LEB.
        self.put('tmp/firmware.bin', image)
        script = '. /lib/functions.sh; include /lib/upgrade; CI_KERNPART=fit; nand_upgrade_fit /tmp/firmware.bin cat'
        for mode, free, data, failed_volume in (
            ('exact', '0', 18, ''), ('short', '0', 17, ''),
            ('invalid', '18446744073709551616', 18, ''), ('remove', '0', 18, 'fit'),
            ('no-slots', '0', 18, ''), ('unreadable', '0', 18, ''), ('small-overlay', '0', 18, ''),
            ('reserve-exact', '0', 19, ''), ('reserve-short', '0', 18, ''),
            ('reserve-unknown', '0', 18, ''), ('provision-exact', '0', 20, ''),
            ('provision-occupied', '0', 20, ''), ('provision-short', '0', 19, ''),
            ('missing-name', '64', 18, ''),
            ('missed-fit', '64', 18, ''), ('count-mismatch', '64', 18, ''),
            ('ubirmvol', '0', 18, ''), ('ubimkvol', '0', 18, ''), ('ubiupdatevol', '0', 18, ''),
        ):
            with self.subTest(mode=mode):
                self.put('calls', '')
                self.put('tmp/fail-remove', failed_volume)
                self.put('sys/class/ubi/ubi0/avail_eraseblocks', free + '\n')
                self.put('sys/class/ubi/ubi0/volumes_count', '129\n' if mode == 'no-slots' else
                         '7\n' if mode == 'provision-occupied' else '6\n')
                self.put('sys/class/ubi/ubi0/bad_peb_reserve_deficit', '1\n' if mode.startswith('reserve-') else '0\n')
                if mode == 'reserve-unknown':
                    (self.root / 'sys/class/ubi/ubi0/bad_peb_reserve_deficit').unlink()
                self.stub('fw_printenv', 'echo 2031616\n' if mode == 'small-overlay' else 'exit 1\n')
                for n, name, lebs in ((0, 'ubootenv', 1), (1, 'ubootenv2', 1), (2, 'factory', 1),
                                      (3, 'recovery', 100), (4, 'fit', 1), (5, 'rootfs_data', data)):
                    self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
                    self.put(f'sys/class/ubi/ubi0_{n}/reserved_ebs', f'{lebs}\n')
                    self.put(f'dev/ubi0_{n}', name.encode())
                if mode == 'unreadable':
                    (self.root / 'sys/class/ubi/ubi0_5/reserved_ebs').unlink()
                if mode == 'missing-name':
                    (self.root / 'sys/class/ubi/ubi0_2/name').unlink()
                if mode == 'count-mismatch':
                    self.put('sys/class/ubi/ubi0/volumes_count', '7\n')
                fault = ''
                if mode == 'missed-fit':
                    fault = '''
cat() {
  case "$1" in */ubi0_4/name) if [ ! -e /tmp/missed ]; then : > /tmp/missed; return 1; fi;; esac
  /bin/cat "$@"
};'''
                shutil.rmtree(self.root / 'sys/class/ubi/ubi0_127', ignore_errors=True)
                if mode == 'provision-occupied':
                    self.put('sys/class/ubi/ubi0_127/name', 'unrelated\n')
                    self.put('dev/ubi0_127', b'keep')
                if mode.startswith('ubi'):
                    (self.root / 'bin' / mode).chmod(0o644)
                result = self.run_ash(fault + 'UPGRADE_OPT_ADD_PROVISIONING=' + str(int(mode.startswith('provision-'))) + '; ' + script)
                if mode.startswith('ubi'):
                    (self.root / 'bin' / mode).chmod(0o755)
                    self.assertIn(f'Recovery: missing required tool: {mode}', result.stdout)
                self.assertNotIn('ubiformat', self.calls)
                self.assertEqual((self.root / 'dev/ubi0_3').read_bytes(), b'recovery')
                if mode in ('exact', 'reserve-exact', 'provision-exact'):
                    self.assertEqual(result.returncode, 0, result.stdout)
                    self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), image)
                    if mode == 'provision-exact':
                        self.assertEqual((self.root / 'sys/class/ubi/ubi0_127/name').read_text(), 'provisioning\n')
                else:
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    for n, name in ((4, 'fit'), (5, 'rootfs_data')):
                        self.assertEqual((self.root / f'dev/ubi0_{n}').read_bytes(), name.encode())
                        self.assertEqual((self.root / f'sys/class/ubi/ubi0_{n}/name').read_text(), name + '\n')
                    self.assertEqual(self.calls, 'ubirmvol /dev/ubi0 -N fit\n' if failed_volume else '')
                    if not failed_volume:
                        self.assertIn('Recovery:', result.stdout)
                    if mode in ('missing-name', 'missed-fit'):
                        self.assertIn('cannot confirm UBI volume names', result.stdout)
                    if mode == 'provision-occupied':
                        self.assertIn('provisioning volume slot', result.stdout)
                        self.assertEqual((self.root / 'dev/ubi0_127').read_bytes(), b'keep')

    def test_fit_upgrade_waits_for_ubiblock_before_replacing_volume(self):
        image = b'\xd0\x0d\xfe\xedfixture'
        for board, recovery, busy, attempts, written in (
            ('gemtek,w1700k-ubi', True, 0, 1, True),
            ('gemtek,w1700k-ubi', True, 2, 3, True),
            ('gemtek,w1700k-ubi', False, 2, 3, True),
            ('gemtek,w1700k-ubi', True, 6, 6, False),
            ('other,board', False, 2, 1, False),
        ):
            with self.subTest(board=board, recovery=recovery, busy=busy):
                self.real_upgrade_helpers()
                # Each simulated upgrade may create rootfs_data for the next case.
                shutil.rmtree(self.root / 'sys/class/ubi/ubi0_5', ignore_errors=True)
                self.patch_native_nand()
                if recovery:
                    self.load_recovery()
                    self.put('sys/class/ubi/ubi0/volumes_count', '5\n')
                    self.put('sys/class/ubi/ubi0_4/reserved_ebs', '1\n')
                else:
                    (self.root / 'lib/upgrade/zz-recovery.sh').unlink(missing_ok=True)
                self.put('tmp/sysinfo/board_name', board)
                self.put('tmp/firmware.bin', image)
                self.put('sys/firmware/devicetree/base/chosen/rootdisk', b'\0\0\0\x01')
                self.put('sys/class/mtd/mtd2/of_node/volumes/fit/phandle', b'\0\0\0\x01')
                self.put('sys/class/mtd/mtd2/of_node/volumes/fit/volname', 'fit\n')
                for n, name in enumerate(('ubootenv', 'ubootenv2', 'factory', 'recovery', 'fit')):
                    self.put(f'sys/class/ubi/ubi0_{n}/name', name + '\n')
                self.put('dev/ubi0_4', 'old FIT')
                self.put('dev/ubiblock0_4', '')
                self.put('dev/fit0', '')
                self.put('tmp/busy', str(busy) + '\n')
                self.put('calls', '')
                self.stub('fitblk', 'echo "fitblk $*" >> /calls\n: > /tmp/released\n')
                self.stub('fit_check_sign', 'test "$2" = /tmp/firmware.bin\n')
                self.stub('umount', 'exit 1\n')
                self.stub('ubiblock', '''echo "ubiblock $*" >> /calls
[ "$*" = '-r /dev/ubi0_4' ] && [ -f /tmp/released ] || exit 1
read remaining < /tmp/busy
if [ "$remaining" -gt 0 ]; then
  echo "$((remaining - 1))" > /tmp/busy
  exit 1
fi
rm /dev/ubiblock0_4
''')
                (self.root / 'tmp/released').unlink(missing_ok=True)
                ls = self.root / 'bin/ls'
                if not ls.is_symlink():
                    ls.symlink_to('busybox')
                result = self.run_ash('''. /lib/functions.sh; include /lib/upgrade
sleep() { /bin/sleep "$@"; }
fit_do_upgrade /tmp/firmware.bin''')
                calls = self.calls.splitlines()
                self.assertEqual(calls.count('fitblk /dev/fit0'), 1, result.stdout)
                self.assertEqual(calls.count('ubiblock -r /dev/ubi0_4'), attempts, result.stdout)
                self.assertEqual(calls.count('sleep 1'), attempts - 1)
                self.assertNotIn('ubiformat', self.calls)
                self.assertEqual((self.root / 'dev/ubi0_4').read_bytes(), image if written else b'old FIT')
                mutations = [i for i, call in enumerate(calls) if call.startswith(('ubirmvol ', 'ubiupdatevol '))]
                if written:
                    self.assertIn('sysupgrade successful', result.stdout)
                    self.assertTrue(mutations)
                    self.assertGreater(mutations[0], max(i for i, call in enumerate(calls) if call.startswith('ubiblock ')))
                else:
                    self.assertIn('cannot remove ubiblock0_4', result.stdout)
                    self.assertFalse(mutations)

    def run_installer(self, answer="yes\n", preinit=False):
        script = ". /preinit; echo NORMAL_BOOT" if preinit else "/installer/install.sh"
        return self.run_ash(script, answer)

    def run_ash(self, script, answer=""):
        def isolate():
            os.chroot(self.root)
            os.chdir("/")
        p = subprocess.run(["/bin/ash", "-c", script], preexec_fn=isolate,
                           env={"PATH":"/bin", "LC_ALL":"C"}, input=answer,
                           text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        calls = self.root / "calls"
        self.calls = calls.read_text() if calls.exists() else ""
        return p

    def assert_payload_rejected(self):
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("stage=verify payload", p.stdout)
        self.assertEqual(self.calls, "", p.stdout)
        self.assertFalse((self.root / FACTORY_BLOB).exists())

    def test_installer_requires_ubi_tools_before_confirmation(self):
        for cmd in ('ubidetach', 'ubiformat', 'ubiattach', 'ubimkvol', 'ubiupdatevol', 'mknod',
                    'sync', 'basename', 'wc', 'fw_printenv'):
            with self.subTest(cmd=cmd):
                path = self.root / 'bin' / cmd
                saved = path.rename(self.root / 'disabled')
                self.put('calls', '')
                try:
                    result = self.run_installer()
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(f'Missing required tool: {cmd}', result.stdout)
                    self.assertNotIn('Initialize/reinstall', result.stdout)
                    self.assertEqual(self.calls, '')
                finally:
                    saved.replace(path)
        self.put('calls', '')
        self.mapped_fit()
        fitblk = self.root / 'bin/fitblk'
        fitblk.chmod(0o644)
        for missing in (False, True):
            if missing:
                fitblk.unlink()
            result = self.run_installer()
            self.assertIn('Missing required tool: fitblk', result.stdout)
            self.assertNotIn('Initialize/reinstall', result.stdout)
            self.assertEqual(self.calls, '')

    def test_cmp_capability_is_proved_before_any_ubi_mutation(self):
        for body in ('[ "$1" != -n ] || exit 2\nexec /bin/busybox cmp "$@"\n',
                     'shift 2\nexec /bin/busybox cmp "$@"\n', 'exit 0\n'):
            with self.subTest(body=body):
                self.stub('cmp', body)
                self.put('calls', '')
                result = self.run_installer()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('stage=verify readback tool', result.stdout)
                self.assertIn('cmp -n capability check failed', result.stdout)
                self.assertEqual(self.calls, '', result.stdout)
                self.assertEqual(list((self.root / 'tmp').iterdir()), [])
                self.assertFalse((self.root / FACTORY_BLOB).exists())
        (self.root / 'bin/cmp').unlink()
        (self.root / 'bin/cmp').symlink_to('busybox')
        result = self.run_installer('no\n')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn('User aborted', result.stdout)
        self.assertEqual(self.calls, '')
        self.assertEqual(list((self.root / 'tmp').iterdir()), [])

    def test_dsd_requires_key_separator_and_preserves_embedded_equals(self):
        raw = (self.root / 'dev/mtd0').read_bytes()
        for key in (b'fan_id', b'serial_number'):
            with self.subTest(key=key):
                self.put('dev/mtd0', raw.replace(key + b'=', key + b'\n', 1))
                self.put('calls', '')
                result = self.run_installer()
                self.assertEqual(self.calls, '')
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(f'{key.decode()} missing', result.stdout)

        self.put('dev/mtd0', raw.replace(b'FAN', b'F=N').replace(b'SERIAL', b'SE=I=L'))
        result = self.run_installer()
        self.assertIn('Install complete', result.stdout)
        factory = (self.root / 'dev/ubi0_2').read_bytes()
        self.assertEqual(factory[0x7000:0x7003], b'F=N')
        self.assertEqual(factory[0x8000:0x8006], b'SE=I=L')

    def test_dsd_rejects_conflicts_but_accepts_repeated_values(self):
        raw = (self.root / 'dev/mtd0').read_bytes()
        mac = b'wan_mac=02:11:22:33:44:55\n'
        other = b'wan_mac=02:11:22:33:44:77\n'

        def records(fields):
            data = bytearray(raw)
            data[0x400000:0x400100] = (fields + raw[0x400000 + len(mac):0x400100])[:256]
            return data

        for fields in (mac + other, other + mac, mac + b'fan_id=OTHER\n',
                       mac + b'serial_number=001\nserial_number=1\n'):
            with self.subTest(fields=fields):
                self.put('dev/mtd0', records(fields))
                self.put('calls', '')
                result = self.run_installer()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('Conflicting DSD', result.stdout)
                self.assertEqual(self.calls, '')
        self.put('dev/mtd0', records(mac * 2))
        self.assertIn('Install complete', self.run_installer().stdout)

    def test_invalid_factory_mac_stops_before_ubi_mutation(self):
        raw = (self.root / "dev/mtd0").read_bytes()
        for key, original in (("wan", b"02:11:22:33:44:55"), ("lan", b"02:11:22:33:44:66")):
            for invalid in (b"00:00:00:00:00:00", b"01:00:5E:00:00:01", b"FF:FF:FF:FF:FF:FF"):
                with self.subTest(key=key, invalid=invalid):
                    self.put("dev/mtd0", raw.replace(original, invalid, 1))
                    self.put("calls", "")
                    result = self.run_installer()
                    self.assertIn(f"{key}_mac invalid", result.stdout)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertEqual(self.calls, "", result.stdout)
                    self.assertFalse((self.root / FACTORY_BLOB).exists())

    def test_missing_payload_manifest_stops_before_erase(self):
        (self.root / "installer/payload.sha256").unlink()
        self.assert_payload_rejected()

    def test_bad_payload_manifests_stop_before_erase(self):
        first = self.manifest.splitlines()[0]
        for manifest in ('', first + '\n', self.manifest + first + '\n',
                         self.manifest.replace(first[:64], '0' * 63, 1),
                         self.manifest.replace(first[:64], 'z' * 64, 1),
                         self.manifest + 'garbage\n'):
            with self.subTest(manifest=manifest):
                self.put("installer/payload.sha256", manifest)
                self.assert_payload_rejected()

    def test_missing_corrupt_or_truncated_payloads_stop_before_erase(self):
        for image in sorted((self.root / "installer").glob("*.itb")):
            original = image.read_bytes()
            for damage in ('missing', 'corrupt', 'truncated'):
                with self.subTest(image=image.name, damage=damage):
                    if damage == 'missing':
                        image.unlink()
                    elif damage == 'corrupt':
                        image.write_bytes(b'X' + original[1:])
                    else:
                        image.write_bytes(original[:-1])
                    self.assert_payload_rejected()
                    image.write_bytes(original)

    def test_digest_tool_failures_stop_before_erase(self):
        for tool in ('sha256sum', 'awk'):
            with self.subTest(tool=tool):
                # Plausible stdout must not hide the producer's nonzero exit.
                self.stub(tool, 'echo "' + self.manifest.splitlines()[0] + '"\nexit 8\n')
                self.assert_payload_rejected()
                (self.root / 'bin' / tool).unlink()
                (self.root / 'bin' / tool).symlink_to('busybox')

    def test_empty_payload_stops_before_erase(self):
        self.put(f"installer/{SYSTEM}-airoha-an7581-gemtek_w1700k-ubi-initramfs-recovery.itb", b"")
        p = self.run_installer()
        self.assertNotIn("ubiformat", self.calls, p.stdout)
        self.assertIn("Empty required file", p.stdout)

    def test_cancel_and_eof_never_write(self):
        self.stub("ubinfo", "exit 0\n")
        for answer in ["no\n", "", "yes"]:
            with self.subTest(answer=answer):
                p = self.run_installer(answer)
                self.assertEqual(p.returncode, 0, p.stdout)
                self.assertIn("User aborted", p.stdout)
                self.assertEqual(self.calls, "")
                self.assertFalse((self.root / FACTORY_BLOB).exists())

    def test_reboot_failure_stage(self):
        self.stub("reboot", "exit 9\n")
        p = self.run_installer()
        self.assertEqual(p.returncode, 9)
        self.assertIn("stage=reboot", p.stdout)

    def test_dynamic_volume_padding_is_ignored(self):
        # Padding is valid, but copying each volume into tmpfs is not needed.
        raw = (self.root / 'dev/mtd0').read_bytes()
        self.put('dev/mtd0', raw.replace(b'02:11:22:33:44:55', b'02:aB:Cd:Ef:00:55'))
        self.stub("head", "exit 77\n")
        self.stub("ubiupdatevol", 'if [ "$2" = -s ]; then cat > "$1"; else cp "$2" "$1"; fi\n'
                                  'printf "\\377\\377" >> "$1"\n')
        p = self.run_installer()
        self.assertIn("Install complete", p.stdout)
        self.assertNotIn("readback failed", p.stdout)
        self.assertFalse((self.root / 'tmp/factory-build/readback.bin').exists())
        factory = (self.root / FACTORY_BLOB).read_bytes()
        self.assertFalse((self.root / 'installer/factory.bin').exists())
        self.assertEqual(len(factory), 0x10000)
        expected = bytearray(0x10000)
        expected[:0x1e00] = b"\x90\x79" + b"E" * (0x1e00 - 2)
        expected[0x5000:0x5006] = bytes.fromhex('02abcdef0055')
        expected[0x6000:0x6006] = bytes.fromhex('021122334466')
        expected[0x7000:0x7003] = b'FAN'
        expected[0x8000:0x8006] = b'SERIAL'
        self.assertEqual(factory, expected)
        self.assertEqual((self.root / 'dev/ubi0_2').read_bytes(), factory + b'\xff\xff')

    def test_hex_conversion_failure_stops_before_erase(self):
        self.stub("sed", "exit 8\n")
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertNotIn("ubiformat", self.calls, p.stdout)
        self.assertIn("stage=read factory data", p.stdout)

    def test_string_conversion_failure_stops_before_erase(self):
        self.stub("hexdump", '''case " $* " in
  *" -n "*|*" -s "*) exec /bin/busybox hexdump "$@";;
  *) exit 8;;
esac
''')
        p = self.run_installer()
        self.assertEqual(p.returncode, 8, p.stdout)
        self.assertNotIn("ubiformat", self.calls, p.stdout)
        self.assertIn("stage=read factory data", p.stdout)

    def test_short_factory_conversion_stops_before_erase(self):
        for tool, body in (('hexdump', '''case " $* " in
  *" -n "*|*" -s "*) exec /bin/busybox hexdump "$@";;
esac
head -c 2 | /bin/busybox hexdump "$@"'''),
                           ('sed', '''case "$1" in
  *'s/://g'*) /bin/busybox sed "$@" | head -c 10;;
  *) exec /bin/busybox sed "$@";;
esac''')):
            with self.subTest(tool=tool):
                self.put('calls', '')
                self.stub(tool, body)
                result = self.run_installer()
                (self.root / 'bin' / tool).unlink()
                (self.root / 'bin' / tool).symlink_to('busybox')
                self.assertIn('stage=read factory data', result.stdout)
                self.assertIn('Factory field length', result.stdout)
                self.assertEqual(self.calls, '')

    def test_installer_interruption_after_partial_recovery_write_does_not_retry(self):
        self.patch_native_nand()
        vendor = (self.root / 'dev/mtd0').read_bytes()
        self.stub('ubiupdatevol', '''echo "ubiupdatevol $1" >> /calls
if [ "$1" = /dev/ubi0_3 ]; then
  head -c 5 "$2" > "$1" || exit 1
  kill -TERM "$PPID"
  exit 0
fi
cp "$2" "$1"
''')
        result = self.run_installer()
        self.assertIn('stage=write recovery exit=143', result.stdout)
        self.assertEqual((self.root / 'dev/ubi0_3').stat().st_size, 5)
        self.assertEqual(self.calls.count('ubiformat '), 1)
        self.assertNotIn('-N fit', self.calls)
        self.assertNotIn('reboot', self.calls)
        self.assertEqual((self.root / 'dev/mtd0').read_bytes(), vendor)
        self.put('calls', '')
        self.assertIn('User aborted', self.run_installer('').stdout)
        self.assertEqual(self.calls, '')

    def test_factory_read_io_failure_reports_backup_conditionally(self):
        for offset, what in ((0x405000, 'EEPROM data'), (0x400000, 'DSD data')):
            with self.subTest(what=what):
                self.stub("dd", f'''case " $* " in
  *" if=/dev/mtd0 "*" skip={offset} "*) exit 7;;
esac
exec /bin/busybox dd "$@"
''')
                p = self.run_installer()
                self.assertEqual(p.returncode, 7, p.stdout)
                self.assertIn("stage=read factory data exit=7", p.stdout)
                self.assertIn(f"{what} read failed at /dev/mtd0 offset 0x{offset:08x}", p.stdout)
                self.assertNotIn("factory partition not found", p.stdout)
                self.assertEqual(self.calls, '', p.stdout)
                self.assertIn("If calibration data is damaged", p.stdout)
                self.assertIn("original backup from this device", p.stdout)
                self.assertNotIn("Factory data could not be validated.", p.stdout)

    def test_factory_ecc_snapshot_rejects_unreadable_or_malformed_counter(self):
        self.stub('hexdump', 'echo probe >> /vendor-reads\nexec /bin/busybox hexdump "$@"\n')
        for when in ('before', 'after'):
            for value in (None, '', '-1\n', ' 4\n', '04\n', '4', '4\n\n', '4\n5\n', '4\0\n'):
                with self.subTest(when=when, value=value):
                    self.put('calls', '')
                    self.put('vendor-reads', '')
                    (self.root / FACTORY_BLOB).unlink(missing_ok=True)
                    self.put(VENDOR_ECC, '4\n')
                    if when == 'before':
                        if value is None:
                            (self.root / VENDOR_ECC).unlink()
                        else:
                            self.put(VENDOR_ECC, value)
                    if value is not None:
                        self.put('next-ecc', value)
                    corrupt = f'rm /{VENDOR_ECC}' if value is None else f'cp /next-ecc /{VENDOR_ECC}'
                    self.stub('dd', f'''if [ "$1" = if=/dev/mtd0 ] && [ "$2" = of=/tmp/factory-build/dsd.bin ]; then
  /bin/busybox dd "$@" || exit $?
  {corrupt if when == 'after' else ':'}
  exit 0
fi
exec /bin/busybox dd "$@"
''')
                    result = self.run_installer()
                    counter = self.root / VENDOR_ECC
                    self.assertEqual(counter.read_text() if counter.exists() else None, value, result.stdout)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn('stage=read factory data', result.stdout)
                    self.assertIn('mtd0/ecc_failures', result.stdout)
                    self.assertEqual(self.calls, '', result.stdout)
                    self.assertFalse((self.root / FACTORY_BLOB).exists())
                    self.assertEqual((self.root / 'vendor-reads').read_text(), 'probe\n' if when == 'after' else '')

    def test_factory_ecc_changes_stop_even_when_vendor_reads_succeed(self):
        for read, count in (('probe', 5), ('eeprom', 5), ('dsd', 5), ('dsd', 0)):
            with self.subTest(read=read, count=count):
                self.put(VENDOR_ECC, '4\n')
                self.put('calls', '')
                (self.root / FACTORY_BLOB).unlink(missing_ok=True)
                self.stub('hexdump', f'''/bin/busybox hexdump "$@" || exit $?
if [ "{read}" = probe ] && [ "$2" = -s ]; then echo {count} > /{VENDOR_ECC}; fi
''')
                self.stub('dd', f'''/bin/busybox dd "$@" || exit $?
case " {read} $* " in
  *" eeprom if=/dev/mtd0 "*" skip={0x405000} "*|*" dsd if=/dev/mtd0 "*" skip={0x400000} "*)
    echo {count} > /{VENDOR_ECC};;
esac
''')
                result = self.run_installer()
                self.assertEqual((self.root / VENDOR_ECC).read_text(), f'{count}\n', result.stdout)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('stage=read factory data', result.stdout)
                self.assertIn('mtd0/ecc_failures changed', result.stdout)
                self.assertIn('original backup from this device', result.stdout)
                self.assertEqual(self.calls, '', result.stdout)
                self.assertFalse((self.root / FACTORY_BLOB).exists())

    def test_probe_io_error_is_not_a_magic_miss_and_does_not_skip(self):
        with (self.root / "dev/mtd0").open("r+b") as f:
            f.seek(0x405000)
            f.write(b"XX")
            f.seek(0x425000)
            f.write(b"\x90\x79" + b"E" * (0x1e00 - 2))
        self.stub("hexdump", '''if [ "$1" = -v ] && [ "$2" = -s ] && [ "$8" = /dev/mtd0 ]; then
  echo "$3" >> /probes
  if [ "$3" = 4214784 ]; then
    case "$(cat /probe_fault)" in
      io) exit 7;;
      short) printf '90'; exit 0;;
    esac
  fi
fi
exec /bin/busybox hexdump "$@"
''')
        probes = self.root / 'probes'
        for fault, status in (('io', 7), ('short', 1)):
            with self.subTest(fault=fault):
                self.put('probe_fault', fault)
                self.put('probes', '')
                failed = self.run_installer()
                self.assertEqual(failed.returncode, status, failed.stdout)
                self.assertEqual(probes.read_text().splitlines(), [str(0x405000)])
                self.assertEqual(self.calls, '', failed.stdout)
                self.assertFalse((self.root / FACTORY_BLOB).exists())
                self.assertIn('EEPROM probe read failed at /dev/mtd0 offset 0x00405000', failed.stdout)
                self.assertNotIn('factory partition not found', failed.stdout)
        self.put('probe_fault', '')
        self.put('probes', '')
        control = self.run_installer()
        self.assertEqual(probes.read_text().splitlines(), [str(0x405000), str(0x425000)])
        self.assertIn('found factory partition at offset 00425000', control.stdout)
        self.assertIn('Install complete', control.stdout)
        self.assertIn('ubiformat /dev/mtd2 -y', self.calls)
        factory = (self.root / FACTORY_BLOB).read_bytes()
        self.assertEqual(factory[:0x1e00], b"\x90\x79" + b"E" * (0x1e00 - 2))

    def test_bad_magic_never_erases(self):
        with (self.root / "dev/mtd0").open("r+b") as f:
            f.seek(0x405000)
            f.write(b"XX")
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.calls, '', p.stdout)
        self.assertIn("factory partition not found", p.stdout)
        self.assertNotIn("read failed at", p.stdout)
        self.assertIn("original backup from this device", p.stdout)

    def test_reboot_return_is_not_success(self):
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Sync complete", p.stdout)
        self.assertIn("reboot returned", p.stdout)
        self.assertIn("Install complete", p.stdout)

    def test_preinit_cancel_shell_exit_does_not_retry(self):
        self.stub("ubinfo", "echo prompt >> /calls\nexit 0\n")
        self.put("bin/sh", '''#!/bin/busybox sh
if [ "$1" = -i ]; then
  if [ -f /shell_seen ]; then kill -TERM "$PPID"; else
    printf seen > /shell_seen
  fi
  exit 0
fi
exec /bin/busybox sh "$@"
''', 0o755)
        p = self.run_installer("no\n", preinit=True)
        self.assertIn("Installer stopped (exit 0)", p.stdout)
        self.assertIn("Still stopped", p.stdout)
        self.assertNotIn("NORMAL_BOOT", p.stdout)
        self.assertEqual(self.calls.count("prompt"), 1)
        self.assertNotIn("ubiformat", self.calls)

    def test_preinit_failure_does_not_boot_normally(self):
        self.put("installer/install.sh", "#!/bin/sh\nexit 7\n", 0o755)
        self.stub("sh", '''if [ "$1" = -i ]; then
  echo DIAGNOSTIC_SHELL
  kill -TERM "$PPID"
  exit 0
fi
exec /bin/busybox sh "$@"
''')
        # Avoid recursive shebang in this one interpreter wrapper.
        p = self.root / "bin/sh"
        p.write_text(p.read_text().replace("#!/bin/sh", "#!/bin/busybox sh", 1))
        p = self.run_installer(preinit=True)
        self.assertIn("Installer stopped (exit 7)", p.stdout)
        self.assertIn("DIAGNOSTIC_SHELL", p.stdout)
        self.assertNotIn("NORMAL_BOOT", p.stdout)

    def test_erase_size_is_bounded_before_shell_arithmetic(self):
        path = 'sys/class/mtd/mtd0/erasesize'
        for value in (None, '', 'invalid', '0', '010', '9999999',
                      '9223372036854775807', '6148914691236517205', '9' * 100):
            with self.subTest(value=value):
                self.put('calls', '')
                (self.root / FACTORY_BLOB).unlink(missing_ok=True)
                if value is None:
                    (self.root / path).unlink()
                else:
                    self.put(path, value + '\n')
                result = self.run_installer()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn('Invalid erase size', result.stdout)
                self.assertIn('stage=read factory data', result.stdout)
                self.assertEqual(self.calls, '', result.stdout)
                self.assertFalse((self.root / FACTORY_BLOB).exists())
        self.put(path, '131072\n')
        for _ in range(2):
            self.put('calls', '')
            result = self.run_installer()
            self.assertIn('Sync complete', result.stdout)
            self.assertIn('reboot returned', result.stdout)
            self.assertIn('ubiformat /dev/mtd2 -y', self.calls)

    def test_erase_geometry_bounds(self):
        self.put("sys/class/mtd/mtd0/erasesize", str(0x200000))
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("EEPROM search exceeds vendor", p.stdout)
        self.assertNotIn("ubiformat", self.calls)

    def test_dsd_short_read(self):
        # Retain EEPROM at the usual offset but expose an input ending one
        # byte early solely for the DSD dd, which must not pad the short read.
        raw = (self.root / 'dev/mtd0').read_bytes()
        self.put('dev/short-dsd', raw[:0x401000 - 1])
        self.stub("dd", '''case " $* " in
  *" of=/tmp/factory-build/dsd.bin "*) shift; set -- if=/dev/short-dsd "$@";;
esac
exec /bin/busybox dd "$@"
''')
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("DSD length", p.stdout)
        self.assertEqual((self.root / 'tmp/factory-build/dsd.bin').read_bytes(), raw[0x400000:0x401000 - 1])
        self.assertEqual(self.calls, '', p.stdout)

    def test_short_factory_blob_stops_before_ubi_mutation(self):
        # A short final block can make dd exit successfully, even with fullblock.
        self.put('dev/zero', bytes(65535))
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('Factory blob length must be 65536 bytes', result.stdout)
        self.assertEqual(self.calls, '', result.stdout)
        self.assertEqual((self.root / FACTORY_BLOB).stat().st_size, 65535)

    def test_short_factory_inputs_stop_before_ubi_mutation(self):
        for name, diagnostic in (('eeprom', 'EEPROM copy mismatch'), ('field', 'Factory field mismatch')):
            with self.subTest(name=name):
                self.stub('dd', f'''if [ "$1" = if=/tmp/factory-build/{name}.bin ]; then
  head -c 2 "${{1#if=}}" > /tmp/short && cat /tmp/short > "${{1#if=}}" || exit 9
fi
exec /bin/busybox dd "$@"
''')
                result = self.run_installer()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(diagnostic, result.stdout)
                self.assertEqual(self.calls, '', result.stdout)

    def test_vendor_reads_are_byte_exact_and_take_one_bounded_block_each(self):
        raw = bytearray((self.root / 'dev/mtd0').read_bytes())
        pattern = bytes(range(256)) * 48
        raw[0x405002:0x406e00] = pattern[:0x1e00 - 2]
        raw[0x400100:0x401000] = pattern[:0xf00]
        self.put('dev/mtd0', raw)
        self.stub('dd', '''case " $* " in
  *" if=/dev/mtd0 "*) printf '%s\\n' "$*" >> /vendor-reads;;
esac
case "$1:$2" in
  if=/dev/zero:of=/tmp/factory-build/factory.bin|if=/tmp/factory-build/eeprom.bin:of=/tmp/factory-build/factory.bin)
    printf '%s\\n' "$*" >> /bulk-writes;;
esac
exec /bin/busybox dd "$@"
''')
        p = self.run_installer()
        self.assertIn('Install complete', p.stdout)
        self.assertEqual((self.root / 'tmp/factory-build/eeprom.bin').read_bytes(), raw[0x405000:0x406e00])
        self.assertEqual((self.root / 'tmp/factory-build/dsd.bin').read_bytes(), raw[0x400000:0x401000])
        self.assertEqual((self.root / 'dev/ubi0_2').read_bytes()[:0x1e00], raw[0x405000:0x406e00])
        reads = [dict(token.split('=', 1) for token in line.split())
                 for line in (self.root / 'vendor-reads').read_text().splitlines()]
        self.assertEqual(reads, [dict(iflag='skip_bytes,fullblock', bs='7680', skip=str(0x405000),
                                     count='1', **{'if': '/dev/mtd0', 'of': '/tmp/factory-build/eeprom.bin'}),
                                 dict(iflag='skip_bytes,fullblock', bs='4096', skip=str(0x400000),
                                     count='1', **{'if': '/dev/mtd0', 'of': '/tmp/factory-build/dsd.bin'})])
        bulk = [dict(token.split('=', 1) for token in line.split())
                for line in (self.root / 'bulk-writes').read_text().splitlines()]
        self.assertEqual([(row['bs'], row['count'], row['iflag']) for row in bulk],
                         [('65536', '1', 'fullblock'), ('7680', '1', 'fullblock')])
        self.assertEqual((self.root / 'dev/ubi0_2').stat().st_size, 65536)

    def test_factory_workspace_failure_stops_before_ubi(self):
        self.put('tmp/factory-build', b'not a directory')
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('Cannot prepare factory workspace', result.stdout)
        self.assertEqual(self.calls, '')

    def test_wrong_layout_stops_before_raw_read(self):
        self.put("sys/class/mtd/mtd2/name", "firmware\n")
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("Unsupported MTD layout", p.stdout)
        self.assertNotIn("ubiformat", self.calls)

    def test_unsupported_ubi_geometry_stops_before_confirmation(self):
        # An incompatible NAND can expose the same partition names and offsets.
        # Keep payloads valid and use the real BusyBox shell with inert devices.
        base = {'erasesize': '131072', 'writesize': '2048'}
        for sizes in ({'erasesize': '262144', 'writesize': '4096'},
                      {'erasesize': '262144'}, {'writesize': '4096'},
                      {'writesize': None}, {'erasesize': 'unknown'}):
            with self.subTest(sizes=sizes):
                for name, value in (base | sizes).items():
                    path = f'sys/class/mtd/mtd2/{name}'
                    if value is None:
                        (self.root / path).unlink()
                    else:
                        self.put(path, value + '\n')
                self.put('calls', '')
                p = self.run_installer('no\n')
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn('Unsupported UBI NAND geometry', p.stdout)
                self.assertIn('stage=validate layout', p.stdout)
                self.assertNotIn('Initialize/reinstall', p.stdout)
                self.assertFalse((self.root / 'tmp/factory-build').exists())
                self.assertEqual(self.calls, '')
        for name, value in base.items():
            self.put(f'sys/class/mtd/mtd2/{name}', value + '\n')
        p = self.run_installer('no\n')
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn('Initialize/reinstall', p.stdout)
        self.assertEqual(self.calls, '')

    def test_mtd_numeric_fields_must_be_valid(self):
        for field, value in [("size", ""), ("offset", "invalid")]:
            with self.subTest(field=field):
                self.put("sys/class/mtd/mtd2/size", str(0x1b700000) + "\n")
                self.put("sys/class/mtd/mtd2/offset", str(0x700000) + "\n")
                self.put("calls", "")
                self.put(f"sys/class/mtd/mtd2/{field}", value + "\n")
                p = self.run_installer()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn("Unsupported MTD layout", p.stdout)
                self.assertNotIn("ubiformat", self.calls)

    def test_overflowing_mtd_numbers_never_erase(self):
        for field in ["size", "offset"]:
            with self.subTest(field=field):
                self.put("sys/class/mtd/mtd2/size", str(0x1b700000) + "\n")
                self.put("sys/class/mtd/mtd2/offset", str(0x700000) + "\n")
                self.put("calls", "")
                self.put(f"sys/class/mtd/mtd2/{field}", "9" * 100 + "\n")
                p = self.run_installer()
                self.assertNotIn("ubiformat", self.calls, p.stdout)
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn("Unsupported MTD layout: mtd2", p.stdout)

    def test_recovery_readback(self):
        for damage, command in (
            ('mismatch', 'printf X | dd of="$1" bs=1 conv=notrunc'),
            ('short', 'head -c $(($(wc -c < "$2") - 1)) "$2" > "$1"'),
            ('io', 'rm "$1" && mkdir "$1"'),  # cmp can open it, but read() fails.
        ):
            with self.subTest(damage=damage):
                volume = self.root / 'dev/ubi0_3'
                if volume.is_dir():
                    volume.rmdir()
                self.put('dev/ubi0_3', b'')
                self.put('calls', '')
                self.stub('ubiupdatevol', f'''echo "ubiupdatevol $1" >> /calls
cp "$2" "$1" || exit $?
[ "$1" = /dev/ubi0_3 ] || exit 0
{command}
''')
                p = self.run_installer()
                self.assertNotEqual(p.returncode, 0, p.stdout)
                self.assertIn('UBI readback failed: /dev/ubi0_3', p.stdout)
                self.assertRegex(p.stdout, {'mismatch': 'differ', 'short': 'EOF',
                                             'io': 'I/O error|Is a directory'}[damage])
                self.assertIn('stage=write recovery', p.stdout)
                self.assertIn('ubiupdatevol /dev/ubi0_3', self.calls)
                self.assertNotIn('Stage: write fit', p.stdout)
                self.assertNotIn('reboot', self.calls)

    def test_fit_readback_uses_discovered_volume(self):
        with (self.root / 'lib/upgrade/nand.sh').open('a') as nand:
            nand.write('\nnand_upgrade_fit() { printf bad > /dev/ubi0_7; }\nnand_find_volume() { echo ubi0_7; }\n')
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("UBI readback failed: /dev/ubi0_7", p.stdout)

    def test_corrupt_readback_stops(self):
        self.stub("ubiupdatevol", 'echo update >> /calls\nprintf bad > "$1"\n')
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("UBI readback failed: /dev/ubi0_2", p.stdout)
        self.assertNotIn('Stage: write fit', p.stdout)

    def test_write_failure_reports_stage(self):
        self.stub("ubiupdatevol", 'exit 7\n')
        p = self.run_installer()
        self.assertEqual(p.returncode, 7)
        self.assertIn("stage=write factory", p.stdout)
        self.assertNotIn('Stage: write fit', p.stdout)
        self.assertNotIn("Install complete", p.stdout)

    def test_valid_magic_reaches_write(self):
        p = self.run_installer()
        self.assertIn("ubiupdatevol", self.calls, p.stdout)
        self.assertIn("sleep 5", self.calls, p.stdout)
        self.assertIn("reboot returned", p.stdout)

    def test_short_eeprom_stops_before_erase(self):
        raw = (self.root / 'dev/mtd0').read_bytes()
        with (self.root / "dev/mtd0").open("r+b") as f:
            f.truncate(0x406e00 - 1)
        p = self.run_installer()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("EEPROM length", p.stdout)
        self.assertEqual((self.root / 'tmp/factory-build/eeprom.bin').read_bytes(), raw[0x405000:0x406e00 - 1])
        self.assertEqual(self.calls, '', p.stdout)


if __name__ == "__main__":
    unittest.main()
