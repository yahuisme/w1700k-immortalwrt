#!/usr/bin/env python3
"""Shared structural and integrity checks for the W1700K payload."""
import hashlib
import json
import lzma
import stat
import sys
from pathlib import Path
import struct
import zlib

import libfdt

CHAINLOADER_LOAD = 0x80200000
CHAINLOADER_FDT = 0x82000000
# The native Recovery has only 62 MiB before the NPU's no-map reservation.
RECOVERY_LOAD = 0x80200000
RECOVERY_WINDOW = 0x84000000 - RECOVERY_LOAD
# Place the outer Installer above the TFTP source and both trees' reservations.
INSTALLER_LOAD = 0xA0000000
FITBLK_PAGE_SIZE = 4096  # W1700K's arm64 kernel page size, not the NAND page size.
CHAINLOADER_BOOTM_LEN = 128 * 1024 * 1024  # SYS_BOOTM_LEN for Airoha ARM64 U-Boot.

def verify_fit(path, *, kind='sysupgrade'):
    """Check all hashes and the references required by this image's role."""
    _verify_fit(path, kind)


def _verify_chainloader(kernel, dtb):
    # Native an7581-chainloader ships the same DTB in the FIT and at the
    # end of u-boot.bin. Check both: the latter controls DRAM discovery.
    raw = bytearray(dtb)
    if libfdt.fdt_check_full(raw, len(raw)) != 0:
        raise ValueError('Invalid Chainloader DTB')
    board = libfdt.Fdt(raw)
    memory = [node for node in _children(board, 0)
              if board.getprop(node, 'device_type', quiet=(libfdt.NOTFOUND,)) == b'memory\0']
    if (memory != [board.path_offset('/memory@80000000')]
            or board.getprop(0, '#address-cells').as_uint32() != 2
            or board.getprop(0, '#size-cells').as_uint32() != 2
            or board.getprop(memory[0], 'reg') != struct.pack('>QQ', 0x80000000, 0x80000000)
            or board.getprop(board.path_offset('/chosen'), 'linux,usable-memory-range')
            != struct.pack('>QQ', 0x80200000, 0x7fe00000)):
        raise ValueError('Invalid Chainloader DRAM layout')
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 << 20)
        binary = decoder.decompress(kernel, max_length=CHAINLOADER_FDT - CHAINLOADER_LOAD)
    except lzma.LZMAError as error:
        raise ValueError('Invalid Chainloader LZMA stream') from error
    if not decoder.eof or decoder.unused_data or len(binary) <= len(raw) or not binary.endswith(raw):
        raise ValueError('Invalid Chainloader control DTB or image size')


def _verify_fit(path, kind, *, embedded=False):
    if kind not in ('sysupgrade', 'recovery', 'installer', 'chainloader'):
        raise ValueError('Unsupported FIT role')
    data = bytearray(Path(path).read_bytes())
    if libfdt.fdt_check_full(data, len(data)) != 0:
        raise ValueError('Invalid FIT device tree layout')
    try:
        tree = libfdt.Fdt(data)
        if tree.version() != 17:
            raise ValueError('Unsupported FIT device tree version')
        payload_end = len(data)
        # fwtool appends size-delimited metadata/signature records. Exclude all
        # of them from component ranges; fwtool itself checks their CRC later.
        while payload_end >= 16 and data[payload_end - 16:payload_end - 12] == b'FWx0':
            trailer_size = struct.unpack_from('>I', data, payload_end - 4)[0]
            if trailer_size < 16 or trailer_size > payload_end:
                raise ValueError('Invalid FIT fwtool trailer range')
            payload_end -= trailer_size
        if tree.totalsize() > payload_end:
            raise ValueError('Invalid FIT device tree range')
        images = tree.path_offset('/images')
        image_nodes = {tree.get_name(node): node for node in _children(tree, images)}
        configurations = tree.path_offset('/configurations')
        default = _strings(tree, configurations, 'default', single=True)[0]
        configs = {tree.get_name(node): node for node in _children(tree, configurations)}
        # The vendor loader boots the Chainloader's default, while the
        # Chainloader uses bootm ...#config-1 for every Linux image.
        expected_default = 'conf-uboot' if kind == 'chainloader' else 'config-1'
        if default != expected_default or default not in configs:
            raise ValueError('Invalid FIT default configuration')
        boot_config = tree.subnode_offset(configurations, default)
        if boot_config != configs[default]:
            raise ValueError('Ambiguous FIT default configuration')
        compression = 'gzip' if kind == 'sysupgrade' else 'lzma'
        filesystems = set()
        selected_kernel = selected_fdt = None
        for config in configs.values():
            for property_name, expected_type in [('kernel', 'kernel'), ('fdt', 'flat_dt')]:
                reference = _strings(tree, config, property_name, single=True)[0]
                if reference not in image_nodes or _strings(tree, image_nodes[reference], 'type', single=True)[0] != expected_type:
                    raise ValueError(f'Invalid FIT {property_name} reference')
                if property_name == 'kernel':
                    if tree.getprop(image_nodes[reference], 'compression',
                                    quiet=(libfdt.NOTFOUND,)) != compression.encode() + b'\0':
                        raise ValueError('Invalid FIT kernel compression: expected ' + compression)
                    if config == boot_config:
                        boot_kernel = tree.subnode_offset(images, reference)
                        if boot_kernel != image_nodes[reference]:
                            raise ValueError('Ambiguous FIT boot kernel reference')
                        if embedded or kind == 'chainloader':
                            selected_kernel = boot_kernel
                elif config == boot_config and kind == 'chainloader':
                    selected_fdt = tree.subnode_offset(images, reference)
                    if selected_fdt != image_nodes[reference] or _strings(
                            tree, selected_fdt, 'compression', single=True) != ['none']:
                        raise ValueError('Invalid FIT Chainloader FDT reference or compression')
                    if tree.getprop(selected_fdt, 'load', quiet=(libfdt.NOTFOUND,)) != struct.pack('>I', CHAINLOADER_FDT):
                        raise ValueError('Invalid Chainloader FDT load address')
            if tree.getprop(config, 'ramdisk', quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND:
                # The outer installer is verified via its built-in archive;
                # a separate ramdisk must not override any of that rootfs.
                ramdisk = _strings(tree, config, 'ramdisk', single=True)[0]
                if (kind != 'recovery' or embedded or ramdisk not in image_nodes or
                        _strings(tree, image_nodes[ramdisk], 'type', single=True)[0] != 'ramdisk'):
                    raise ValueError('Invalid FIT ramdisk reference')
            if config == boot_config:
                if kind in ('installer', 'recovery') and tree.getprop(
                        boot_kernel, 'arch', quiet=(libfdt.NOTFOUND,)) != b'arm64\0':
                    raise ValueError('Invalid FIT kernel architecture: expected arm64')
                expected_load = {'installer': INSTALLER_LOAD, 'recovery': RECOVERY_LOAD}.get(kind)
                for address in ('load', 'entry'):
                    cells = tree.getprop(boot_kernel, address, quiet=(libfdt.NOTFOUND,))
                    if kind == 'chainloader' and cells != struct.pack('>I', CHAINLOADER_LOAD):
                        raise ValueError(f'Invalid Chainloader kernel {address} address')
                    if expected_load is not None and cells != struct.pack('>I', expected_load):
                        raise ValueError(f'Invalid FIT kernel {address} address for {kind.title()}')
                    if cells == -libfdt.NOTFOUND or len(cells) not in (4, 8):
                        raise ValueError(f'Invalid FIT kernel {address} address')
            if kind == 'sysupgrade':
                loadables = _strings(tree, config, 'loadables')
                if any(reference not in image_nodes for reference in loadables):
                    raise ValueError('Invalid FIT loadables reference')
                rootfs = {image_nodes[reference] for reference in loadables
                          if _strings(tree, image_nodes[reference], 'type', single=True) == ['filesystem']}
                if not rootfs:
                    raise ValueError('Missing FIT rootfs loadable')
                filesystems.update(rootfs)
            elif tree.getprop(config, 'loadables', quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND:
                raise ValueError('Unexpected FIT loadables for ' + kind)
        compressed = dtb = None
        for image in image_nodes.values():
            # getprop's NOTFOUND sentinel also supports older runner libfdt versions.
            component = tree.getprop(image, 'data', quiet=(libfdt.NOTFOUND,))
            inline = component != -libfdt.NOTFOUND
            position = tree.getprop(image, 'data-position', quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND
            offset = tree.getprop(image, 'data-offset', quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND
            if inline:
                if position or offset or tree.getprop(image, 'data-size', quiet=(libfdt.NOTFOUND,)) != -libfdt.NOTFOUND:
                    raise ValueError('Ambiguous FIT component data')
                if image in filesystems:
                    raise ValueError('FIT filesystem must use external data for fitblk')
                if not component:
                    raise ValueError('Empty FIT component data')
            else:
                if position == offset:
                    raise ValueError('Ambiguous or missing FIT component data location')
                size = tree.getprop(image, 'data-size').as_uint32()
                if position:
                    start = tree.getprop(image, 'data-position').as_uint32()
                else:
                    start = ((tree.totalsize() + 3) & ~3) + tree.getprop(image, 'data-offset').as_uint32()
                if size == 0 or start < tree.totalsize() or start + size > payload_end:
                    raise ValueError('Invalid FIT component data range')
                # U-Boot rounds totalsize to 4 bytes for data-offset, but
                # fitblk uses the raw totalsize. Require both to see the
                # same page-aligned filesystem and page-multiple length.
                if image in filesystems and (start % FITBLK_PAGE_SIZE or size % FITBLK_PAGE_SIZE
                                             or (offset and tree.totalsize() % 4)):
                    raise ValueError('Invalid FIT filesystem page alignment for fitblk')
                component = memoryview(data)[start:start + size]
            hashes = [node for node in _children(tree, image) if tree.get_name(node).startswith('hash')]
            if not hashes:
                raise ValueError('Missing FIT component hash')
            for node in hashes:
                algorithm = _strings(tree, node, 'algo', single=True)[0]
                if algorithm not in {'crc32', 'sha1', 'sha256'}:
                    raise ValueError('Unsupported FIT hash algorithm')
                if algorithm == 'crc32':
                    digest = struct.pack('>I', zlib.crc32(component))
                else:
                    digest = hashlib.new(algorithm, component).digest()
                if digest != tree.getprop(node, 'value'):
                    raise ValueError('FIT component hash mismatch')
            if image == selected_kernel and (inline or not embedded):
                compressed = component
            if image == selected_fdt:
                dtb = component
            del component
        if kind == 'chainloader':
            _verify_chainloader(compressed, dtb)
        if embedded and compressed is None:
            raise ValueError('FIT installer kernel must use inline data')
        return compressed
    except (libfdt.FdtException, struct.error) as error:
        raise ValueError(f'Invalid FIT: {error}') from error


def verify_embedded(path, expected, *, recovery=False):
    """Verify frozen inputs in the boot-selected, built-in initramfs."""
    # Keep only the already-hashed inline kernel, not either whole FIT buffer.
    role = 'Recovery' if recovery else 'Installer'
    limit = min(RECOVERY_WINDOW, CHAINLOADER_BOOTM_LEN) if recovery else CHAINLOADER_BOOTM_LEN
    compressed = _verify_fit(path, role.lower(), embedded=True)
    try:
        # Read one byte past the boot budget so an exact fit can reach EOF.
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
        data = decoder.decompress(compressed, max_length=limit + 1)
        del compressed
    except lzma.LZMAError as error:
        raise ValueError('Invalid installer kernel compression') from error
    if len(data) > limit:
        raise ValueError(f'{role} expanded kernel exceeds Chainloader boot limit')
    if not decoder.eof:
        raise ValueError('Truncated installer kernel compression')

    # booti_setup can relocate an ARM64 Image despite correct FIT addresses.
    # Require zero text_offset and the physical placement flag (bit 3).
    if len(data) < 64 or data[56:60] != b'ARMd':
        raise ValueError(f'Invalid ARM64 {role} header')
    offset, span, flags = struct.unpack_from('<QQQ', data, 8)
    if offset or not flags & 8 or not len(data) <= span <= limit:
        raise ValueError(f'Invalid ARM64 {role} placement or memory span')

    def header_at(position, *, scanning=False):
        header = data[position + 6:position + 110]
        magic = data[position:position + 6]
        if (position % 4 or not (magic == b'070701' or scanning and magic == b'070702')
                or len(header) != 104 or any(c not in b'0123456789abcdefABCDEF' for c in header)):
            raise ValueError('Invalid newc header')
        fields = [int(header[i:i + 8], 16) for i in range(0, 104, 8)]
        namesize = fields[11]
        if not 0 < namesize <= 4096 or position + 110 + namesize > len(data):
            raise ValueError('Invalid newc filename range')
        name = data[position + 110:position + 110 + namesize]
        if name[-1:] != b'\0' or b'\0' in name[:-1]:
            raise ValueError('Invalid newc filename terminator')
        name = name[:-1].decode('utf-8').removeprefix('./')
        body = (position + 110 + namesize + 3) & ~3
        if body + fields[6] > len(data):
            raise ValueError('Invalid newc data range')
        return fields, name, body

    # Linux also unpacks CRC cpio. Ignore kernel literals, not extra archives.
    def find_archive(offset):
        while (pos := data.find(b'07070', offset)) >= 0:
            try:
                header_at(pos, scanning=True)
                return pos
            except ValueError:
                offset = pos + 1
        return -1

    start = find_archive(0)
    if start < 0:
        raise ValueError('Missing embedded installer archive')
    if not data.startswith(b'070701', start):
        raise ValueError('Expected native newc installer archive')
    entries, position = {}, start
    parents = {str(parent) for name in expected for parent in Path(name).parents}
    ready_parents = {'.'}  # Linux starts with a root even without a newc root record.
    frozen_identities, hardlinks, seen = {}, set(), set()
    while True:
        fields, name, position = header_at(position)
        mode, size = fields[1], fields[6]
        if name == 'TRAILER!!!':
            break
        # Validate after recognizing the archive: an unsafe first member must
        # not be skipped as a kernel string literal. Allow the native root
        # directory and one leading ./, but never filesystem path aliases.
        if name in ('', '.') and stat.S_ISDIR(mode):
            name = '.'
        elif any(part in ('', '.', '..') for part in name.split('/')):
            raise ValueError('Invalid embedded newc path: ' + name)
        # Inspect the actual archive as well as the staging APK inventory.
        # The embedded formal sysupgrade is opaque here and retains Wi-Fi.
        if (name.startswith('lib/firmware/mediatek/mt7996/') or
                (name.startswith('lib/modules/') and name.rsplit('/', 1)[-1].startswith(
                    ('mt7996', 'mt76', 'mac80211.', 'cfg80211.')))):
            raise ValueError('Unexpected wireless file in wired initramfs: ' + name)
        if recovery and name in ('installer', 'lib/preinit/00_installer'):
            raise ValueError('Recovery contains installer entrypoint')
        if name in seen:
            raise ValueError('Duplicate embedded newc path: ' + name)
        seen.add(name)
        # A digest at the expected spelling proves nothing if its parent is a
        # symlink/non-directory, or a directory body that Linux skips entirely.
        if name in parents and (not stat.S_ISDIR(mode) or size):
            raise ValueError('Non-directory embedded input parent: ' + name)
        # Linux neither creates missing ancestors nor retries earlier children.
        # Track only the frozen ancestor chain, not unrelated rootfs paths.
        if name in parents or name in expected:
            if any(str(parent) not in ready_parents for parent in Path(name).parents):
                raise ValueError('Missing/late embedded input parent: ' + name)
            if name in parents:
                ready_parents.add(name)
        # Linux groups hardlinks by device, inode and file type. Keep frozen
        # identities disjoint even from inconsistent nlink declarations; do not
        # reject normal hardlink groups elsewhere in the native rootfs.
        identity = (fields[7], fields[8], fields[0], stat.S_IFMT(mode))
        if fields[4] >= 2:
            hardlinks.add(identity)
            if identity in frozen_identities:
                raise ValueError('Hardlink aliases embedded input: ' + frozen_identities[identity])
        if name in expected:
            if name in entries or not stat.S_ISREG(mode):
                raise ValueError('Duplicate/nonregular embedded input: ' + name)
            if fields[4] != 1:
                raise ValueError('Hardlinked embedded input: ' + name)
            if identity in hardlinks:
                raise ValueError('Hardlink aliases embedded input: ' + name)
            frozen_identities[identity] = name
            if name in ('installer/install.sh', 'lib/preinit/00_installer', 'www/cgi-bin/luci') and not mode & 0o111:
                raise ValueError('Nonexecutable embedded entrypoint: ' + name)
            entries[name] = 'sha256:' + hashlib.sha256(memoryview(data)[position:position + size]).hexdigest()
        position = (position + size + 3) & ~3
    if entries != expected:
        raise ValueError('Embedded installer input differs from frozen bytes')
    # The native producer uses one archive. Reject any additional valid archive
    # after its trailer rather than accepting later path replacements.
    if find_archive(position) >= 0:
        raise ValueError('Unexpected additional initramfs archive')


def verify_metadata(metadata):
    """Require exact board identity and typed fwtool compatibility metadata."""
    if not isinstance(metadata, dict):
        raise ValueError('Invalid metadata object')
    for name in ['supported_devices', 'new_supported_devices']:
        if name in metadata:
            value = metadata[name]
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError(f'Invalid metadata {name}: expected device list of strings')
    if metadata.get('compat_version') != '2.0':
        raise ValueError('Metadata compat_version mismatch')
    # Native fwtool consumers select this list for compatibility versions >1.0.
    if 'gemtek,w1700k-ubi' not in metadata.get('new_supported_devices', []):
        raise ValueError('Metadata new_supported_devices device mismatch')
    version = metadata.get('version')
    if not isinstance(version, dict):
        raise ValueError('Invalid metadata version object')
    for name, expected in [('target', 'airoha/an7581'), ('board', 'gemtek_w1700k-ubi')]:
        if version.get(name) != expected:
            raise ValueError(f'Metadata {name} mismatch')


def _strings(tree, node, name, *, single=False):
    value = bytes(tree.getprop(node, name))
    if not value.endswith(b'\0'):
        raise ValueError(f'Invalid FIT {name} string')
    strings = value[:-1].split(b'\0')
    if any(not item or b'/' in item for item in strings) or (single and len(strings) != 1):
        raise ValueError(f'Invalid FIT {name} string')
    try:
        return [item.decode('ascii') for item in strings]
    except UnicodeDecodeError as error:
        raise ValueError(f'Invalid FIT {name} string') from error


def _children(tree, parent):
    seen = set()
    node = tree.first_subnode(parent, quiet=(libfdt.NOTFOUND,))
    while node >= 0:
        name = tree.get_name(node)
        if name in seen:
            raise ValueError('Duplicate FIT node: ' + name)
        seen.add(name)
        yield node
        node = tree.next_subnode(node, quiet=(libfdt.NOTFOUND,))


def main():
    if len(sys.argv) != 3:
        print(f'usage: {sys.argv[0]} IMAGE METADATA_JSON', file=sys.stderr)
        return 1
    try:
        verify_fit(sys.argv[1])
        try:
            metadata = json.loads(Path(sys.argv[2]).read_text())
        except (ValueError, UnicodeError) as error:
            raise ValueError(f'Invalid metadata JSON: {error}') from error
        verify_metadata(metadata)
    except (ValueError, OSError) as error:
        print(f'Payload verification failed: {error}', file=sys.stderr)
        return 1
    print('Verified FIT components and W1700K metadata')
    return 0


if __name__ == '__main__':
    sys.exit(main())
