"""Exact TC member boundaries through the production cache recovery CLI."""
import gzip
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from scripts import cache, toolchain_archive

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / 'scripts/cache_recovery.py'
NATIVE = (
    'toolchain-aarch64_cortex-a53_gcc-15.3.0_musl',  # OpenWrt run 45333395480
    'toolchain-aarch64_cortex-a53_gcc-14.4.0_musl',  # ImmortalWrt, same run
)


class ToolchainArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'root'
        self.archive = self.base / 'archive'
        self.root.mkdir()
        self.archive.mkdir()

    def cli(self):
        return subprocess.run([sys.executable, str(SCRIPT), 'restore', 'toolchain',
                               str(self.root), str(self.archive), 'matched',
                               '--restored', 'matched', '--outcome', 'success'],
                              text=True, capture_output=True)

    def archive_entries(self, extra=(), pair=('toolchain-test', 'toolchain-test')):
        (self.archive / 'toolchain.tar.zst').unlink(missing_ok=True)
        with tarfile.open(self.archive / 'toolchain.tar.gz', 'w:gz') as tf:
            for name in ('build_dir/host', 'staging_dir/host',
                         'build_dir/' + pair[0], 'staging_dir/' + pair[1]):
                item = tarfile.TarInfo(name)
                item.type = tarfile.DIRTYPE
                tf.addfile(item)
                tf.addfile(self.member(name + '/fixture'), io.BytesIO(b'x'))
            gcc = self.member(f'staging_dir/{pair[1]}/bin/aarch64-openwrt-linux-musl-gcc', mode=0o755)
            tf.addfile(gcc, io.BytesIO(b'x'))
            item = tarfile.TarInfo('staging_dir/host/bin/ccache')
            item.mode = 0o755
            item.size = 2
            tf.addfile(item, io.BytesIO(b'ok'))
            for item in extra:
                tf.addfile(item, io.BytesIO(b'x' * item.size) if item.isfile() else None)
        (self.archive / 'key').write_text('matched\n')

    def pack(self):
        return subprocess.run([sys.executable, str(SCRIPT.with_name('cache.py')),
                               'toolchain', str(self.root), str(self.archive), 'matched'],
                              text=True, capture_output=True)

    def test_toolchain_health_at_pack_and_restore(self):
        roots = ('build_dir/host', 'build_dir/toolchain-test', 'staging_dir/host', 'staging_dir/toolchain-test')
        for bad in (*roots, 'missing', 'empty', 'nonexecutable', 'symlink'):
            with self.subTest(bad=bad):
                self.archive_entries()
                control = self.cli()
                self.assertIn('hit=true', control.stdout, control.stderr)
                gcc = self.root / 'staging_dir/toolchain-test/bin/aarch64-openwrt-linux-musl-gcc'
                if bad in roots:
                    shutil.rmtree(self.root / bad)
                    (self.root / bad).mkdir()
                elif bad == 'missing':
                    gcc.unlink()
                elif bad == 'empty':
                    gcc.write_bytes(b'')
                elif bad == 'nonexecutable':
                    gcc.chmod(0o644)
                else:
                    gcc.rename(gcc.with_name('real-gcc'))
                    gcc.symlink_to('real-gcc')
                reason = 'empty toolchain artifact' if bad in roots else 'target gcc'
                with self.subTest(action='pack'):
                    packed = self.pack()
                    self.assertEqual(packed.returncode, 42, packed.stderr)
                    self.assertIn(reason, packed.stderr)
                    self.assertFalse(list(self.archive.iterdir()))

                # A previously saved entry bypasses today's pack guard.
                (self.archive / 'toolchain.tar.zst').unlink(missing_ok=True)
                with tarfile.open(self.archive / 'toolchain.tar.gz', 'w:gz') as tf:
                    for name in roots:
                        tf.add(self.root / name, arcname=name)
                (self.archive / 'key').write_text('matched\n')
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n', result.stderr)
                self.assertIn(reason, result.stderr)
                self.assertNotIn('exact toolchain restored', result.stderr)
                self.assertFalse(list(self.root.iterdir()))
                self.assertFalse(list(self.archive.iterdir()))

    def test_native_toolchain_pairs_round_trip(self):
        for name in NATIVE:
            with self.subTest(name=name):
                self.archive_entries(pair=(name, name))
                self.assertIn('hit=true\n', self.cli().stdout)
                packed = self.pack()
                self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
                restored = self.cli()
                self.assertEqual(restored.stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n', restored.stderr)
                self.assertTrue((self.root / 'build_dir' / name).is_dir())
                self.assertTrue((self.root / 'staging_dir' / name).is_dir())

    def test_oversized_pack_skips_archive_scan_and_discards_key(self):
        self.archive_entries()
        self.assertIn('hit=true\n', self.cli().stdout)
        with patch.dict(cache.LIMITS, toolchain=1), patch.object(toolchain_archive, 'validate_archive') as scan:
            cache.pack(self.root, self.archive, 'toolchain', 'matched')
            scan.assert_not_called()
        self.assertFalse(list(self.archive.iterdir()))

    def test_restore_reports_distinct_archive_phases(self):
        self.archive_entries()
        result = self.cli()
        self.assertEqual(result.stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n', result.stderr)
        self.assertRegex(result.stderr, r'Toolchain archive timing: format=gzip validate=\d+\.\d+s extract=\d+\.\d+s')

    def test_internal_key_record_must_match_exactly(self):
        for raw in (b' matched\n', b'matched', b'matched\r\n'):
            with self.subTest(raw=raw):
                self.archive_entries()
                (self.archive / 'key').write_bytes(raw)
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('toolchain key mismatch', result.stderr)
                self.assertIn('hit=false\n', result.stdout)

    def test_gzip_trailer_rejected_before_native_extraction(self):
        archive = self.archive / 'toolchain.tar.gz'
        for failure in ('checksum', 'truncated'):
            with self.subTest(failure=failure):
                self.archive_entries()
                data = archive.read_bytes()
                archive.write_bytes(data[:-8] + bytes([data[-8] ^ 1]) + data[-7:]
                                    if failure == 'checksum' else data[:-4])
                with patch.object(toolchain_archive.subprocess, 'run') as extract:
                    with self.assertRaises((gzip.BadGzipFile, EOFError)):
                        toolchain_archive.extract(archive, self.root)
                    extract.assert_not_called()
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n')
                self.assertEqual(list(self.root.iterdir()), [])
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_zstd_round_trip_and_late_checksum_failure(self):
        self.archive_entries()
        self.assertIn('hit=true\n', self.cli().stdout)
        path = self.root / 'build_dir/host/stamp'
        path.write_bytes(b'cached stamp')
        stamp = 1_700_000_000_123_456_789
        os.utime(path, ns=(stamp, stamp))
        packed = self.pack()
        self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
        archive = self.archive / 'toolchain.tar.zst'
        self.assertEqual({p.name for p in self.archive.iterdir()}, {archive.name, 'key'})
        contents = archive.read_bytes()
        restored = self.cli()
        self.assertIn('hit=true\n', restored.stdout)
        self.assertIn('format=zstd', restored.stderr)
        self.assertEqual(path.read_bytes(), b'cached stamp')
        self.assertEqual(path.stat().st_mtime_ns, stamp)
        (self.archive / 'key').write_text('matched\n')
        archive.write_bytes(contents[:-1] + bytes([contents[-1] ^ 1]))
        self.assertIn('poisoned=true\n', self.cli().stdout)
        self.assertFalse(path.exists())
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_mismatched_roots_are_rejected_before_extraction(self):
        (self.root / '.config').write_text('original')
        for pair, extra in ((NATIVE, ()), ((NATIVE[0],) * 2,
                              (self.member('staging_dir/' + NATIVE[1], tarfile.DIRTYPE, mode=0o755),))):
            with self.subTest(pair=pair, extra=extra):
                self.archive_entries(extra, pair=pair)
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n')
                self.assertIn('mismatched toolchain artifact roots', result.stderr)
                self.assertEqual((self.root / '.config').read_text(), 'original')
                self.assertFalse((self.root / 'build_dir').exists())
                self.assertFalse((self.root / 'staging_dir').exists())
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_pack_rejects_mismatched_roots_without_upload_candidate(self):
        self.archive_entries(pair=(NATIVE[0], NATIVE[0]))
        self.assertIn('hit=true\n', self.cli().stdout)
        (self.root / 'staging_dir' / NATIVE[0]).rename(self.root / 'staging_dir' / NATIVE[1])
        result = self.pack()
        self.assertEqual(result.returncode, 42, result.stdout + result.stderr)
        self.assertIn('mismatched toolchain artifact roots', result.stderr)
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_failed_tar_does_not_leave_a_partial_candidate(self):
        self.archive_entries()
        self.assertIn('hit=true\n', self.cli().stdout)
        tar = self.base / 'tar'
        tar.write_text('''#!/bin/sh
while [ "$1" != -cf ]; do shift; done
printf partial > "$2"
printf 'fixture tar failure' >&2
exit "$TAR_STATUS"
''')
        tar.chmod(0o755)
        for kind in ('toolchain', 'dl', 'ccache'):
            for tar_status, pack_status in ((1, 42), (2, 1)):
                with self.subTest(kind=kind, tar_status=tar_status):
                    result = subprocess.run([sys.executable, str(SCRIPT.with_name('cache.py')),
                                             kind, str(self.root), str(self.archive), 'matched'],
                                            text=True, capture_output=True,
                                            env=dict(os.environ, PATH=f'{self.base}:{os.environ["PATH"]}',
                                                     TAR_STATUS=str(tar_status)))
                    self.assertEqual(result.returncode, pack_status, result.stdout + result.stderr)
                    self.assertIn('fixture tar failure', result.stderr)
                    self.assertEqual(list(self.archive.iterdir()), [])

    def test_archive_cleanup_error_is_not_a_pack_rejection(self):
        # A bad filesystem object at the output boundary must not be skipped.
        (self.archive / 'toolchain.tar.zst').mkdir()
        result = self.pack()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('IsADirectoryError', result.stderr)

    def test_source_member_is_rejected_before_extraction(self):
        (self.root / '.config').write_text('original')
        item = tarfile.TarInfo('.config')
        item.size = 6
        self.archive_entries([item])
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / '.config').read_text(), 'original')
        self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n')
        self.assertIn('unsafe/duplicate archive path', result.stderr)
        self.assertFalse((self.root / 'staging_dir').exists())
        self.assertEqual(list(self.archive.iterdir()), [])

    @staticmethod
    def member(name, kind=tarfile.REGTYPE, target='', mode=0o644):
        item = tarfile.TarInfo(name)
        item.type, item.linkname, item.mode = kind, target, mode
        item.size = 1 if kind == tarfile.REGTYPE else 0
        return item

    def test_rejects_unsafe_members_and_link_graphs(self):
        m = self.member
        cases = [[m(name)] for name in (
            'target/payload', 'package/payload', 'staging_dir/hostpkg/payload',
            'build_dir/target-test/payload', '../escape', '/absolute',
            'build_dir/host/../../.config', 'build_dir/host/./alias',
            'build_dir/host//alias', 'staging_dir/host/bin/ccache')]
        cases += [
            [m('build_dir/host/fifo', tarfile.FIFOTYPE)],
            [m('build_dir/host/device', tarfile.CHRTYPE)],
            [m('build_dir/host/privileged', mode=0o4755)],
            [m('build_dir/host/link', tarfile.SYMTYPE, '../../.config')],
            [m('build_dir/host/link', tarfile.SYMTYPE, '/etc/passwd')],
            [m('build_dir/host/link', tarfile.LNKTYPE, '.config')],
            [m('build_dir/host/link', tarfile.LNKTYPE, 'build_dir/host/missing')],
            [m('build_dir/host/a', tarfile.SYMTYPE, 'b'),
             m('build_dir/host/b', tarfile.SYMTYPE, 'a')],
            [m('build_dir/host/link', tarfile.SYMTYPE, '/usr/bin'),
             m('build_dir/host/link/payload')],
            [m('build_dir/host/alias', tarfile.SYMTYPE, 'real'),
             m('build_dir/host/next', tarfile.SYMTYPE, 'alias/../real')],
        ]
        (self.root / '.config').write_text('original')
        for entries in cases:
            with self.subTest(entries=[(e.name, e.linkname) for e in entries]):
                self.archive_entries(entries)
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n')
                self.assertEqual((self.root / '.config').read_text(), 'original')
                self.assertFalse((self.root / 'build_dir').exists())
                self.assertFalse((self.root / 'staging_dir').exists())
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_native_rust_wrappers_round_trip(self):
        root = self.root / 'rust-tree'
        for parent in ('build_dir', 'staging_dir'):
            (root / parent / 'host').mkdir(parents=True)
            (root / parent / 'toolchain-test').mkdir()
        (root / 'build_dir/host/fixture').touch()
        (root / 'build_dir/toolchain-test/fixture').touch()
        gcc = root / 'staging_dir/toolchain-test/bin/aarch64-openwrt-linux-musl-gcc'
        gcc.parent.mkdir()
        gcc.write_bytes(b'fixture')
        gcc.chmod(0o755)
        tools = root / 'staging_dir/host/bin'
        tools.mkdir()
        (tools / 'ccache').write_bytes(b'fixture')
        (tools / 'ccache').chmod(0o755)
        script = root / 'scripts/rust-cc-wrapper.sh'
        script.parent.mkdir(mode=0o755)
        script.write_text('#!/bin/sh\nexit 0\n')
        script.chmod(0o755)
        target = '../../../scripts/rust-cc-wrapper.sh'
        links = [tools / name for name in ('rust-cc-wrapper', 'rust-cxx-wrapper')]
        for link in links:
            link.symlink_to(target)
        out = self.root / 'rust-cache'
        cache.pack(root, out, 'toolchain', 'matched')
        self.assertTrue(cache.restore(root, out, 'matched'))
        for link in links:
            self.assertEqual(str(link.readlink()), target)
            self.assertEqual(link.resolve(strict=True), script)

        script.chmod(0o777)
        with self.assertRaisesRegex(ValueError, 'prerequisite script'):
            cache.pack(root, out, 'toolchain', 'matched')
        script.chmod(0o755)
        link = links[0]
        link.unlink()
        for name, dest in ((link.name, str(script)), (link.name, '../../../scripts/noop.sh'),
                           ('rust-other-wrapper', target), (link.name, '../../../scripts/./rust-cc-wrapper.sh')):
            with self.subTest(name=name, dest=dest):
                (tools / name).symlink_to(dest)
                with self.assertRaisesRegex(ValueError, 'archive link escapes host pair'):
                    cache.pack(root, out, 'toolchain', 'matched')
                self.assertFalse(list(out.iterdir()))
                (tools / name).unlink()

    def test_native_prerequisite_internal_and_system_links(self):
        scripts = self.root / 'scripts'
        scripts.mkdir(mode=0o755)
        for name in ('xxdi.pl', 'noop.sh'):
            script = scripts / name
            script.write_text('#!/bin/sh\nexit 0\n')
            script.chmod(0o755)
        m = self.member
        self.archive_entries([
            m('staging_dir/host/bin/xxd', tarfile.SYMTYPE, str(scripts / 'xxdi.pl')),
            m('staging_dir/host/bin/ldconfig', tarfile.SYMTYPE, str(scripts / 'noop.sh')),
            m('staging_dir/host/bin/sh', tarfile.SYMTYPE, '/bin/sh'),
            m('build_dir/toolchain-test/data'),
            m('build_dir/toolchain-test/hard', tarfile.LNKTYPE, 'build_dir/toolchain-test/data'),
            m('staging_dir/toolchain-test/link', tarfile.SYMTYPE, '../../build_dir/toolchain-test/data'),
        ])
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n')
        self.assertEqual((self.root / 'staging_dir/toolchain-test/link').read_bytes(), b'x')
        self.assertEqual((self.root / 'build_dir/toolchain-test/hard').stat().st_ino,
                         (self.root / 'build_dir/toolchain-test/data').stat().st_ino)

    def test_native_autoreconf_script_link_packs_and_restores(self):
        # Both recorded W1700K snapshot autotools.mk files create this absolute
        # source-script link inside host packages; do not dereference it.
        script = self.root / 'scripts/config.rpath'
        script.parent.mkdir(mode=0o755)
        script.write_text('#!/bin/sh\nexit 0\n')
        script.chmod(0o755)
        self.archive_entries()
        self.assertEqual(self.cli().stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n')
        link = self.root / 'build_dir/host/gmp-6.3.0/config.rpath'
        link.parent.mkdir()
        subprocess.run(['ln', '-s', str(script), str(link)], check=True)
        pack = subprocess.run([sys.executable, str(SCRIPT.with_name('cache.py')),
                               'toolchain', str(self.root), str(self.archive), 'matched'],
                              text=True, capture_output=True)
        self.assertEqual(pack.returncode, 0, pack.stdout + pack.stderr)
        raw = subprocess.check_output(['zstd', '-dc', '--', str(self.archive / 'toolchain.tar.zst')])
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as tf:
            member = tf.getmember(link.relative_to(self.root).as_posix())
            self.assertTrue(member.issym())
            self.assertEqual(member.linkname, str(script))
        restored = self.cli()
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(restored.stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n')
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.read_bytes(), script.read_bytes())

    def test_autoreconf_exception_remains_exact_and_source_locked(self):
        script = self.root / 'scripts/config.rpath'
        script.parent.mkdir(mode=0o755)
        good = ('build_dir/host/gmp-6.3.0/config.rpath', str(script), 'regular')
        cases = [
            ('build_dir/host/gmp-6.3.0/config.rpath', str(self.root / 'scripts/noop.sh'), 'regular'),
            ('build_dir/host/gmp-6.3.0/other', str(script), 'regular'),
            ('staging_dir/host/share/config.rpath', str(script), 'regular'),
            ('build_dir/host/config.rpath', str(script), 'regular'),
            (good[0], '../../../scripts/config.rpath', 'regular'),
            (good[0], str(script), 'missing'),
            (good[0], str(script), 'empty'),
            (good[0], str(script), 'nonexec'),
            (good[0], str(script), 'writable'),
            (good[0], str(script), 'symlink'),
        ]
        for name, target, state in cases:
            with self.subTest(name=name, target=target, state=state):
                script.unlink(missing_ok=True)
                if state != 'missing':
                    script.write_text('' if state == 'empty' else '#!/bin/sh\nexit 0\n')
                    script.chmod({'nonexec': 0o644, 'writable': 0o777}.get(state, 0o755))
                if state == 'symlink':
                    script.unlink()
                    script.symlink_to('/bin/sh')
                self.archive_entries([self.member(name, tarfile.SYMTYPE, target)])
                result = self.cli()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, 'hit=false\nmatched-key=\npoisoned=true\n')
                self.assertFalse((self.root / 'build_dir').exists())
                self.assertEqual(list(self.archive.iterdir()), [])

    def test_pack_rejects_source_link_without_upload_candidate(self):
        self.archive_entries()
        self.assertIn('hit=true\n', self.cli().stdout)
        (self.root / '.config').write_text('original')
        (self.root / 'staging_dir/host/source-link').symlink_to('../../.config')
        result = subprocess.run([sys.executable, str(SCRIPT.with_name('cache.py')),
                                 'toolchain', str(self.root), str(self.archive), 'matched'],
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('archive link escapes host pair', result.stderr)
        self.assertEqual(list(self.archive.iterdir()), [])
        self.assertEqual((self.root / '.config').read_text(), 'original')

    def test_valid_toolchain_graph_restores_and_hits(self):
        self.archive_entries()
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hit=true\nmatched-key=matched\npoisoned=false\n')
        self.assertEqual((self.root / 'staging_dir/host/bin/ccache').read_bytes(), b'ok')
