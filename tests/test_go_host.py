import os
import shutil
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import go_host


class HostGo(unittest.TestCase):
    def test_digest_requires_complete_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / 'src/nested'
            nested.mkdir(parents=True)
            (nested / 'input.go').write_text('input')
            expected = go_host.digest(root, ['src'])
            scan = os.scandir

            def interrupted(path):
                if Path(path) == nested:
                    raise OSError('incomplete scan')
                return scan(path)

            with patch.object(os, 'scandir', interrupted):
                with self.assertRaisesRegex(OSError, 'incomplete scan'):
                    go_host.digest(root, ['src'])
            (root / 'src').chmod((root / 'src').stat().st_mode ^ 0o010)
            self.assertNotEqual(go_host.digest(root, ['src']), expected)

    def test_exact_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / 'go'
            cache = base / 'compiler'
            cache.mkdir()
            (cache / 'go-build').mkdir()
            key = cache / 'go-build/toolchain'
            key.write_text('tc-one')
            (source / 'src').mkdir(parents=True)
            (source / 'VERSION').write_text('test')
            (source / 'src/make.bash').write_text('input')
            built = source / 'bin/go'

            def compile_fixture(*args, **kwargs):
                for rel in ('bin/go', 'bin/gofmt', 'pkg/tool/linux_arm64/compile',
                            'pkg/tool/linux_arm64/link', 'pkg/include/textflag.h', 'src/generated.go'):
                    p = source / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text('fixture')
                    p.chmod(0o755)

            def clean():
                for folder in ('bin', 'pkg'):
                    shutil.rmtree(source / folder)
                (source / 'src/generated.go').unlink()

            with patch.object(go_host.subprocess, 'run', side_effect=compile_fixture) as native:
                def check(count):
                    go_host.build(source, cache, ['bash', 'make.bash'])
                    self.assertEqual(native.call_count, count)
                    self.assertEqual(built.read_text(), 'fixture')
                    self.assertTrue(os.access(built, os.X_OK))
                    self.assertTrue((source / 'src/generated.go').is_file())
                    self.assertFalse((source / '.built').exists())
                    clean()

                check(1)
                check(1)
                (cache / 'go-host/bin/go').write_text('corrupt')
                check(2)
                key.write_text('tc-two')
                check(3)
                (source / 'src/make.bash').write_text('changed source')
                check(4)
                (cache / 'go-host/pkg/tool/linux_arm64/compile').chmod(0o644)
                check(5)
                (cache / 'go-host/src/alias').symlink_to('generated.go')
                check(6)
                check(6)
                rename = Path.rename

                def interrupt(path, target):
                    if target == source / 'src' and path.name == 'src':
                        raise OSError('interrupted restore')
                    return rename(path, target)

                with patch.object(Path, 'rename', interrupt):
                    check(7)
                self.assertEqual((source / 'src/make.bash').read_text(), 'changed source')
                with patch.dict(os.environ, GOHOSTARCH='different'):
                    check(8)
                    with patch.object(Path, 'rename', interrupt), \
                            patch.object(os, 'replace', side_effect=OSError('cannot restore src')) as rollback:
                        with self.assertRaisesRegex(RuntimeError, 'rollback failed') as failed:
                            go_host.build(source, cache, ['bash', 'make.bash'])
                    self.assertEqual(native.call_count, 8)
                    backup, dest = rollback.call_args.args
                    self.assertEqual(dest, source / 'src')
                    self.assertEqual((backup / 'make.bash').read_text(), 'changed source')
                    self.assertIn(str(backup.parent), str(failed.exception))
                    self.assertEqual(str(failed.exception.__cause__), 'cannot restore src')

    def test_wrap_host_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            recipe = Path(tmp) / 'go.mk'
            original = 'define Host/Compile\n$(HOST_GO_VARS)\nendef\n'
            recipe.write_text(original)
            with patch.object(go_host.subprocess, 'check_output', return_value='revision'):
                go_host.install_hook(recipe)
                self.assertIn('$(HOST_GO_VARS) python3 ', recipe.read_text())
                recipe.write_text(original * 2)
                go_host.install_hook(recipe)
                self.assertEqual(recipe.read_text(), original * 2)
