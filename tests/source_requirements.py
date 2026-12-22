"""Select the prepared W1700K tree, not the launcher's runtime scripts."""
import os
from pathlib import Path
import unittest


def prepared_source():
    value = os.environ.get('W1700K_PREPARED_SOURCE')
    if value is None:
        value = os.environ.get('OPENWRT_SOURCE')
        tools = os.environ.get('TEST_TOOLS')
        if tools and value == str(Path(tools) / 'openwrt-runtime'):
            value = None
    if not value:
        raise unittest.SkipTest('set W1700K_PREPARED_SOURCE to a prepared ImmortalWrt tree')
    source = Path(value)
    if not (source / '.config').is_file():
        raise ValueError(f'missing prepared ImmortalWrt configuration: {source}/.config')
    return source
