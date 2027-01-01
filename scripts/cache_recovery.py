#!/usr/bin/env python3
"""Fail-clean restoration for W1700K cache archives."""
import argparse
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tarfile
import gzip
import zlib
from contextlib import redirect_stdout

try:
    from . import cache as toolchain, bootstrap_cache as bootstrap
except ImportError:
    import cache as toolchain
    import bootstrap_cache as bootstrap


def clear(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if stat.S_ISDIR(mode):
        shutil.rmtree(path)
    else:
        path.unlink()


def clear_restored(kind, root):
    if kind == 'toolchain':
        for name in ('build_dir', 'staging_dir'):
            clear(root / name)
    elif kind == 'bootstrap':
        bootstrap.clear_host(root)
    else:
        clear(root)
        root.mkdir(parents=True, exist_ok=True)


def prepare_compiler_cache(root):
    def check(path, expected):
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return
        if not expected(mode):
            raise ValueError(f'invalid compiler cache path: {path.relative_to(root)}')

    layout = {'ccache', 'go-build', 'go-host'}
    names = {p.name for p in root.iterdir()}
    ccache = root / 'ccache'
    if not names & layout:
        # Promote the previous flat ccache archive once, before Docker mounts it.
        ccache.mkdir()
        for name in names:
            (root / name).rename(ccache / name)
    elif 'ccache' not in names or names - layout:
        raise ValueError('invalid compiler cache layout: mixed or incomplete generations')
    for name in layout:
        check(root / name, stat.S_ISDIR)
    # ccache reads stats at both bucket depths, even when zeroing counters.
    digits = '0123456789abcdef'
    check(ccache / 'tmp', stat.S_ISDIR)
    for first in digits:
        bucket = ccache / first
        check(bucket, stat.S_ISDIR)
        check(bucket / 'stats', stat.S_ISREG)
        for second in digits:
            check(bucket / second, stat.S_ISDIR)
            check(bucket / second / 'stats', stat.S_ISREG)
    # Reject blocking metadata before ccache, Go or the marker readers run.
    for name in ('ccache/ccache.conf', 'go-build/toolchain', 'go-build/trim.txt', 'go-host/key'):
        check(root / name, stat.S_ISREG)


def extract_rolling(candidate, root):
    # tar can stop at its end marker before the decoder checks the trailer.
    # Drain the same pipe, without extracting a second tar or decoding twice.
    codec = 'zstd' if candidate.suffix == '.zst' else 'gzip'
    with subprocess.Popen([codec, '-dc', '--', str(candidate)], stdout=subprocess.PIPE) as decoder:
        subprocess.run(['tar', '-xf', '-', '-C', str(root)], stdin=decoder.stdout, check=True)
        while decoder.stdout.read(1024 * 1024):
            pass
        if decoder.wait():
            raise ValueError(f'{codec} decoding failed')


def restore(kind, root, archive, expected, restored, outcome):
    exact = kind in ('toolchain', 'bootstrap')
    candidate = archive / (kind + '.tar.gz')
    clear_restored(kind, root)
    hit = False
    try:
        if outcome == 'success' and restored and (not exact or restored == expected):
            if kind == 'toolchain':
                candidate = toolchain.toolchain_archive.candidate(archive)
            elif not exact:
                current = archive / (kind + '.tar.zst')
                if current.exists() or current.is_symlink():
                    if candidate.exists() or candidate.is_symlink():
                        raise ValueError(f'ambiguous {kind} cache archives')
                    candidate = current
            if candidate is None or candidate.is_symlink() or not candidate.is_file():
                raise ValueError('missing/linked cache archive')
            if exact:
                keyfile = archive / 'key'
                if keyfile.is_symlink() or not keyfile.is_file():
                    raise ValueError('missing/linked exact cache metadata')
                restorer = toolchain if kind == 'toolchain' else bootstrap
                try:
                    with redirect_stdout(sys.stderr):
                        restored_ok = restorer.restore(root, archive, expected)
                except FileNotFoundError as exc:
                    # Missing archive inputs are recoverable, not cleanup failures.
                    if exc.filename not in (str(candidate), str(keyfile)):
                        raise
                    raise ValueError(f'exact cache input disappeared: {exc.filename}') from exc
                if not restored_ok:
                    raise ValueError(f'{kind} archive disappeared before restore')
            else:
                extract_rolling(candidate, root)
                if kind == 'ccache':
                    prepare_compiler_cache(root)
            hit = True
    except (ValueError, EOFError, tarfile.TarError, gzip.BadGzipFile, zlib.error,
            subprocess.CalledProcessError) as exc:
        print(f'::warning::Cache restore rejected; cold {kind}: {exc}', file=sys.stderr)
    if not hit:
        clear_restored(kind, root)
    # Only extracted data survives restore. Empty the upload bind mount before
    # compilation so old archives neither consume disk nor join a later save.
    archive.mkdir(parents=True, exist_ok=True)
    for path in archive.iterdir():
        clear(path)
    print('hit=' + str(hit).lower())
    print('matched-key=' + (restored if hit else ''))
    print('poisoned=' + str(exact and not hit and bool(restored or outcome != 'success')).lower())



if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    unpack = commands.add_parser('restore')
    unpack.add_argument('kind', choices=['ccache', 'dl', 'toolchain', 'bootstrap'])
    unpack.add_argument('root', type=Path)
    unpack.add_argument('archive', type=Path)
    unpack.add_argument('expected')
    unpack.add_argument('--restored', default='')
    unpack.add_argument('--outcome', default='success')
    args = parser.parse_args()
    restore(args.kind, args.root, args.archive, args.expected, args.restored, args.outcome)
