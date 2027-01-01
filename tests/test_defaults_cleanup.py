#!/usr/bin/env python3
"""Real BusyBox boot caller + native UCI in a disposable chroot, no host config.

Run with DEFAULTS_BOOT_SOURCE=<official etc/init.d/boot> to replay its exact
uci_apply_defaults body; the built-in caller preserves the same && semantics.
Source /opt/test-tools/env.sh before running. No builds or device access.
"""
import itertools
import os
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'user/default/files/etc/uci-defaults/99-w1700k-defaults'
SYNC_STUB = '''#!/bin/sh
if [ "$FAULT" = unsynced-commit ] && [ -e /commit-armed ] && [ ! -e /commit-durable ]; then
    if [ -f /etc/.w1700k-defaults-retry/system.sha256 ]; then
        : > /commit-durable
    else
        echo 'commit receipt removed before sync' > /fault-events
        exit 1
    fi
fi
if [ "$FAULT" = origin-sync ] && [ -s /journal-order ] && [ ! -e /fault-events ]; then
    echo "$FAULT" > /fault-events
    exit 1
fi
printf "sync\\n" >> /journal-order
'''
MKDIR_STUB = '''#!/bin/sh
case "$FAULT:$1" in
    origin-mkdir:/etc/.w1700k-*-origin)
        echo "$FAULT" > /fault-events
        exit 1;;
esac
exec /bin/busybox mkdir "$@"
'''
RECORD_JOURNAL_RENAME = '''case "$*" in
    '-T /etc/.w1700k-'*'-retry') printf 'journal\\n' >> /journal-order;;
    *' /tmp/.uci'|*' /tmp/.uci/aurora') printf 'live\\n' >> /journal-order;;
esac
'''
JOURNAL_ORDER = ['sync', 'sync', 'sync', 'sync', 'journal', 'sync', 'live']
CALLER = '''uci_apply_defaults() {
 . /lib/functions/system.sh
 cd /etc/uci-defaults || return 0
 files="$(ls)"
 [ -z "$files" ] && return 0
 applied=""
 for file in $files; do
  ( . "./$(basename $file)" ) && applied="$applied $file"
 done
 uci commit
 sync
 rm -f $applied
}
'''


def check_damaged_retry(test, root, script, receipt, delta, damage, boot):
    config = root / 'etc/config' / delta.name
    before = config.read_bytes()
    original = delta.read_bytes()
    saved = receipt.read_bytes()
    if damage == 'partial':
        lines = original.splitlines(keepends=True)
        test.assertGreater(len(lines), 1)
        test.assertIn(b'ipaddr' if delta.name == 'network' else b'struct_radius_base', lines[-1])
        delta.write_bytes(b''.join(lines[:-1]))
    elif damage in ('missing', 'loop'):
        receipt.unlink()
        if damage == 'loop':
            receipt.symlink_to(receipt.name)
    elif damage == 'corrupt':
        receipt.write_bytes(b'X' + saved[1:])
    (root / 'calls').write_text('')
    (root / 'defaults-status').unlink()
    boot()
    test.assertNotEqual(int((root / 'defaults-status').read_text()), 0)
    test.assertTrue(script.exists() and receipt.parent.is_dir())
    test.assertEqual(config.read_bytes(), before)
    calls = (root / 'calls').read_text().splitlines()
    commits = [c for c in calls if c.endswith('commit ' + delta.name)]
    test.assertEqual(len(commits), int(damage == 'noop'), calls)
    if damage == 'loop':
        test.assertTrue(receipt.is_symlink())
        receipt.unlink()
    if damage in ('missing', 'loop', 'corrupt'):
        receipt.write_bytes(saved)
    else:
        test.assertEqual(receipt.read_bytes(), saved)
    if damage == 'partial':
        delta.write_bytes(original)
    else:
        test.assertEqual(delta.read_bytes(), original)


class DefaultsCleanup(unittest.TestCase):
    def run_boot(self, bands=('2g', '5g', '6g'), fault='', marker=None, anonymous=False,
                 reapply=False, operator_reboot=False, restore_radios=False, extra_band=None,
                 edit_failed_package=False, interrupt_retirement=False, early_reboot=None, damage=None):
        self.assertEqual(os.geteuid(), 0, 'isolated chroot requires root')
        uci = os.environ.get('DEFAULTS_UCI') or shutil.which('uci')
        self.assertTrue(uci, 'source /opt/test-tools/env.sh (native UCI required)')
        assert uci is not None
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('bin', 'sbin', 'lib/functions', 'etc/config', 'etc/uci-defaults',
                         'tmp/.uci', 'var/run/uci', 'dev'):
                (root / name).mkdir(parents=True)
            (root / 'tmp').chmod(0o1777)
            for binary, destination in (('/usr/bin/busybox', 'bin/busybox'), (uci, 'sbin/uci-real')):
                shutil.copy2(binary, root / destination)
                result = subprocess.check_output(['ldd', binary], text=True)
                for token in result.split():
                    if token.startswith('/') and Path(token).is_file():
                        dest = root / token.lstrip('/')
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(token, dest)
            for applet in ('sh', 'ash', 'ls', 'basename', 'sync', 'rm', 'sed', 'mktemp',
                           'mkdir', 'cp', 'mv', 'cat', 'chmod', 'sha256sum'):
                (root / 'bin' / applet).symlink_to('busybox')
            (root / 'bin/sync').unlink()
            (root / 'bin/sync').write_text(SYNC_STUB)
            (root / 'bin/sync').chmod(0o755)
            (root / 'bin/mkdir').unlink()
            (root / 'bin/mkdir').write_text(MKDIR_STUB)
            (root / 'bin/mkdir').chmod(0o755)
            (root / 'dev/null').touch()
            (root / 'lib/functions/system.sh').touch()
            (root / 'sbin/uci').write_text('''#!/bin/sh
printf '%s\\n' "$*" >> /calls
run_uci() {
op=''; key=''
while [ "$#" -gt 0 ]; do
 case "$1" in -c|-C|-t|-p|-P|-f) shift 2;; -*) shift;; *) op="$1"; key="$2"; break;; esac
done
case "$op" in
 set|delete|add_list)
  count=0; [ ! -f /write-count ] || read -r count < /write-count
  count=$((count + 1)); echo "$count" > /write-count
  [ "$FAULT" != "write-$count" ] || return 1;;
esac
case "$FAULT:$op:$key" in
 noop:commit:network) exit 0;;
 short-write:commit:network)
  trap '' XFSZ
  ulimit -f 1 || exit 90
  exec /sbin/uci-real commit network;;
 show:show:wireless|read:get:wireless.radio5.band|ipaddr:add_list:network.lan.ipaddr=*|ssid:set:wireless.wifinet2g.ssid=*) return 1;;
 unsynced-commit:commit:system)
  /sbin/uci-real commit system || return $?
  : > /commit-armed
  exit 0;;
 commit-network:commit:network|unsynced-commit:commit:network) return 1;;
 commit-network:commit:|unsynced-commit:commit:)
  for file in /tmp/.uci/*; do
   [ "${file##*/}" = network ] || /sbin/uci-real commit "${file##*/}"
  done
  exit 0;;
esac
return 0
}
run_uci "$@" || exit $?
exec /sbin/uci-real "$@"
''')
            (root / 'sbin/uci').chmod(0o755)
            for command in ('cp', 'cat', 'mv', 'sed'):
                target = root / 'bin' / command
                target.unlink()
                target.write_text('#!/bin/sh\n' + {
                    'cp': '[ "$FAULT" != copy ] || exit 1\n',
                    'cat': '[ "$FAULT" != append ] || exit 1\n',
                    'sed': '''case "$FAULT:$*" in
 ifaces:*wifi-iface*) echo "$FAULT" >> /fault-events; exit 1;;
esac
''',
                    'mv': RECORD_JOURNAL_RENAME + '''case "$FAULT:$1" in
 signal-before-publish-*:*/next)
  echo "$FAULT" >> /fault-events
  kill -"${FAULT##*-}" "$PPID"
  exit 1;;
 publish-missing-source:*/next)
  # Real BusyBox rename fails with ENOENT, not merely an injected status.
  /bin/busybox rm -rf "$1"
  exec /bin/busybox mv "$@";;
 signal-after-publish-*:*/next|nonzero-after-publish:*/next)
  /bin/busybox mv "$@" || exit $?
  echo "$FAULT" >> /fault-events
  case "$FAULT" in
   signal-after-publish-*) kill -"${FAULT##*-}" "$PPID"; exit 0;;
   *) exit 1;;
  esac;;
 signal-after-backup-*:/tmp/.uci)
  /bin/busybox mv "$@" || exit $?
  # PPID is the actual shell sourcing production defaults, not the boot shell.
  if [ "$FAULT" = signal-after-backup-child-TERM ]; then
   kill -TERM $$
  else
   kill -"${FAULT##*-}" "$PPID"
  fi
  exit 1;;
esac
[ "$FAULT:$2" != publish-and-restore-fail:/tmp/.uci ] || exit 1
[ "$FAULT:$2" != publish:/tmp/.uci ] || [ "$1" != "${1%/next}/next" ] || exit 1
''',
                }[command] + f'exec /bin/busybox {command} "$@"\n')
                target.chmod(0o755)
            # Earlier successful defaults may already have uncommitted changes.
            configs = {
                'system': "config system 'main'\n option hostname 'operator'\n",
                'network': "config interface 'lan'\n option ipaddr '192.168.99.1'\n",
                'wireless': ''.join(f"config wifi-device 'radio{b[0]}'\n option band '{b}'\n" for b in bands)
                            + "config wifi-iface 'operator'\n option ssid 'private'\n",
                'dhcp': "config dhcp 'lan'\n", 'luci': "config core 'main'\n",
                'firewall': "config defaults\n option flow_offloading_hw '0'\n",
            }
            if fault == 'short-write':
                configs['network'] += (" option comment '" + 'x' * 1600 + "'\n"
                                       "config interface 'wan6'\n option proto 'dhcpv6'\n")
            if anonymous:
                configs['wireless'] += "config wifi-iface\n option ssid 'anonymous-a'\nconfig wifi-iface\n option ssid 'anonymous-b'\n"
            if extra_band:
                configs['wireless'] += f"config wifi-device 'extra'\n option band '{extra_band}'\n"
            for name, text in configs.items():
                (root / 'etc/config' / name).write_text(text)
            (root / 'tmp/.uci/system').write_text("system.main.description='earlier-default'\n")
            script = root / 'etc/uci-defaults' / SCRIPT.name
            shutil.copy2(SCRIPT, root / 'production-defaults')
            script.write_text('( . /production-defaults )\nstatus=$?\necho "$status" > /defaults-status\nexit "$status"\n')
            if marker:
                (root / marker).touch()
            caller = CALLER
            if os.environ.get('DEFAULTS_BOOT_SOURCE'):
                source = Path(os.environ['DEFAULTS_BOOT_SOURCE']).read_text()
                caller = source[source.index('uci_apply_defaults() {'):source.index('\nboot() {')]
            caller = '''rm() {
    if [ "$INTERRUPT_RETIREMENT" = 1 ]; then
        case "$*" in
            '-f /etc/uci-defaults/99-w1700k-defaults'|'-f 99-w1700k-defaults') return 1;;
        esac
    fi
    command rm "$@"
}
''' + caller
            (root / 'boot-caller').write_text(caller + '\nuci_apply_defaults\n')
            env = dict(os.environ, PATH='/sbin:/bin', FAULT=fault)
            def sh(code):
                return subprocess.run(['/usr/sbin/chroot', str(root), '/bin/sh', '-c', code],
                                      env=env, capture_output=True, text=True)
            before = sh('uci export').stdout
            wireless_before = (root / 'etc/config/wireless').read_bytes()
            (root / 'calls').write_text('')
            result = sh('. /boot-caller')
            if not fault and not marker:
                self.assertEqual((root / 'journal-order').read_text().splitlines()[:len(JOURNAL_ORDER)],
                                 JOURNAL_ORDER)
            fault_events = (root / 'fault-events').read_text().splitlines() if (root / 'fault-events').exists() else []
            if fault.startswith(('signal-before-publish-', 'signal-after-publish-')) or fault == 'nonzero-after-publish':
                self.assertEqual(fault_events, [fault], 'the actual rename boundary must be reached')
            if fault == 'ifaces':
                self.assertEqual(fault_events, [fault], 'the iface inventory boundary must be reached')
            calls = (root / 'calls').read_text().splitlines()
            after = sh('uci export').stdout
            retained = script.exists()
            status = int((root / 'defaults-status').read_text())
            self.assertEqual(status != 0, retained, (status, calls))
            leftovers = list((root / 'tmp').glob('w1700k-defaults.*'))
            backups = {str(p.relative_to(root)): (p / 'previous/system').read_text()
                       for p in leftovers if (p / 'previous/system').is_file()}
            pending = sh('uci changes').stdout
            operator_after = None
            if early_reboot is not None:
                self.assertEqual(retained, bool(fault and fault != 'origin-mkdir'), calls)
                if fault:
                    self.assertEqual(after, before, calls)
                    self.assertEqual(pending, '')
                if fault == 'origin-sync':
                    self.assertEqual(fault_events, [fault])
                    self.assertEqual(calls, ['-q -N export system', 'commit'],
                                     'private UCI must wait for a durable snapshot')
                if fault == 'origin-mkdir':
                    self.assertEqual(fault_events, [fault])
                    self.assertEqual(calls, ['commit'])
                    self.assertIn('could not record initial configuration', result.stderr)
                env['FAULT'] = ''
                shutil.rmtree(root / 'tmp/.uci')
                (root / 'tmp/.uci').mkdir()
                if early_reboot == 'committed':
                    iface = 'operator' if fault else 'wifinet2g'
                    edit = sh(f"uci set network.lan.ipaddr='192.0.2.9' && uci commit network && "
                              f"uci set wireless.{iface}.ssid='operator-after-boot' && uci commit wireless")
                    self.assertEqual(edit.returncode, 0, edit.stderr)
                if early_reboot == 'live':
                    edit = sh("uci set wireless.operator.ssid='operator-after-boot'")
                    self.assertEqual(edit.returncode, 0, edit.stderr)
                    self.assertIn('operator-after-boot', sh('uci changes').stdout)
                saved = sh('uci export').stdout
                again = sh('. /boot-caller')
                self.assertEqual(again.returncode, 0, again.stderr)
                current = sh('uci export').stdout
                if early_reboot == 'unchanged':
                    self.assertIn("list ipaddr '192.168.8.1/24'", current)
                    self.assertIn("option ssid 'W1700K'", current)
                    self.assertIn("option description 'earlier-default'", current)
                elif early_reboot == 'incomplete':
                    self.assertEqual(current, saved)
                    self.assertIn('could not be verified', again.stderr)
                else:
                    self.assertIn('operator-after-boot', current)
                    self.assertEqual(current, saved,
                                     'early retry must not replace later committed or live configuration')
                    if retained:
                        self.assertIn('skipping', again.stderr)
                self.assertFalse(script.exists())
                self.assertFalse((root / 'etc/.w1700k-defaults-origin').exists())
                return
            if fault == 'unsynced-commit':
                self.assertTrue((root / 'commit-armed').exists(), calls)
                self.assertIn("option hostname 'W1700K'", after)
                self.assertTrue((root / 'commit-durable').exists(), fault_events)
                self.assertEqual(fault_events, [])
            if fault == 'short-write':
                self.assertEqual((root / 'etc/config/network').read_text(), configs['network'])
                self.assertFalse(list((root / 'etc/config').glob('.network.uci-*')))
                self.assertIn('I/O error', result.stderr)
            if fault in ('commit-network', 'unsynced-commit', 'short-write'):
                self.assertTrue(retained, calls)
                self.assertIn('commit network', calls)
                self.assertIn('commit wireless', calls, 'later commits must still be attempted')
                self.assertEqual(sorted(p.name for p in (root / 'etc/.w1700k-defaults-retry').glob('*.sha256')),
                                 ['network.sha256'])
                self.assertIn('network', result.stderr)
                self.assertIn("option ipaddr '192.168.99.1'", (root / 'etc/config/network').read_text())
                self.assertIn("option hostname 'W1700K'", (root / 'etc/config/system').read_text())
                shutil.rmtree(root / 'tmp/.uci')
                (root / 'tmp/.uci').mkdir()
                self.assertEqual(sh("uci set wireless.wifinet2g.key='operator-password' && uci commit wireless && "
                                    "uci set system.main.hostname='operator-hostname' && uci commit system").returncode, 0)
                env['FAULT'] = ''
                preserved = ['system', 'wireless']
                if damage:
                    journal = root / 'etc/.w1700k-defaults-retry'
                    check_damaged_retry(self, root, script, journal / 'network.sha256',
                                        journal / 'delta/network', damage,
                                        lambda: sh(f'export FAULT={damage}; . /boot-caller'))
                if edit_failed_package == 'deleted':
                    (root / 'etc/config/network').unlink()
                elif edit_failed_package:
                    self.assertEqual(sh("uci set network.lan.ipaddr='192.0.2.1' && uci commit network").returncode, 0)
                    preserved.append('network')
                elif fault == 'commit-network' and not interrupt_retirement:
                    config = root / 'etc/config/network'
                    original = config.rename(root / 'network.saved')
                    config.symlink_to('network')  # ELOOP, not ENOENT
                    sh('. /boot-caller')
                    self.assertTrue(script.exists())
                    self.assertTrue((root / 'etc/.w1700k-defaults-retry/network.sha256').exists())
                    original.replace(config)
                    sh('sha256sum() { return 1; }; . /boot-caller')
                    self.assertTrue(script.exists())
                    self.assertTrue((root / 'etc/.w1700k-defaults-retry/network.sha256').exists())
                saved = {name: (root / 'etc/config' / name).read_bytes() for name in preserved}
                (root / 'calls').write_text('')
                env['INTERRUPT_RETIREMENT'] = str(int(interrupt_retirement))
                again = sh('. /boot-caller')
                if interrupt_retirement:
                    self.assertTrue(script.exists())
                    self.assertTrue((root / 'etc/.w1700k-defaults-retry').is_dir())
                    env['INTERRUPT_RETIREMENT'] = '0'
                    again = sh('. /boot-caller')
                self.assertEqual(again.returncode, 0, again.stderr)
                if edit_failed_package == 'deleted':
                    self.assertFalse((root / 'etc/config/network').exists())
                elif not edit_failed_package:
                    self.assertIn("list ipaddr '192.168.8.1/24'", (root / 'etc/config/network').read_text())
                    self.assertEqual(sh('/sbin/uci-real get network.lan.ipaddr').stdout.strip(), '192.168.8.1/24')
                self.assertEqual(int((root / 'defaults-status').read_text()), 0)
                if fault == 'short-write':
                    self.assertEqual(sh('/sbin/uci-real get network.wan6.proto').stdout.strip(), 'dhcpv6')
                for name, data in saved.items():
                    self.assertEqual((root / 'etc/config' / name).read_bytes(), data)
                path = '/etc/.w1700k-defaults-retry/delta'
                retry = [] if edit_failed_package else [f'-q -N -p {path} export network',
                                                       f'-p {path} commit network', '-q -N export network']
                self.assertEqual((root / 'calls').read_text().splitlines(),
                                 retry + ['commit'] * (2 if interrupt_retirement else 1))
                self.assertFalse((root / 'etc/.w1700k-defaults-retry').exists())
                self.assertFalse(script.exists())
            if restore_radios or extra_band or fault == 'ifaces':
                self.assertEqual((root / 'etc/config/wireless').read_bytes(), wireless_before)
            if operator_reboot:
                wifi = (" && uci set wireless.operator.ssid='operator-after-boot'"
                        if restore_radios else '')
                changed = sh("uci set network.lan.ipaddr='192.168.55.1' && "
                             "uci set system.main.hostname='operator-after-boot'" + wifi + " && uci commit")
                self.assertEqual(changed.returncode, 0, changed.stderr)
                if restore_radios:
                    with (root / 'etc/config/wireless').open('a') as wireless:
                        for band in ('2g', '5g', '6g'):
                            if band not in bands:
                                wireless.write(f"\nconfig wifi-device 'radio{band[0]}'\n option band '{band}'\n")
                operator_after = sh('uci export').stdout
                self.assertIn("option ipaddr '192.168.55.1'", operator_after)
                self.assertIn("option hostname 'operator-after-boot'", operator_after)
                if restore_radios:
                    self.assertIn("option ssid 'operator-after-boot'", operator_after)
                # Neither a recovered radio nor a cleared fault may reapply defaults.
                env['FAULT'] = ''
                again = sh('. /boot-caller')
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertEqual(sh('uci export').stdout, operator_after,
                                 'published defaults must not overwrite later operator changes')
                self.assertFalse(script.exists())
            if fault == 'publish-and-restore-fail':
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(retained, calls)
                self.assertEqual(len(leftovers), 1, result.stderr)
                previous = leftovers[0] / 'previous'
                self.assertEqual((previous / 'system').read_text(),
                                 "system.main.description='earlier-default'\n")
                self.assertIn(f'/{previous.relative_to(root)}', result.stderr)
                self.assertIn('restore failed', result.stderr)
                self.assertNotIn("option description 'earlier-default'", after)
                # Prove the preserved backup is usable, not merely a directory.
                recovery = sh(f'/bin/busybox mv /{previous.relative_to(root)} /tmp/.uci; uci commit')
                self.assertEqual(recovery.returncode, 0, recovery.stderr)
                self.assertEqual(sh('uci export').stdout, before)
                self.assertEqual(sh('uci changes').stdout, '')
            else:
                self.assertEqual(leftovers, [])
            # Replaying a successful boot cannot reapply removed defaults.
            if not retained and not operator_reboot:
                if reapply:
                    script.write_text('( . /production-defaults )\nstatus=$?\necho "$status" > /defaults-status\nexit "$status"\n')
                again = sh('. /boot-caller')
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertEqual(sh('uci export').stdout, after)
                self.assertFalse(script.exists())
                self.assertEqual(list((root / 'tmp').glob('w1700k-defaults.*')), [])
            if os.environ.get('DEFAULTS_EVIDENCE'):
                import json
                with Path(os.environ['DEFAULTS_EVIDENCE']).open('a') as evidence:
                    evidence.write(json.dumps(dict(bands=bands, fault=fault, marker=marker,
                        anonymous=anonymous, defaults_status=status, boot_status=result.returncode,
                        script_retained=retained, before=before, after=after, calls=calls,
                        pending=pending, stderr=result.stderr, backups=backups,
                        operator_after=operator_after, fault_events=fault_events), ensure_ascii=False) + '\n')
            return result, before, after, calls, retained, pending

    def test_failed_required_write_is_not_committed_by_boot(self):
        for fault in ('ipaddr', 'ssid', 'copy', 'append', 'publish', 'publish-missing-source'):
            with self.subTest(fault=fault):
                result, before, after, calls, retained, pending = self.run_boot(fault=fault)
                if fault == 'publish-missing-source':
                    self.assertIn('No such file or directory', result.stderr)
                self.assertTrue(retained, (result.stderr, calls))
                self.assertEqual(after, before, calls)
                self.assertEqual(pending, '')

    def test_early_failure_retries_only_untouched_configuration(self):
        for fault, state in (('', 'committed'), ('ipaddr', 'committed'), ('ipaddr', 'unchanged'),
                             ('publish', 'committed'), ('publish', 'unchanged'), ('ipaddr', 'live'),
                             ('origin-sync', 'incomplete'), ('origin-mkdir', 'committed')):
            with self.subTest(fault=fault, state=state):
                self.run_boot(fault=fault, early_reboot=state)

    def test_retry_requires_intact_journal_and_committed_network(self):
        for damage in ('partial', 'loop', 'missing', 'corrupt', 'noop'):
            with self.subTest(damage=damage):
                self.run_boot(fault='commit-network', damage=damage)

    def test_failed_package_commit_retains_defaults_for_retry(self):
        for edited in (False, True, 'deleted'):
            with self.subTest(edited=edited):
                self.run_boot(fault='commit-network', edit_failed_package=edited)

    @unittest.skipUnless(os.environ.get('DEFAULTS_UCI'), 'set DEFAULTS_UCI to UCI linked with the patched libuci')
    def test_short_write_preserves_original_and_retries(self):
        self.run_boot(fault='short-write')

    @unittest.skipUnless(os.environ.get('DEFAULTS_UCI'), 'set DEFAULTS_UCI to UCI linked with the patched libuci')
    def test_private_delta_short_write_reports_failure(self):
        uci = os.environ['DEFAULTS_UCI']

        def limit_file_size():
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (128, 128))

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'config'
            stage = Path(directory) / 'delta'
            config.mkdir()
            stage.mkdir()
            original = "config system 'main'\n option hostname 'original'\n"
            (config / 'system').write_text(original)
            command = [uci, '-c', str(config), '-P', str(stage), 'set', 'system.main.hostname=' + 'x' * 256]
            control = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(control.returncode, 0, control.stderr)
            self.assertGreater((stage / 'system').stat().st_size, 128)
            (stage / 'system').unlink()
            failed = subprocess.run(command, capture_output=True, text=True, preexec_fn=limit_file_size)
            self.assertEqual((stage / 'system').stat().st_size, 128)
            self.assertNotEqual(failed.returncode, 0, failed.stderr)
            self.assertEqual((config / 'system').read_text(), original)

    def test_partial_commit_persists_config_before_discarding_retry_marker(self):
        self.run_boot(fault='unsynced-commit')

    def test_interrupted_retirement_does_not_regenerate_defaults(self):
        self.run_boot(fault='commit-network', edit_failed_package=True, interrupt_retirement=True)

    def test_signal_after_publish_is_success_and_preserves_operator_changes(self):
        for signal in ('TERM', 'INT', 'HUP'):
            with self.subTest(signal=signal):
                result, _, after, calls, retained, pending = self.run_boot(
                    fault=f'signal-after-publish-{signal}', operator_reboot=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(retained, calls)
                self.assertIn("option hostname 'W1700K'", after)
                self.assertIn("list ipaddr '192.168.8.1/24'", after)
                self.assertEqual(pending, '')

    def test_nonzero_after_publish_is_success_and_preserves_operator_changes(self):
        result, _, after, calls, retained, pending = self.run_boot(
            fault='nonzero-after-publish', operator_reboot=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(retained, calls)
        self.assertIn("option description 'earlier-default'", after)
        self.assertIn("list ipaddr '192.168.8.1/24'", after)
        self.assertEqual(pending, '')

    def test_signal_before_publish_restores_earlier_defaults(self):
        for signal in ('TERM', 'INT', 'HUP'):
            with self.subTest(signal=signal):
                result, before, after, calls, retained, pending = self.run_boot(
                    fault=f'signal-before-publish-{signal}')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(retained, calls)
                self.assertEqual(after, before, calls)
                self.assertEqual(pending, '')

    def test_signal_after_backup_restores_earlier_defaults(self):
        for signal in ('TERM', 'INT', 'HUP', 'child-TERM'):
            with self.subTest(signal=signal):
                result, before, after, calls, retained, pending = self.run_boot(
                    fault=f'signal-after-backup-{signal}')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(retained, calls)
                self.assertIn("option description 'earlier-default'", before)
                self.assertEqual(after, before, calls)
                self.assertEqual(pending, '')

    def test_failed_restore_keeps_recoverable_previous_defaults(self):
        result, _, _, calls, retained, pending = self.run_boot(fault='publish-and-restore-fail')
        self.assertTrue(retained, calls)
        self.assertEqual(pending, '')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_required_uci_write_fails_closed(self):
        _, _, _, calls, retained, _ = self.run_boot()
        self.assertFalse(retained)
        writes = [c for c in calls if any(f' {op} ' in f' {c} ' for op in ('set', 'delete', 'add_list'))]
        self.assertGreater(len(writes), 40)
        for index in range(1, len(writes) + 1):
            with self.subTest(index=index, command=writes[index - 1]):
                result, before, after, actual, retained, pending = self.run_boot(fault=f'write-{index}')
                self.assertTrue(retained, (result.stderr, actual))
                self.assertEqual(after, before, actual)
                self.assertEqual(pending, '')
                self.assertEqual(sum(any(f' {op} ' in f' {c} ' for op in ('set', 'delete', 'add_list')) for c in actual), index)

    def test_anonymous_interfaces_are_all_replaced(self):
        result, _, after, calls, retained, _ = self.run_boot(anonymous=True)
        self.assertFalse(retained, (result.stderr, calls))
        self.assertNotIn('anonymous-', after)
        self.assertEqual(after.count('config wifi-iface'), 3)

    def test_reapplying_complete_defaults_is_idempotent(self):
        self.run_boot(reapply=True)

    def test_complete_defaults_and_retained_guards(self):
        result, before, after, calls, retained, pending = self.run_boot()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(retained, (result.stderr, calls))
        for expected in ("option hostname 'W1700K'", "list ipaddr '192.168.8.1/24'",
                         "option description 'earlier-default'", "option flow_offloading_hw '1'",
                         "option ssid 'W1700K-6G'", "option encryption 'sae+ccmp'", "option htmode 'EHT320'"):
            self.assertIn(expected, after)
        self.assertEqual(after.count("option txpower '25'"), 3)
        self.assertNotIn("config wifi-iface 'operator'", after)
        self.assertEqual(pending, '')
        for marker in ('sysupgrade.tgz', 'tmp/sysupgrade.tar'):
            with self.subTest(marker=marker):
                result, before, after, calls, retained, _ = self.run_boot(marker=marker)
                self.assertEqual(after, before)
                self.assertFalse(retained)
                self.assertEqual(calls, ['commit'])

    def test_incomplete_or_unreadable_radios_apply_only_nonwireless_defaults(self):
        def check(**options):
            result, _, after, calls, retained, pending = self.run_boot(**options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(retained, (result.stderr, calls))
            self.assertIn('skipping Wi-Fi defaults', result.stderr)
            for expected in ("option hostname 'W1700K'", "list ipaddr '192.168.8.1/24'",
                             "option ra 'server'", "option lang 'zh-cn'",
                             "option flow_offloading_hw '1'", "option ssid 'private'"):
                self.assertIn(expected, after)
            self.assertFalse(any(f' {op} wireless.' in f' {c}' for c in calls
                                 for op in ('set', 'delete', 'add_list')), calls)
            self.assertEqual(pending, '')

        for enabled in itertools.product((False, True), repeat=3):
            if all(enabled):
                continue
            bands = tuple(b for b, present in zip(('2g', '5g', '6g'), enabled) if present)
            with self.subTest(bands=bands):
                check(bands=bands, operator_reboot=True, restore_radios=True)
        for fault in ('show', 'read'):
            with self.subTest(fault=fault):
                check(fault=fault, operator_reboot=True, restore_radios=True)
        for extra_band in ('5g', 'unknown'):
            with self.subTest(extra_band=extra_band):
                check(extra_band=extra_band)

    def test_iface_inventory_failure_leaves_wireless_defaults_untouched(self):
        result, _, after, calls, retained, pending = self.run_boot(fault='ifaces', anonymous=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('skipping Wi-Fi defaults', result.stderr)
        self.assertFalse(retained, calls)
        self.assertIn("list ipaddr '192.168.8.1/24'", after)
        self.assertIn("option ssid 'private'", after)
        self.assertFalse(any(f' {op} wireless.' in f' {call}' for call in calls
                             for op in ('set', 'delete', 'add_list')), calls)
        self.assertEqual(pending, '')


if __name__ == '__main__':
    unittest.main()
