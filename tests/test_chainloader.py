"""Replay the W1700K U-Boot board patches; no compiler, devices or network."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PROFILE = Path(__file__).resolve().parents[1] / 'user/default'
PATCHES = Path('package/boot/uboot-airoha/patches')
NATIVE = '999-airoha-add-gemtek-w1700k.patch'
LOCAL = '999-w1700k-recovery.patch'
RECOVERY = 'immortalwrt-airoha-an7581-gemtek_w1700k-ubi-initramfs-recovery.itb'
PROD = '0x81800000'
RAM = '0x89000000'


def customize(work, profile):
    script = (profile / 'custom.sh').read_text()
    start = script.index('# End firewall4 patch refresh.')
    return subprocess.run(['bash', '-ec', script[start:]], cwd=work,
                          env=dict(os.environ, DK_PROFILE=str(profile)), capture_output=True, text=True)


class ChainloaderProfile(unittest.TestCase):
    def test_required_native_patch_and_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            profile = work / 'profile'
            shutil.copytree(PROFILE, profile)
            target = work / PATCHES / LOCAL
            result = customize(work, profile)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(target.is_file(), 'chainloader patch not installed')
            self.assertEqual(target.read_bytes(), (PROFILE / LOCAL).read_bytes())
            self.assertNotEqual(customize(work, profile).returncode, 0)
            target.unlink()
            for data in (b'', None):
                if data is None:
                    (profile / LOCAL).unlink()
                else:
                    (profile / LOCAL).write_bytes(data)
                result = customize(work, profile)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('W1700K chainloader', result.stderr)
                self.assertFalse(target.exists())


# Execute the reached env commands with only the U-Boot primitives substituted.
# A successful bootm never returns. Zero-byte reads can succeed without updating
# filesize, so seed a previous successful transfer even on the first attempt.
SHELL = r'''
run() { local name; for name; do eval "${!name}" || return 1; done; }
setenv() { printf -v "$1" %s "$2"; }
led() { echo "led $*"; }
sleep() { :; }
button() { [ "$1:$pressed" = reset:yes ]; }
load() {
    case "$1" in
        fail) return 1;;
        empty) :;;
        short) filesize=40;;
        *) filesize=20000;;
    esac
}
ubi() {
    echo "ubi $*"
    case "$*" in
        'part ubi') [ "$flash" != absent ];;
        'check recovery') [ "$recovery" != missing ];;
        'read 0x81800000 fit') load "$flash";;
        'read 0x89000000 recovery') load "$recovery";;
        *) exit 91;;
    esac
}
tftpboot() { echo "tftpboot $*"; load "$network"; }
itest() { [ "$2" = -ge ] && (( 16#$1 >= 16#$3 )); }
fdt() {
    case "$*" in
        'addr 0x89000000') :;;
        'header get fitsize totalsize') fitsize=10000;;
        *) exit 92;;
    esac
}
iminfo() { echo "iminfo $*"; [ "$1" != "$bad_hash" ]; }
bootm() { echo "bootm $*"; [ "$1" = "$returns#config-1" ] && return 1; exit 0; }
askenv() { echo "$*"; }
bootmenu() { echo "menu $1"; exit 0; }
if [ "$entry" = preboot ]; then
    eval "${preboot-}"
    echo "menu $bootdelay"
else
    eval "${!entry#*=}"
fi
'''


@unittest.skipUnless(os.environ.get('CHAINLOADER_SOURCE'), 'set CHAINLOADER_SOURCE to pristine ImmortalWrt core')
class ChainloaderSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        work = Path(tmp.name)
        patches = work / PATCHES
        patches.mkdir(parents=True)
        native = Path(os.environ['CHAINLOADER_SOURCE']) / PATCHES / NATIVE
        if hashlib.sha256(native.read_bytes()).hexdigest() != 'dc069f03930188a591583c8e40eea528a7c858971e7443088e44e07d9be54a2d':
            raise ValueError('review native W1700K board patch against ImmortalWrt 78eb1c4a')
        shutil.copyfile(native, patches / NATIVE)
        result = customize(work, PROFILE)
        if result.returncode:
            raise RuntimeError(result.stderr)
        for source in sorted(patches.iterdir()):
            subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', source],
                           cwd=work, check=True, stdout=subprocess.PIPE)
        cls.config = (work / 'configs/an7581_w1700k_defconfig').read_text().splitlines()
        cls.dts = (work / 'dts/upstream/src/arm64/airoha/an7581-w1700k-ubi.dts').read_text()
        cls.dtsi = (work / 'arch/arm/dts/an7581-w1700k-ubi-u-boot.dtsi').read_text()
        lines = (work / 'defenvs/an7581_w1700k_env').read_text().splitlines()
        cls.env = dict(line.split('=', 1) for line in lines)
        if len(cls.env) != len(lines):
            raise ValueError('duplicate environment key')

    def execute(self, entry, **faults):
        env = dict(self.env, PATH='/nonexistent', entry=entry, filesize='20000', **faults)
        result = subprocess.run(['/bin/bash', '-c', SHELL], env=env, text=True,
                                capture_output=True, timeout=3)
        self.assertEqual((result.returncode, result.stderr), (0, ''), result.stdout)
        return result.stdout.splitlines()

    def test_board_and_menu(self):
        for option in ('PINCTRL_AIROHA_AN7581', 'BUTTON', 'BUTTON_GPIO', 'USE_PREBOOT',
                       'CMD_ASKENV', 'AUTOBOOT_MENU_SHOW', 'CMD_BOOTMENU', 'HUSH_PARSER'):
            self.assertIn(f'CONFIG_{option}=y', self.config)
        self.assertIn('CONFIG_ENV_DEFAULT_ENV_TEXT_FILE="defenvs/an7581_w1700k_env"', self.config)
        self.assertRegex(self.dts, r'label = "reset";\s+gpios = <&en7581_pinctrl 0 GPIO_ACTIVE_LOW>')
        self.assertRegex(self.dtsi, r'&spi_nand\s*{\s*partitions\s*{\s*ubi@700000\s*{\s*read-only;')
        self.assertEqual(self.env['ipaddr'], '192.168.1.1')
        self.assertEqual(self.env['serverip'], '192.168.1.10')
        self.assertEqual(self.env['bootmenu_default'], '0')
        self.assertEqual(self.env['bootcmd'], 'run boot_ubi')
        self.assertEqual([self.env[f'bootmenu_{i}'].split('=')[0] for i in range(5)], [
            'Run default boot command.', 'Boot system via TFTP.', 'Boot recovery system from flash.',
            'Boot installer via TFTP.', 'Reboot.'])
        self.assertEqual(self.env['bootmenu_4'], 'Reboot.=reset')
        self.assertNotRegex('\n'.join(self.env.values()), r'\b(saveenv|erase|write|create|remove|format|env save|while)\b')

    def test_reset_skips_production_and_normal_preboot_shows_menu(self):
        self.assertEqual(self.execute('preboot')[-1], 'menu 3')
        self.assertEqual(self.execute('preboot', pressed='yes'), [
            'led status:red on', 'led status:red off', 'led status:blue on', 'ubi part ubi',
            'ubi check recovery', f'ubi read {RAM} recovery', f'iminfo {RAM}', f'bootm {RAM}#config-1'])
        trace = self.execute('preboot', pressed='yes', recovery='missing')
        self.assertEqual(trace[-1], 'menu -1')
        self.assertNotRegex(' '.join(trace), r'bootm|tftpboot| fit')

    def test_normal_and_fallback(self):
        normal = self.execute('bootmenu_0')
        self.assertIn(f'ubi read {PROD} fit', normal)
        self.assertEqual(normal[-2:], [f'iminfo {PROD}', f'bootm {PROD}#config-1'])
        for fault in (dict(flash='fail'), dict(flash='empty'), dict(bad_hash=PROD), dict(returns=PROD)):
            with self.subTest(fault=fault):
                trace = self.execute('bootmenu_0', **fault)
                self.assertIn(f'ubi read {PROD} fit', trace)
                self.assertEqual(trace[-1], 'menu -1')
                self.assertNotRegex(' '.join(trace), r'recovery|tftpboot|0x89000000')
                self.assertEqual(f'bootm {PROD}#config-1' in trace, 'returns' in fault)
                confirmed = self.execute('bootmenu_0', pressed='yes', **fault)
                self.assertLess(confirmed.index(f'ubi read {PROD} fit'), confirmed.index(f'ubi read {RAM} recovery'))
                self.assertEqual(confirmed[-1], f'bootm {RAM}#config-1')
        for fault in (dict(flash='absent'), dict(flash='fail', recovery='fail')):
            trace = self.execute('bootmenu_0', pressed='yes', **fault)
            self.assertEqual(trace[-1], 'menu -1')
            self.assertNotRegex(' '.join(trace), 'bootm|tftpboot')

    def test_explicit_recovery_installer_and_stale_ram(self):
        for entry, filename in [('bootmenu_1', RECOVERY), ('bootmenu_2', None),
                                ('bootmenu_3', 'initramfs-installer.itb')]:
            with self.subTest(entry=entry):
                trace = self.execute(entry)
                self.assertEqual(trace[-2:], [f'iminfo {RAM}', f'bootm {RAM}#config-1'])
                self.assertEqual([x for x in trace if x.startswith('tftpboot')],
                                 [f'tftpboot {RAM} {filename}'] if filename else [])
                if not filename:
                    self.assertIn('ubi part ubi', trace)
                    self.assertIn(f'ubi read {RAM} recovery', trace)
                for bad in ('empty', 'short', 'fail', 'bad-hash'):
                    trace = self.execute(entry, recovery=bad, network=bad, bad_hash=RAM if bad == 'bad-hash' else '')
                    self.assertNotIn('bootm', ' '.join(trace))
                    self.assertEqual(trace[-1], 'menu -1')
                self.assertEqual(self.execute(entry, returns=RAM)[-1], 'menu -1')
