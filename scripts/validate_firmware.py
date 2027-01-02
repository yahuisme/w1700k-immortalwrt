#!/usr/bin/env python3
"""Validate the final build, before staging any release payload.

Field contract: official ImmortalWrt scripts/json_add_image_info.py,
include/image.mk and target/linux/airoha/image/an7581.mk.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

DEVICE = 'gemtek_w1700k-ubi'
FORBIDDEN_PACKAGES = ('usteer', 'luci-app-usteer', 'luci-i18n-usteer-zh-cn', 'sing-box')


def config_values(lines):
    # Index once, retaining duplicates and conflicting unset rows.
    selections = {}
    for line in lines:
        if line.startswith('CONFIG_') and '=' in line:
            symbol, _, value = line.partition('=')
        elif line.startswith('# CONFIG_') and line.endswith(' is not set'):
            symbol, value = line[2:].removesuffix(' is not set'), 'n'
        else:
            continue
        selections.setdefault(symbol, []).append(value)
    return selections


def check_config(text, requested):
    values = config_values(text.splitlines())
    for name, wanted in config_values(requested.splitlines()).items():
        actual = values.get(name, ['n'])
        if len(wanted) != 1 or actual != wanted:
            raise ValueError(f'{name} wanted {wanted}, got {actual}')


def _native_profile(lines, targets, distro, *, installer=False):
    if distro != 'immortalwrt':
        raise ValueError('unsupported distribution: ' + distro)
    image_name = f'{distro}-airoha-an7581-{DEVICE}-squashfs-sysupgrade.itb'
    selections = config_values(lines)

    def require(name, label, value='y', prefix='CONFIG_'):
        if selections.get(prefix + name) != [value]:
            raise ValueError(f'missing/duplicate required {label}: {name}')

    if installer:
        for name in ('TARGET_ROOTFS_INITRAMFS', 'PACKAGE_u-boot-an7581_gemtek_w1700k'):
            require(name, 'native installer dependency')
    for name in ('TARGET_airoha', 'TARGET_airoha_an7581', f'TARGET_airoha_an7581_DEVICE_{DEVICE}'):
        require(name, 'final target')
    require('TARGET_BOARD', 'final target', '"airoha"')
    require('TARGET_SUBTARGET', 'final target', '"an7581"')
    apps = ('airoha-fancontrol', 'airoha-flowsense', 'airoha-npu', 'wifi7', 'easymesh', 'homeproxy', 'wol', 'ttyd')
    applications = ('luci-base', 'luci-mod-system', 'luci-i18n-base-zh-cn',
                    'luci-app-package-manager', 'luci-theme-bootstrap') + tuple(
        pkg for app in apps for pkg in (f'luci-app-{app}', f'luci-i18n-{app}-zh-cn'))
    dependencies = ('curl', 'etherwake', 'ttyd', 'prplmesh-easymesh', 'sing-box-tiny', 'ip-full', 'fitblk', 'ubi-utils',
                    'kmod-nft-tproxy', 'kmod-tun',
                    'kmod-inet-diag', 'kmod-netlink-diag', 'apk-openssl', 'wpad-openssl',
                    'kmod-crypto-hw-eip93', 'kmod-crypto-cbc', 'kmod-br-netfilter', 'kmod-tcp-bbr')
    for label, names in (('application', applications), ('dependency', dependencies)):
        for name in names:
            require(name, label, prefix='CONFIG_PACKAGE_')
    if selections.get('CONFIG_LIBCURL_OPENSSL') != ['y'] or any(
            value in ('y', 'm') for backend in ('MBEDTLS', 'WOLFSSL', 'GNUTLS', 'NOSSL')
            for value in selections.get('CONFIG_LIBCURL_' + backend, ())):
        raise ValueError('unexpected libcurl TLS backend: expected OPENSSL')
    for package in FORBIDDEN_PACKAGES:
        if any(value in ('y', 'm') for value in selections.get('CONFIG_PACKAGE_' + package, ())):
            raise ValueError('Forbidden package: ' + package)
    for symbol in ('CONFIG_KERNEL_DEVMEM', 'CONFIG_BUSYBOX_CONFIG_DEVMEM', 'CONFIG_BUSYBOX_DEFAULT_DEVMEM'):
        if 'y' in selections.get(symbol, ()):
            raise ValueError('Forbidden option: ' + symbol)
    devices = [line for line in lines if re.match(r'CONFIG_TARGET_.*_DEVICE_.*=[ym]$', line)]
    if devices != [f'CONFIG_TARGET_airoha_an7581_DEVICE_{DEVICE}=y']:
        raise ValueError('final.config must select exactly the W1700K UBI device')
    images = list(targets.rglob('*sysupgrade*'))
    image = targets / 'airoha/an7581' / image_name
    profiles = targets / 'airoha/an7581/profiles.json'
    manifest = image.with_name(image_name.removesuffix('-squashfs-sysupgrade.itb') + '.manifest')
    required = dependencies + applications
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size == 0:
        raise ValueError('missing regular device manifest: ' + ' / '.join(required))
    packages = set()
    for line in manifest.read_text().splitlines():
        package, _, version = line.partition(' - ')
        if not package or not re.fullmatch(r'\S+', version) or package in packages:
            raise ValueError('invalid/duplicate manifest entry: ' + package)
        if package in FORBIDDEN_PACKAGES:
            raise ValueError('Forbidden package: ' + package)
        packages.add(package)
    for package in required:
        if package not in packages:
            raise ValueError('missing required manifest package: ' + package)
    if images != [image] or not image.is_file() or image.is_symlink() or image.stat().st_size == 0:
        raise ValueError('expected exactly one nonempty W1700K sysupgrade image')
    if profiles.is_symlink() or not profiles.is_file() or list(targets.rglob('profiles.json')) != [profiles]:
        raise ValueError('expected exactly one profiles.json for airoha/an7581')
    data = json.loads(profiles.read_text())
    if data['target'] != 'airoha/an7581' or set(data['profiles']) != {DEVICE}:
        raise ValueError('wrong target/device in profiles.json')
    profile = data['profiles'][DEVICE]
    if profile['supported_devices'] != ['gemtek,w1700k-ubi']:
        raise ValueError('wrong supported_devices')
    if not any(t.get('vendor') == 'Gemtek' and t.get('model') == 'W1700K'
               and t.get('variant') == 'UBI' for t in profile['titles']):
        raise ValueError('wrong device title')
    upgrades = [entry for entry in profile['images'] if entry.get('type') == 'sysupgrade'
                or 'sysupgrade' in entry.get('name', '')]
    if len(upgrades) != 1 or upgrades[0].get('name') != image_name or upgrades[0].get('type') != 'sysupgrade' or upgrades[0].get('filesystem') != 'squashfs':
        raise ValueError('wrong/duplicate sysupgrade metadata')
    commit = data.get('git_commit')
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('missing/invalid native source commit in profiles.json')
    revision = re.fullmatch(r'r[1-9][0-9]*-([0-9a-f]+)', data.get('version_code') or '')
    if data.get('version_number') != 'SNAPSHOT' or not revision or not commit.startswith(revision[1]):
        raise ValueError('invalid Snapshot revision in profiles.json')
    return image, profile, upgrades[0], commit


def _check_native_upgrade(measured, native):
    if type(native.get('size')) is not int or native['size'] != measured['size']:
        raise ValueError('image size differs from profiles.json')
    digest = native.get('sha256')
    if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', digest):
        raise ValueError('missing/invalid native image sha256')
    if measured['digest'] != 'sha256:' + digest.lower():
        raise ValueError('image digest differs from profiles.json')


def validate(config, targets, distro):
    image, _, native, _ = _native_profile(config.read_text().splitlines(), targets, distro)
    with image.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    measured = dict(name=image.name, size=image.stat().st_size, digest='sha256:' + actual)
    _check_native_upgrade(measured, native)
    return dict(version=1, images=[measured])


def finalize(config, targets, distro):
    """Accept all release bytes against native and installer-builder evidence."""
    try:
        from .firmware_images import collect
    except ImportError:
        from firmware_images import collect
    lines = config.read_text().splitlines()
    image, profile, native_upgrade, native_commit = _native_profile(lines, targets, distro, installer=True)
    prefix = f'{distro}-airoha-an7581-{DEVICE}-'
    names = [prefix + suffix + '.itb' for suffix in (
        'squashfs-sysupgrade', 'initramfs-installer', 'chainload-uboot')]
    entries = collect(targets, dict(target='airoha/an7581', images=names))
    accepted = {row['name']: row for row in entries}
    # Bind one measurement from the live inventory to both independent records.
    upgrade = accepted[image.name]
    _check_native_upgrade(upgrade, native_upgrade)
    chains = [row for row in profile['images']
              if row.get('type') == 'chainload-uboot.itb' or 'chainload-uboot' in row.get('name', '')]
    chain = accepted[names[2]]
    if (len(chains) != 1 or chains[0].get('name') != names[2]
            or chains[0].get('type') != 'chainload-uboot.itb'
            or type(chains[0].get('size')) is not int
            or chains[0]['size'] != chain['size'] or chain['size'] > 0x100000
            or not isinstance(chains[0].get('sha256'), str)
            or not re.fullmatch(r'[0-9a-fA-F]{64}', chains[0]['sha256'])
            or 'sha256:' + chains[0]['sha256'].lower() != chain['digest']):
        raise ValueError('chainloader differs from native profiles.json or exceeds 1 MiB')
    metadata = image.with_name('installer.json')
    if metadata.is_symlink() or not metadata.is_file():
        raise ValueError('missing regular installer.json')
    record = json.loads(metadata.read_text())
    if (not isinstance(record, dict) or type(record.get('version')) is not int
            or record['version'] != 1 or record.get('images') != [accepted[names[1]]]
            or record.get('payload') != upgrade
            # Python equality alone also accepts matching floats and booleans.
            or type(record['images'][0]['size']) is not int or type(record['payload']['size']) is not int):
        raise ValueError('installer metadata image/payload differs from accepted bytes')
    # Both records identify the firmware source, not the runner's recipe checkout.
    installer_commit = record.get('source')
    if not isinstance(installer_commit, str) or not re.fullmatch(r'[0-9a-f]{40}', installer_commit):
        raise ValueError('invalid installer source commit')

    if installer_commit != native_commit:
        raise ValueError('installer source commit differs from native profiles.json')
    recovery = record.get('recovery')
    recovery_name = prefix + 'initramfs-recovery.itb'
    if (not isinstance(recovery, dict) or set(recovery) != {'name', 'size', 'digest'}
            or recovery.get('name') != recovery_name
            or type(recovery.get('size')) is not int or recovery['size'] <= 0
            or not re.fullmatch(r'sha256:[0-9a-f]{64}', str(recovery.get('digest')))):
        raise ValueError('invalid embedded recovery evidence')
    # The builder verifies embedded recovery and outer native recovery->installer
    # mapping before writing this record. Native recovery is not a release asset.
    return dict(version=1, images=entries)


if __name__ == '__main__':
    if sys.argv[1] == '--check-config':
        check_config(Path('.config').read_text(), Path(sys.argv[2]).read_text())
        sys.exit(0)
    installer = '--installer' in sys.argv
    if installer:
        sys.argv.remove('--installer')
    validator = finalize if installer else validate
    accepted = validator(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
    if len(sys.argv) == 5:
        Path(sys.argv[4]).write_text(json.dumps(accepted, indent=2) + '\n')
