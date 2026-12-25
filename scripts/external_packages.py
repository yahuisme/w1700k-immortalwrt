#!/usr/bin/env python3
"""Install signed upstream APKs through the native rootfs package manager."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


REPOSITORIES = {
    'eamonxg': {
        'url': 'https://openwrt.eamonxg.fun/snapshots/apk',
        'key': 'https://openwrt.eamonxg.fun/eamonxg.pem',
        'key_sha256': 'b1ca40fd0362f7975e67d328d20a06e5e33a83bfa397cd3dc66251c05bef9354',
        'packages': ['luci-theme-aurora', 'luci-app-aurora-config', 'luci-i18n-aurora-config-zh-cn'],
    },
}
ARCH = 'aarch64_cortex-a53'


def replace_once(path, old, new):
    text = path.read_text()
    if new in text:
        return
    if text.count(old) != 1:
        raise ValueError(f'Unsupported upstream assembly boundary: {path}')
    path.write_text(text.replace(old, new, 1))


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def runtime_feeds():
    return ''.join(f'@{tag} {repo["url"]}/packages.adb\n' for tag, repo in REPOSITORIES.items())


def prepare(root):
    root = Path(root).resolve()
    packages = ' '.join(f'{p}@{tag}' for tag, repo in REPOSITORIES.items() for p in repo['packages'])
    repositories = ' '.join('--repository-config "@' + tag + ' file://$(TOPDIR)/.external-packages/' +
                            tag + '/packages.adb"' for tag in REPOSITORIES)
    put(root, '.external-packages.mk', 'EXTERNAL_PACKAGES:=' + packages + '\n' +
        'EXTERNAL_REPOSITORIES:=' + repositories + '\n')
    # Both package/install and per-device add/del call this shared helper.
    replace_once(root / 'include/rootfs.mk', 'apk = \\\n',
                 'include $(TOPDIR)/.external-packages.mk\n\napk = \\\n')
    replace_once(root / 'include/rootfs.mk',
                 '\t--keys-dir $(if $(APK_KEYS),$(APK_KEYS),$(TOPDIR)) \\\n',
                 '\t--keys-dir $(TOPDIR)/.external-packages/keys \\\n'
                 '\t--no-network $(EXTERNAL_REPOSITORIES) \\\n')
    replace_once(root / 'package/Makefile',
                 '\t\t$$(cat $(TMP_DIR)/apk_install_list)\n',
                 '\t\t$$(cat $(TMP_DIR)/apk_install_list) $(EXTERNAL_PACKAGES)\n')
    replace_once(root / 'package/Makefile',
                 '$(curdir)/install: $(TMP_DIR)/.build $(curdir)/merge $(curdir)/merge-index\n',
                 '$(curdir)/aurora-snapshot: FORCE $(TMP_DIR)/.build $(curdir)/merge-index\n'
                 '\tpython3 /cache-scripts/external_packages.py snapshot $(TOPDIR) $(STAGING_DIR_HOST)/bin/apk\n\n'
                 '$(curdir)/install: $(curdir)/aurora-snapshot\n'
                 '$(curdir)/install: $(TMP_DIR)/.build $(curdir)/merge $(curdir)/merge-index\n')
    replace_once(root / 'package/Makefile',
                 '\tcat $(PACKAGE_DIR_ALL)/packages.adb $(TOPDIR)/.config $(STAGING_DIR_HOST)/bin/apk ',
                 '\tcat $(TOPDIR)/.external-packages.mk $(TOPDIR)/.external-packages/eamonxg/packages.adb '
                 '$(PACKAGE_DIR_ALL)/packages.adb $(TOPDIR)/.config $(STAGING_DIR_HOST)/bin/apk ')
    replace_once(root / 'include/rootfs.mk',
                 '\t$(call mklibs,$(1))\n',
                 '\t$(call mklibs,$(1))\n'
                 '\tpython3 /cache-scripts/external_packages.py verify-root $(1) $(TOPDIR)/.external-packages/provenance.json\n')
    # Runtime entries are editable by LuCI and contain no builder paths.
    put(root, 'files/etc/apk/repositories.d/customfeeds.list', runtime_feeds())


def download(url, path):
    subprocess.run(['curl', '-fL', '--retry', '3', '--connect-timeout', '20',
                    '--max-time', '180', '--output', str(path), url], check=True)


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def snapshot(root, apk, repositories=None):
    root, apk = Path(root).resolve(), str(Path(apk).resolve())
    repositories = repositories or REPOSITORIES
    destination = root / '.external-packages'
    # Even an early config failure must invalidate the previous build record.
    # Never follow a replaced/symlinked provenance directory while doing so.
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError('Invalid external package provenance directory')
    if destination.is_dir():
        (destination / 'provenance.json').unlink(missing_ok=True)
    config = (root / '.config').read_text()
    for symbol, expected in (('USE_APK', 'y'), ('TARGET_ARCH_PACKAGES', f'"{ARCH}"')):
        values = re.findall(rf'^(?:CONFIG_{symbol}=(.*)|# CONFIG_{symbol} is not set)$', config, re.M)
        if values != [expected]:
            raise ValueError('Aurora APK feed requires APK and ' + ARCH)
    destination.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='external-apk-', dir=root) as directory:
        stage = Path(directory)
        keys = stage / 'keys'
        keys.mkdir()
        (stage / 'resolver').mkdir()
        # Only rootfs assembly needs the native build key.
        for key in root.glob('*.pem'):
            if 'PRIVATE KEY' not in key.read_text():
                shutil.copyfile(key, keys / key.name)
        rows, feeds = [], []
        for tag, repo in repositories.items():
            vendor = stage / ('keys-' + tag)
            vendor.mkdir()
            key = vendor / (tag + '.pem')
            download(repo['key'], key)
            key_sha256 = digest(key)
            if key_sha256 != repo['key_sha256']:
                raise ValueError('Upstream signing key changed: ' + tag)
            mirror = stage / tag
            mirror.mkdir()
            index = mirror / 'packages.adb'
            download(repo['url'] + '/packages.adb', index)
            command = [apk, '--root', str(stage / 'resolver'), '--keys-dir', str(vendor),
                       '--arch', ARCH, '--repositories-file', '/dev/null', '--no-cache', '--no-logfile']
            subprocess.run(command + ['verify', str(index)], check=True)
            data = json.loads(subprocess.check_output(command + ['adbdump', '--format', 'json', str(index)], text=True))
            selected = []
            for name in repo['packages']:
                matches = [p for p in data['packages'] if p['name'] == name]
                if len(matches) != 1 or matches[0]['arch'] not in (ARCH, 'noarch'):
                    raise ValueError('Unavailable or wrong-architecture APK: ' + name)
                metadata = matches[0]
                filename = name + '-' + metadata['version'] + '.apk'
                if '/' in filename or not re.fullmatch(r'[A-Za-z0-9_.+~\-]+\.apk', filename):
                    raise ValueError('Invalid APK filename: ' + filename)
                download(repo['url'] + '/' + filename, mirror / filename)
                selected.append(dict(name=name, version=metadata['version'], arch=metadata['arch'],
                                     repository=tag, filename=filename,
                                     sha256=digest(mirror / filename)))
            # Fetch through the original signed index verifies package identity and
            # data hashes too, including upstream APKs that are not individually signed.
            verified = stage / ('verified-' + tag)
            verified.mkdir()
            subprocess.run(command + ['--repository', mirror.as_uri() + '/packages.adb',
                                      '--no-network', 'fetch', '--output', str(verified), *repo['packages']], check=True)
            for row in selected:
                if digest(verified / row['filename']) != row['sha256']:
                    raise ValueError('APK byte verification failed: ' + row['name'])
            rows.extend(selected)
            shutil.copyfile(key, keys / key.name)
            feeds.append(dict(name=tag, url=repo['url'], index_sha256=digest(index),
                              key_sha256=key_sha256))
        record = dict(version=1, architecture=ARCH, repositories=feeds, packages=rows)
        # Publish only a complete, verified snapshot. Every device uses these bytes.
        for name in [*repositories, 'keys']:
            target = destination / name
            if target.exists():
                shutil.rmtree(target)
            shutil.move(str(stage / name), target)
        for tag in repositories:
            key = destination / 'keys' / (tag + '.pem')
            target = root / 'files/etc/apk/keys' / key.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(key, target)
        (destination / 'provenance.json').write_text(json.dumps(record, indent=2) + '\n')


def verify_root(root, provenance):
    root = Path(root)
    record = json.loads(Path(provenance).read_text())
    packages = [(row['repository'], row['name']) for row in record['packages']]
    tags = [row['name'] for row in record['repositories']]
    if (sorted(packages) != sorted((tag, name) for tag, repo in REPOSITORIES.items() for name in repo['packages'])
            or sorted(tags) != sorted(REPOSITORIES)):
        raise ValueError('Incomplete or ambiguous external APK provenance')
    installed = {}
    for block in (root / 'lib/apk/db/installed').read_text().split('\n\n'):
        if not block:
            continue
        fields = [line for line in block.splitlines() if line.startswith(('P:', 'V:'))]
        identity = {line[0]: line[2:] for line in fields}
        name, version = identity.get('P'), identity.get('V')
        if len(fields) != 2 or not name or not version or name in installed:
            raise ValueError('Invalid package identity in installed APK database: ' + str(name))
        installed[name] = version
    world = (root / 'etc/apk/world').read_text().splitlines()
    for row in record['packages']:
        if installed.get(row['name']) != row['version']:
            raise ValueError('Missing or wrong official APK version: ' + row['name'])
        if row['name'] + '@' + row['repository'] not in world:
            raise ValueError('Missing updatable tagged world constraint: ' + row['name'])
    feeds = (root / 'etc/apk/repositories.d/customfeeds.list').read_bytes()
    if b'file://' in feeds:
        raise ValueError('Build-only repository leaked into firmware')
    # This file is generated at build time. Require its native syntax exactly;
    # a malformed earlier line can prevent APK loading later valid entries.
    if feeds != runtime_feeds().encode():
        raise ValueError('Missing runtime repository or noncanonical generated feed')
    for feed in record['repositories']:
        tag = feed['name']
        installed_key = digest(root / 'etc/apk/keys' / (tag + '.pem'))
        if not (installed_key == feed['key_sha256'] == REPOSITORIES[tag]['key_sha256']):
            raise ValueError('Missing or wrong runtime signing key: ' + tag)
    return installed


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        prepare(sys.argv[2])
    elif sys.argv[1] == 'snapshot':
        snapshot(*sys.argv[2:])
    elif sys.argv[1] == 'verify-root':
        verify_root(*sys.argv[2:])
    else:
        sys.exit('Unknown external package operation')
