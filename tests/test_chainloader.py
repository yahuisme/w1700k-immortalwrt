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
LOCAL = ('999-w1700k-dram.patch', '999-w1700k-recovery.patch')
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
            result = customize(work, profile)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.rstrip().endswith('Custom commands completed'))
            for name in LOCAL:
                self.assertEqual((work / PATCHES / name).read_bytes(), (PROFILE / name).read_bytes())
            for name in LOCAL:
                for fault in ('conflict', 'empty', 'missing', 'linked'):
                    with self.subTest(name=name, fault=fault):
                        if (work / PATCHES).exists():
                            shutil.rmtree(work / PATCHES)
                        source = profile / name
                        if fault == 'conflict':
                            (work / PATCHES).mkdir()
                            (work / PATCHES / name).symlink_to('absent')
                        elif fault == 'empty':
                            source.write_bytes(b'')
                        else:
                            source.unlink()
                            if fault == 'linked':
                                source.symlink_to(PROFILE / name)
                        result = customize(work, profile)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn('W1700K chainloader patch: ' + name, result.stderr)
                        self.assertNotIn('Custom commands completed', result.stdout)
                        self.assertFalse((work / PATCHES / name).exists())
                        source.unlink(missing_ok=True)
                        shutil.copyfile(PROFILE / name, source)


# Execute the reached env commands with only the U-Boot primitives substituted.
# A successful bootm never returns. Zero-byte reads can succeed without updating
# filesize, so seed a previous successful transfer even on the first attempt.
SHELL = r'''
run() { local name; for name; do eval "${!name}" || return 1; done; }
setenv() { printf -v "$1" %s "$2"; }
led() { echo "led $*"; }
sleep() { echo "sleep $*"; }
button() { echo "button $*"; [ "$1:$pressed" = reset:yes ]; }
load() {
    case "$1" in
        fail|missing) return 1;;
        empty) :;;
        short) filesize=40;;
        *) filesize=20000;;
    esac
}
ubi() {
    echo "ubi $*"
    case "$*" in
        'part ubi') [ "$flash" != absent ];;
        'read 0x81800000 fit') load "$flash";;
        'read 0x89000000 recovery') load "$recovery";;
        *) exit 91;;
    esac
}
tftpboot() {
    echo "tftpboot $*"
    load "$network" || return 1
    # cmd/net.c calls bootm_maybe_autostart before returning to the script.
    if [ "$autostart" = yes ] && [ "$filesize" != 0 ]; then bootm "$1"; fi
}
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
pause() { echo pause; }
bootmenu() { echo 'recursive menu'; exit 0; }
if [ "$entry" = preboot ]; then
    eval "${preboot-}"
    echo "menu $bootdelay"
else
    # Model the opt-in C retry loop for one completed entry.
    if eval "${!entry#*=}" && [ "$bootmenu_repeat" = yes ]; then echo 'menu -1'; fi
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
        # U-Boot 2026.07 command excerpts touched by the profile patch.
        button = work / 'cmd/button.c'
        button.parent.mkdir()
        button.write_text('\tret = show_button_state(dev);\n\n\treturn !ret;\n}\n')
        menu = work / 'cmd/bootmenu.c'
        menu.write_text('static enum bootmenu_ret bootmenu_show(int uefi, int delay)\n'
                        '{\n\tint cmd_ret;\n\tint init = 0;\n\treturn ret;\n}\n\n#ifdef CONFIG_AUTOBOOT_MENU_SHOW\n')
        result = customize(work, PROFILE)
        if result.returncode:
            raise RuntimeError(result.stderr)
        for source in sorted(patches.iterdir()):
            subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', source],
                           cwd=work, check=True, stdout=subprocess.PIPE)
        cls.config = (work / 'configs/an7581_w1700k_defconfig').read_text().splitlines()
        cls.button = button.read_text()
        cls.menu = menu.read_text()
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

    def test_single_dram_bank(self):
        self.assertIn('reg = <0x0 0x80000000 0x0 0x80000000>;', self.dts)
        self.assertIn('linux,usable-memory-range = <0x0 0x80200000 0x0 0x7fe00000>;', self.dts)

    def test_board_and_menu(self):
        for option in ('PINCTRL_AIROHA_AN7581', 'BUTTON', 'BUTTON_GPIO', 'USE_PREBOOT',
                       'CMD_PAUSE', 'AUTOBOOT_MENU_SHOW', 'CMD_BOOTMENU', 'HUSH_PARSER'):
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
        window = ['led status:red on', 'sleep 3', 'led status:red off', 'button reset']
        self.assertEqual(self.execute('preboot'), window + ['menu 3'])
        self.assertEqual(self.execute('preboot', pressed='yes'), window + [
            'led status:blue on', 'ubi part ubi',
            f'ubi read {RAM} recovery', f'iminfo {RAM}', f'bootm {RAM}#config-1'])
        for fault in (dict(recovery='missing'), dict(recovery='empty'), dict(recovery='short'),
                      dict(flash='absent'), dict(bad_hash=RAM), dict(returns=RAM)):
            with self.subTest(fault=fault):
                trace = self.execute('preboot', pressed='yes', **fault)
                self.assertEqual(trace[-2:], ['led status:blue off', 'menu -1'])
                self.assertNotRegex(' '.join(trace), r'tftpboot| fit')
                self.assertEqual(f'bootm {RAM}#config-1' in trace, 'returns' in fault)

    def test_retry_returns_to_menu_without_recursion(self):
        for entry in range(4):
            trace = self.execute(f'bootmenu_{entry}', flash='absent', network='fail')
            self.assertEqual(trace[-2:], ['pause', 'menu -1'])
        self.assertNotRegex('\n'.join(self.env.values()), r'\bbootmenu\b')
        self.assertIn('ret = bootmenu_show_once(uefi, delay);', self.menu)
        self.assertIn('delay = -1;', self.menu)
        self.assertIn('ret == BOOTMENU_RET_SUCCESS && env_get_yesno("bootmenu_repeat") == 1', self.menu)

    def test_only_button_on_counts_as_pressed(self):
        # A negative status is nonzero too, but must not enter web recovery.
        self.assertIn('return show_button_state(dev) != BUTTON_ON;', self.button)

    def test_tftp_never_autostarts_before_image_checks(self):
        for entry in ('bootmenu_1', 'bootmenu_3'):
            for network in ('short', 'ok'):
                with self.subTest(entry=entry, network=network):
                    trace = self.execute(entry, autostart='yes', network=network, bad_hash=RAM)
                    self.assertNotIn('bootm', ' '.join(trace))
                    self.assertEqual(f'iminfo {RAM}' in trace, network == 'ok')
                    self.assertEqual(trace[-1], 'menu -1')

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
