"""Reuse only native Host/Compile output. Never synthesize OpenWrt stamps or cache hostpkg."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile

if __package__:
    from . import cache_config
else:
    import cache_config


OUTPUTS = ('bin', 'pkg/tool', 'pkg/include', 'src')


def digest(root, inputs):
    value = hashlib.sha256()
    for name in inputs:
        directory = root / name
        mode = directory.lstat().st_mode
        if not stat.S_ISDIR(mode):
            raise ValueError(name)
        value.update(json.dumps([name, mode]).encode())
        for path, mode in cache_config.tree_entries(directory):
            value.update(json.dumps([os.path.relpath(path, root), mode]).encode())
            if stat.S_ISREG(mode):
                with open(path, 'rb') as stream:
                    value.update(hashlib.file_digest(stream, 'sha256').digest())
            elif not stat.S_ISDIR(mode):
                raise ValueError(path)
    return value.hexdigest()


def install_hook(recipe):
    # Go dist deliberately resets GOCACHE during make.bash. Wrap only the host invocation.
    if not recipe.is_file():
        print('Go host recipe unavailable; using native compilation')
        return
    text = recipe.read_text()
    anchor = '$(HOST_GO_VARS)'
    if text.count(anchor) != 1 or anchor not in text.partition('define Host/Compile')[2].partition('endef')[0]:
        print('Go host recipe changed; using native compilation')
        return
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD:lang/golang'], cwd=recipe.parent, text=True).strip()
    recipe.write_text(text.replace(anchor, f'{anchor} python3 {Path(__file__).resolve()} {revision}'))


def build(root, cache, command, revision=''):
    saved = cache / 'go-host'
    try:
        # The toolchain key already includes the builder and final target config.
        toolchain = (cache / 'go-build/toolchain').read_text().strip()
        env = {k: v for k, v in os.environ.items() if k.startswith('GO') or k in ('CC', 'CXX')}
        key = hashlib.sha256(json.dumps([toolchain, revision, str(root), command, env,
            (root / 'VERSION').read_text(), digest(root, ['src']),
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest()], sort_keys=True).encode()).hexdigest()
    except (OSError, ValueError):
        return subprocess.run(command, cwd=root / 'src', check=True)
    tmp = None
    try:
        if saved.is_symlink() or (saved / 'pkg').is_symlink() or (saved / 'key').is_symlink():
            raise ValueError('linked host cache')
        expected, checksum = (saved / 'key').read_text().split()
        if expected == key and digest(saved, OUTPUTS) == checksum:
            # Copy into a private tree before touching a freshly prepared source.
            tmp = Path(tempfile.mkdtemp(dir=root))
            for part in OUTPUTS:
                shutil.copytree(saved / part, tmp / part)
            if digest(tmp, OUTPUTS) != checksum:
                raise ValueError('incomplete host copy')
            # Roll back each rename in reverse order before a native retry.
            moves = []
            try:
                for part in ('bin', 'pkg', 'src'):
                    target = root / part
                    if target.exists():
                        old = tmp / ('old-' + part)
                        target.rename(old)
                        moves.append((old, target))
                    new = tmp / part
                    new.rename(target)
                    moves.append((target, new))
            except OSError:
                try:
                    for src, dest in reversed(moves):
                        os.replace(src, dest)
                except OSError as exc:
                    # Never retry on a mixed tree or delete its only originals.
                    backup, tmp = tmp, None
                    raise RuntimeError(f'Go host: rollback failed; backups retained in {backup}') from exc
                raise
            print('Go host: exact compiler restored')
            return
    except (OSError, ValueError) as exc:
        print('Go host: cache miss:', exc)
    finally:
        if tmp is not None:
            shutil.rmtree(tmp)
    subprocess.run(command, cwd=root / 'src', check=True)
    try:
        if saved.is_symlink() or saved.is_file():
            saved.unlink()
        elif saved.exists():
            shutil.rmtree(saved)
        for part in OUTPUTS:
            shutil.copytree(root / part, saved / part, symlinks=True)
        (saved / 'key').write_text(key + ' ' + digest(saved, OUTPUTS))
        print('Go host: compiler saved')
    except (OSError, ValueError) as exc:
        print('Go host: not cached:', exc)


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        install_hook(Path('feeds/packages/lang/golang/golang-version.mk'))
    else:
        build(Path.cwd().parent, Path('/compiler'), sys.argv[2:], sys.argv[1])
