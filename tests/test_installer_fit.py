"""Private FIT probes; dtc/mkimage create test containers, not firmware."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(Path(__file__).parent / 'installer'))


class InstallerFit(unittest.TestCase):
    def test_outer_installer_must_not_select_a_separate_ramdisk(self):
        from installer_payload import verify_embedded, verify_fit
        from installer_fit_fixture import make_fit
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            image.write_bytes(make_fit(tmp, external=False, kind='installer'))
            verify_fit(image, kind='installer')
            for external in (False, True):
                with self.subTest(external=external):
                    image.write_bytes(make_fit(tmp, external=external, kind='recovery', ramdisk=True))
                    verify_fit(image, kind='recovery')
                    with self.assertRaisesRegex(ValueError, 'FIT.*ramdisk'):
                        verify_fit(image, kind='installer')
                    with self.assertRaisesRegex(ValueError, 'FIT.*ramdisk'):
                        verify_embedded(image, {}, recovery=True)

    def test_chainloader_requires_two_gib_and_matching_control_dtb(self):
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            for external in (False, True):
                def build(**kwargs):
                    image.write_bytes(make_fit(tmp, kind='chainloader', external=external, **kwargs))
                build()
                verify_fit(image, kind='chainloader')
                build(dram_size=8 << 30)
                with self.assertRaisesRegex(ValueError, 'DRAM'):
                    verify_fit(image, kind='chainloader')
                build(kernel=(Path(tmp) / 'kernel.bin').read_bytes())
                with self.assertRaisesRegex(ValueError, 'control DTB'):
                    verify_fit(image, kind='chainloader')

    def test_chainloader_uses_the_verified_load_window(self):
        import libfdt
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            data = make_fit(tmp, kind='chainloader', external=False)
            image.write_bytes(data)
            verify_fit(image, kind='chainloader')
            for component, field, value in (('kernel-1', 'load', 0x81000000),
                                             ('kernel-1', 'entry', 0x80200004),
                                             ('fdt-1', 'load', 0x81000000),
                                             ('fdt-1', 'load', None)):
                with self.subTest(component=component, field=field, value=value):
                    tree = libfdt.Fdt(data)
                    node = tree.path_offset('/images/' + component)
                    if value is None:
                        tree.delprop(node, field)
                    else:
                        tree.setprop_u32(node, field, value)
                    image.write_bytes(tree.as_bytearray())
                    with self.assertRaisesRegex(ValueError, 'Chainloader.*address'):
                        verify_fit(image, kind='chainloader')

    def test_temporary_and_chainloader_fit_roles(self):
        import installer_payload as helper
        import libfdt
        from installer_fit_fixture import make_fit
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            data = make_fit(Path(tmp), external=False)
            image.write_bytes(make_fit(Path(tmp)))
            helper.verify_fit(image)
            for role in ('chainloader', 'recovery'):
                with self.subTest(role=role), self.assertRaisesRegex(ValueError, 'FIT.*(configuration|loadables|compression)'):
                    helper.verify_fit(image, kind=role)
            tree = libfdt.Fdt(data)
            tree.resize(len(data) + 1024)
            config = tree.path_offset('/configurations/config-1')
            tree.delprop(config, 'loadables')
            tree.setprop_str(config, 'ramdisk', 'rootfs-1')
            tree.setprop_str(tree.path_offset('/images/rootfs-1'), 'type', 'ramdisk')
            tree.setprop_str(tree.path_offset('/images/kernel-1'), 'compression', 'lzma')
            image.write_bytes(tree.as_bytearray())
            helper.verify_fit(image, kind='recovery')
            with self.assertRaises(ValueError):
                helper.verify_fit(image)
            tree.delprop(tree.path_offset('/configurations/config-1'), 'ramdisk')
            tree.del_node(tree.path_offset('/images/rootfs-1'))
            image.write_bytes(tree.as_bytearray())
            helper.verify_fit(image, kind='recovery')
            # The first-stage vendor U-Boot uses the Chainloader's default,
            # but the Chainloader asks for config-1 on both Linux initramfs FITs.
            tree = libfdt.Fdt(make_fit(tmp, kind='chainloader', external=False))
            tree.resize(tree.totalsize() + 1024)
            image.write_bytes(tree.as_bytearray())
            helper.verify_fit(image, kind='chainloader')
            with self.assertRaisesRegex(ValueError, 'FIT.*configuration'):
                helper.verify_fit(image, kind='recovery')
            tree.setprop_str(tree.path_offset('/configurations/conf-uboot'), 'ramdisk', 'kernel-1')
            image.write_bytes(tree.as_bytearray())
            with self.assertRaisesRegex(ValueError, 'FIT.*ramdisk'):
                helper.verify_fit(image, kind='chainloader')

    def test_selected_kernel_compression_matches_native_role(self):
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        import libfdt
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            for role, declaration in (('sysupgrade', 'gzip'), ('recovery', 'lzma'),
                                      ('installer', 'lzma'), ('chainloader', 'lzma')):
                with self.subTest(role=role):
                    raw = make_fit(tmp, kind=role, external=role == 'sysupgrade')
                    tree = libfdt.Fdt(raw)
                    self.assertEqual(bytes(tree.getprop(tree.path_offset('/images/kernel-1'), 'compression')),
                                     declaration.encode() + b'\0')
                    image.write_bytes(raw)
                    verify_fit(image, kind=role)
                    # Switch the declaration without shifting external components.
                    image.write_bytes(raw.replace(declaration.encode() + b'\0', b'none\0', 1))
                    with self.assertRaisesRegex(ValueError, 'FIT.*compression'):
                        verify_fit(image, kind=role)
                    # Use an identically-sized property name, leaving the tree layout intact.
                    image.write_bytes(raw.replace(b'compression\0', b'comp-missed\0'))
                    with self.assertRaisesRegex(ValueError, 'FIT.*compression'):
                        verify_fit(image, kind=role)

    def test_selected_kernel_requires_load_and_entry_addresses(self):
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        import libfdt
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            raw = make_fit(tmp, external=False, kind='installer')
            image.write_bytes(raw)
            verify_fit(image, kind='installer')
            for name in ('load', 'entry'):
                for invalid in (None, b'', b'\x80\x20\x00', bytes.fromhex('80200000')):
                    with self.subTest(name=name, invalid=invalid):
                        tree = libfdt.Fdt(raw)
                        tree.resize(len(raw) + 1024)
                        kernel = tree.path_offset('/images/kernel-1')
                        if invalid is None:
                            tree.delprop(kernel, name)
                        else:
                            tree.setprop(kernel, name, invalid)
                        image.write_bytes(tree.as_bytearray())
                        with self.assertRaisesRegex(ValueError, 'FIT kernel ' + name + ' address'):
                            verify_fit(image, kind='installer')

    def test_recovery_requires_native_arm64_kernel_and_addresses(self):
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        import libfdt
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'recovery.itb'
            raw = make_fit(tmp, external=False, kind='recovery')
            image.write_bytes(raw)
            verify_fit(image, kind='recovery')
            for field, value in (('load', bytes.fromhex('a0000000')),
                                 ('entry', bytes.fromhex('80200004')), ('arch', b'arm\0')):
                with self.subTest(field=field):
                    tree = libfdt.Fdt(raw)
                    tree.setprop(tree.path_offset('/images/kernel-1'), field, value)
                    image.write_bytes(tree.as_bytearray())
                    with self.assertRaisesRegex(ValueError, 'FIT kernel ' + field):
                        verify_fit(image, kind='recovery')

    def test_linux_fit_defaults_match_the_chainloader_requested_config(self):
        from installer_payload import verify_fit
        from installer_fit_fixture import make_fit
        import libfdt
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            data = make_fit(Path(tmp), external=False)
            tree = libfdt.Fdt(data)
            tree.resize(len(data) + 1024)
            tree.setprop_str(tree.path_offset('/configurations'), 'default', 'other')
            tree.set_name(tree.path_offset('/configurations/config-1'), 'other')
            image.write_bytes(tree.as_bytearray())
            with self.assertRaisesRegex(ValueError, 'FIT.*configuration'):
                verify_fit(image)
            tree.delprop(tree.path_offset('/configurations/other'), 'loadables')
            image.write_bytes(tree.as_bytearray())
            with self.assertRaisesRegex(ValueError, 'FIT.*configuration'):
                verify_fit(image, kind='recovery')

    def test_existing_payload_validator_is_locally_owned(self):
        self.assertTrue((ROOT / 'scripts/installer_payload.py').is_file())
        spec = importlib.util.spec_from_file_location('installer_payload', ROOT / 'scripts/installer_payload.py')
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        from installer_fit_fixture import make_fit
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'image.itb'
            image.write_bytes(make_fit(Path(tmp)))
            helper.verify_fit(image)
            bad = bytearray(image.read_bytes()); bad[-1] ^= 1
            image.write_bytes(bad)
            with self.assertRaises(ValueError):
                helper.verify_fit(image)
