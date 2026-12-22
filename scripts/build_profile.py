#!/usr/bin/env python3
"""Load the checked-in build contract shared by CI helpers."""
import json
import os
from pathlib import Path


def load(profile=None):
    # Runner helpers use the checked-out profile, even when DK_PROFILE names
    # a container-only mount. In /cache-scripts that checkout is absent, so
    # container helpers use the explicitly mounted DK_PROFILE instead.
    profile = Path(profile or os.environ.get('DK_PROFILE') or Path(__file__).resolve().parents[1] / 'user/default')
    if not (profile / 'build.json').is_file() and os.environ.get('DK_PROFILE'):
        profile = Path(os.environ['DK_PROFILE'])
    data = json.loads((profile / 'build.json').read_text())
    if (data['system'], data['device']) != ('immortalwrt', 'W1700K'):
        raise ValueError('unsupported build system/device')
    if data['target'] != 'airoha/an7581':
        raise ValueError('invalid target')
    # The installer unpacks these roles in profile order, never by a loose glob.
    roles = ('squashfs-sysupgrade', 'initramfs-installer', 'chainload-uboot')
    if data['images'] != [f'immortalwrt-airoha-an7581-gemtek_w1700k-ubi-{role}.itb' for role in roles]:
        raise ValueError('unexpected release image names or order')
    if set(data['cache_prefix']) != {'tc', 'cc', 'dl'} or any(not v for v in data['cache_prefix'].values()):
        raise ValueError('incomplete cache namespaces')
    return data
