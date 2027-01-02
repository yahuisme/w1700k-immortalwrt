"""Checkout logging stays on stdout and preserves preparation failure gates."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_cache_workflow import render, step, MATRIX

ROOT = Path(__file__).resolve().parents[1]


class SourceRevisionTests(unittest.TestCase):
    def test_explicit_config_survives_defconfig(self):
        from scripts.validate_firmware import check_config
        request = 'CONFIG_PACKAGE_example=y\nCONFIG_OTHER=n\n'
        valid = 'CONFIG_PACKAGE_example=y\n'
        check_config(valid, request)
        for change in ('', 'CONFIG_PACKAGE_example=m', 'CONFIG_PACKAGE_example=y\nCONFIG_OTHER=y',
                       'CONFIG_PACKAGE_example=y\n# CONFIG_PACKAGE_example is not set'):
            with self.assertRaisesRegex(ValueError, 'PACKAGE_example|OTHER'):
                check_config(change, request)

    def test_nested_prepare_logs_and_failures(self):
        block = render(step('inputs')['run'], {})
        for phase in ('', 'wrong-source', 'wrong-branch', 'fetch', 'git-access', 'feed-revision',
                      'missing-git', 'wrong-origin', 'update', 'index', 'partial', 'install', 'custom', 'go-hook'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                source = base / 'source'
                (source / 'scripts').mkdir(parents=True)
                profile = base / 'profile'
                (profile / 'tree').mkdir(parents=True)
                (profile / 'files').mkdir()
                for name in ('luci', 'packages', 'routing', 'telephony', 'video-extra'):
                    if phase != 'missing-git' or name != 'telephony':
                        (source / 'feeds' / name / '.git').mkdir(parents=True)
                source_url = ('https://github.com/openwrt/openwrt' if phase == 'wrong-source' else
                              'https://github.com/immortalwrt/immortalwrt')
                branch = 'other' if phase == 'wrong-branch' else 'master'
                (profile / 'settings.ini').write_text(f'REPO_URL={source_url}\nREPO_BRANCH={branch}\n')
                kept = ''.join(f'src-git {name} https://example.invalid/{name}.git\n'
                               for name in ('packages', 'luci', 'routing', 'telephony', 'video-extra'))
                kept = '# src-git video example\n' + kept.rstrip('\n') + ';stable'
                defaults = '  src-git-full\tvideo fixture\n' + kept
                (source / 'feeds.conf.default').write_text(defaults)
                (base / 'expected').write_text(kept)
                (profile / 'config.diff').write_text('CONFIG_TEST=y\n')
                (profile / 'custom.sh').write_text('[ "$FAIL" != custom ] || exit 19\n')
                feeds = source / 'scripts/feeds'
                feeds.write_text('#!/bin/bash\nprintf "feeds %s\\n" "$*" >> "$LOG"\n'
                                 'cmp feeds.conf ../expected || exit 18\n'
                                 '[ "$1" != "$FAIL" ] || exit 19\n'
                                 'if [ "$1" = update ]; then\n'
                                 '  for f in packages luci routing telephony video-extra; do echo ok > "feeds/$f.index"; done\n'
                                 '  if [ "$FAIL" = index ]; then : > feeds/telephony.index; fi\n'
                                 '  if [ "$FAIL" = partial ]; then mkdir -p logs/feeds/luci/bad; : > logs/feeds/luci/bad/dump.txt; fi\n'
                                 'fi\n'
                                 'if [ "$*" = "list -s" ]; then printf "luci src-git %s fixture-url\\n" "$FEED_SHA"; fi\n')
                feeds.chmod(0o755)
                env = dict(os.environ, DK_OPENWRT=str(source), DK_BIN=str(base / 'bin'),
                           DK_PROFILE=str(profile), VALIDATOR=str(ROOT / 'scripts/validate_firmware.py'),
                           GITHUB_OUTPUT=str(base / 'output'),
                           BUILDER_FINGERPRINT='fixture-builder', LOG=str(base / 'calls'), FAIL=phase,
                           SOURCE_SHA='1' * 40, FEED_SHA='2' * 40)
                stub = '''
                docker_exec() { shift; "$@"; }
                git() {
                  printf 'git %s\\n' "$*" >> "$LOG"
                  [ "$1" != "$FAIL" ] || return 19
                  if [ "$*" = 'rev-parse --verify HEAD' ]; then
                    [ "$FAIL" != git-access ] || return 19
                  fi
                  if [ "$*" = 'rev-parse --verify HEAD' ]; then
                    printf '%s\\n' "$SOURCE_SHA"
                  fi
                  if [ "$1" = -C ]; then
                    if [ "$4" = --show-toplevel ]; then
                      realpath -- "$2"
                      return
                    fi
                    if [ "$3" = remote ]; then
                      if [ "$FAIL" = wrong-origin ] && [ "$2" = feeds/telephony ]; then
                        echo wrong
                      else
                        echo "https://example.invalid/${2##*/}.git"
                      fi
                      return
                    fi
                    [ "$FAIL" != feed-revision ] || return 19
                    printf '%s\\n' "$FEED_SHA"
                  fi
                }
                mountpoint() { :; }
                make() { [ "$1" != "$FAIL" ] || return 19; }
                python3() {
                  if [ "$1" = /cache-scripts/go_host.py ]; then
                    [ "$2" = prepare ] || return 98
                    echo go-hook >> "$LOG"
                    [ "$FAIL" != go-hook ] || return 19
                  elif [ "$1" = /cache-scripts/validate_firmware.py ]; then
                    command python3 "$VALIDATOR" "$2" "$3"
                  else
                    printf 'key\\n' >> "$LOG"; printf 'fixture-key\\n'
                  fi
                }
                export -f git mountpoint make python3
                '''
                result = subprocess.run(['bash', '-eo', 'pipefail', '-c', stub + block],
                                        cwd=base, env=env, text=True, capture_output=True)
                expected = 1 if phase in ('wrong-source', 'wrong-branch', 'update', 'index', 'partial', 'install', 'missing-git', 'wrong-origin') else (19 if phase else 0)
                self.assertEqual(result.returncode, expected, result.stderr)
                if phase in ('wrong-source', 'wrong-branch'):
                    self.assertIn('Expected official ImmortalWrt master', result.stdout)
                    self.assertFalse((base / 'calls').exists())
                    self.assertFalse((base / 'output').exists())
                    continue
                calls = (base / 'calls').read_text()
                if phase == 'wrong-origin':
                    self.assertIn('Unexpected feed origin: feeds/telephony', result.stdout)
                if phase == 'missing-git':
                    self.assertIn('Invalid feed checkout: feeds/telephony', result.stdout)
                if phase == 'index':
                    self.assertNotIn('feeds install', calls)
                    self.assertIn('telephony.index', result.stderr)
                if phase == 'partial':
                    self.assertIn('logs/feeds/luci/bad/dump.txt', result.stderr)
                if phase:
                    self.assertNotIn('\nkey\n', '\n' + calls)
                    self.assertFalse((base / 'output').exists())
                else:
                    self.assertEqual(calls.splitlines().count('go-hook'), 1)
                    self.assertIn(env['SOURCE_SHA'], result.stdout)
                    self.assertIn('Feed luci: ' + env['FEED_SHA'], result.stdout)
                    self.assertIn('Feed video-extra: ' + env['FEED_SHA'], result.stdout)
                    self.assertEqual((source / 'feeds.conf.default').read_text(), defaults)
                    self.assertEqual((source / '.config').read_text(), 'CONFIG_TEST=y\nCONFIG_CCACHE_DIR="/ghcache"\n')
                    self.assertEqual((profile / 'config.diff').read_text(), 'CONFIG_TEST=y\n')
                    self.assertEqual((base / 'output').read_text(),
                                     f"key={MATRIX['tc']}fixture-key\n")

    def test_custom_donor_checkouts(self):
        script = (ROOT / 'user/default/custom.sh').read_text()
        packages = ('PKG_REPO=$(mktemp -d)\ntrap \'rm -rf "$PKG_REPO"\' EXIT\n'
                    + script[script.index('if ! git clone --depth=1 https://github.com/yahuisme/packages.git'):
                             script.index('# Required patches')])

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            donor = base / 'donor'
            donor.mkdir()
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=donor, text=True, stderr=subprocess.DEVNULL).strip()
            git('init')
            for pkg in ('luci-app-wifi7', 'luci-app-airoha-npu', 'luci-app-airoha-flowsense', 'luci-app-airoha-fancontrol',
                        'luci-app-homeproxy', 'sing-box-tiny', 'luci-app-easymesh', 'prplmesh-easymesh'):
                (donor / pkg).mkdir()
                (donor / pkg / 'Makefile').write_text('# fixture\n')
            (donor / 'Makefile').write_text('# theme fixture\n')
            git('add', '.')
            git('-c', 'user.name=test', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture')
            sha = git('rev-parse', 'HEAD')
            for failure in ('', 'clone', 'revision', 'origin'):
                with self.subTest(failure=failure), tempfile.TemporaryDirectory(dir=base) as work:
                    work = Path(work)
                    (work / 'package').mkdir()
                    # Redirect fixed staging and remote clones; rev-parse uses real Git.
                    block = packages.replace('/tmp/yahuisme-packages', str(work / 'donor-clone'))
                    stub = '''git() {
                      if [ "$1" = clone ]; then
                        [ "$FAIL" != clone ] || return 19
                        command git clone --quiet "$DONOR" "${@: -1}"
                      else
                        case "$FAIL:$3" in
                          revision:rev-parse|origin:remote) return 19 ;;
                        esac
                        command git "$@"
                      fi
                    }
                    '''
                    result = subprocess.run(['bash', '-e', '-c', stub + block], cwd=work,
                                            env=dict(os.environ, DONOR=str(donor), FAIL=failure),
                                            text=True, capture_output=True)
                    if failure:
                        self.assertEqual(result.returncode, 19 if failure != 'clone' else 1,
                                         result.stdout + result.stderr)
                        self.assertFalse((work / '.custom-revisions.tsv').exists())
                        self.assertEqual(list((work / 'package').iterdir()), [])
                    else:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.count(sha), 1, result.stdout)
                        self.assertIn('yahuisme/packages: ' + sha, result.stdout)
                        rows = [line.split('\t') for line in (work / '.custom-revisions.tsv').read_text().splitlines()]
                        self.assertEqual(rows, [['yahuisme/packages', str(donor), sha]])

    def test_actual_checkout_revisions(self):
        block = step('Prepare source and cache key')['run']
        self.assertIn('# Log actual source/feed revisions', block)
        block = block.split('# Log actual source/feed revisions', 1)[1].split('\n', 1)[1].split('make defconfig', 1)[0]
        paths = ['.', 'feeds/luci', 'feeds/packages', 'feeds/routing', 'feeds/telephony']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            expected = {}
            for index, path in enumerate(paths):
                local = root / (path.lstrip('/') if path.startswith('/') else path)
                local.mkdir(parents=True, exist_ok=True)
                def git(*args):
                    return subprocess.check_output(['git', '-C', str(local), *args], stderr=subprocess.DEVNULL, text=True).strip()
                git('init')
                git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    'commit', '--allow-empty', '-m', f'input {index}')
                expected[path] = git('rev-parse', 'HEAD')
                if index:
                    git('remote', 'add', 'origin', 'https://example.invalid/' + local.name + '.git')
            (root / 'feeds.conf').write_text(''.join(
                f'src-git {Path(p).name} https://example.invalid/{Path(p).name}.git\n' for p in paths[1:]))
            result = subprocess.run(['bash', '-e', '-c', render(block, {})], cwd=root,
                                    env=dict(os.environ, REPO_BRANCH='fixture', REPO_URL='fixture-url'), capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for sha in expected.values():
                self.assertEqual(result.stdout.count(sha), 1, result.stdout)
            self.assertIn('Source fixture-url/fixture:', result.stdout)
            self.assertNotIn('Donor ', result.stdout)
            self.assertEqual(len(result.stdout.splitlines()), len(paths))
            self.assertEqual(list(root.glob('*.lock')), [])
            broken = root / 'feeds/luci/.git'
            broken.rename(root / 'saved-git')
            for state in ('missing', 'empty'):
                with self.subTest(state=state):
                    if state == 'empty':
                        broken.mkdir()
                    result = subprocess.run(['bash', '-e', '-c', render(block, {})], cwd=root,
                                            env=dict(os.environ, REPO_BRANCH='fixture', REPO_URL='fixture-url'),
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('Invalid feed checkout: feeds/luci', result.stdout)
                    self.assertNotIn('Feed luci:', result.stdout)
