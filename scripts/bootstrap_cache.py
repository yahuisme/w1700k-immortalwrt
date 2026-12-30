#!/usr/bin/env python3
"""Exact early tools/ccache bootstrap cache; never a post-world host cache."""
import hashlib
import json
import os
from pathlib import Path
import sys
import re
import stat
import subprocess
import shutil

try:
    from . import cache_config, toolchain_archive
except ImportError:
    try:
        from scripts import cache_config, toolchain_archive
    except ImportError:
        import cache_config, toolchain_archive

EPOCH = 946684800
# Reviewed post-customization source locks; provenance and producer closure:
# tests/BOOTSTRAP_SOURCE_REVIEW.md. Canonical Git path/mode/content records.
# Unknown inventory uses TC_KEY, never a guessed config projection.
REVIEWED = {
    'b3f6c374eef006bf64bce517c965fc25c41ad9bbe88ea9fc418f9580d922f93e',
    '1833836d0460ca850a3bd03429a430ead837513e4899eb20725e1f6dbf6c2da6',
    '04fe4b66fa7d80b01fab7f3a608ce169799c5e107c4c14bd9d21c92c7932acf7',
    '1bef18e2273cc6ba0f0d2f8306a9df8b3fa0d31979ef0e9d8b059ee92ddf5ce3',
    '1feb9eb4d0f1e047b36869dcf13343b31c5d58bc8a6aa6698b626316b571db5d',
    'd1626e1990166f86d6b16ba56574ea845f9c576a6b01f99d147fac03fcb6b2b6',
    '2e582bd48d919973449f163be0cf428af13c3258480a7cf0d4019706d52a1a58',
    '8a2797e8f5f18c8445724784e756eb756825c9d1681a2634acfb3de347663a57',
    'fb3b70ae51e158cb7a9aaa3ad243ced388c87387616eb85e8c54e0e6851c987e',
    '5e6b287bf568615dc34641241c824aa49f32cc4ef827afcb4e41ebe8219971fb',
}
# Only the exact reviewed prebuilt-Rust profile may bypass the selector veto.
PREBUILT_CONFIG = 'a4ba214777735b4f214e441c3f146087cd136ae11925e89fd99e58277e216b2a'
PREBUILT_SOURCE = '078ca5cf496e6057ca73eb36f57c41740319b14c523c7f5f6919a803af490d13'
PREBUILT_INPUTS = ('toolchain/info.mk', 'include/rust-host-build.mk', 'include/rust-values.mk')
FIXED_INPUTS = ('Makefile', 'rules.mk', 'package/Makefile', 'target/Makefile',
                'toolchain/Makefile', *('include/' + name for name in (
                    'autotools.mk', 'cmake.mk', 'debug.mk', 'depends.mk', 'download.mk',
                    'feeds.mk', 'host-build.mk', 'meson.mk', 'prereq-build.mk', 'prereq.mk',
                    'quilt.mk', 'rootfs.mk', 'shell.sh', 'site/cache', 'site/darwin',
                    'subdir.mk', 'toplevel.mk', 'unpack.mk', 'verbose.mk')))
INCLUDE_INPUTS = tuple(name for name in FIXED_INPUTS if name.startswith('include/'))
ESCAPES = ('include/prepare.mk', 'tests/Makefile', 'git-src')
ENVIRONMENT = ('PATH', 'HOME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ', 'TMPDIR',
               'SOURCE_DATE_EPOCH', 'FORCE_UNSAFE_CONFIGURE', 'GCC_HONOUR_COPTS')
# These can redirect recursive make outside the reviewed source contract.
OVERRIDES = ('MAKEFLAGS', 'MFLAGS', 'MAKEOVERRIDES', 'MAKEFILES', 'CC', 'CXX', 'CPP',
             'CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS', 'LD_PRELOAD', 'LD_LIBRARY_PATH',
             'CPATH', 'LIBRARY_PATH', 'C_INCLUDE_PATH', 'CPLUS_INCLUDE_PATH',
             'TOPDIR', 'INCLUDE_DIR', 'BUILD_DIR_HOST', 'STAGING_DIR_HOST',
             'STAGING_DIR', 'BUILD_DIR', 'HOSTCC', 'HOSTCXX', 'HOST_CFLAGS',
             'HOST_CXXFLAGS', 'HOST_LDFLAGS', 'CONFIG_SITE', 'CONFIG_SITE_BASE',
             'CONFIGURE_CACHE_DIR', 'CONFIGURE_PATH', 'BASH_ENV', 'ENV',
             'PATCH_DIR', 'UNPACK_CMD', 'DECOMPRESS_CMD', 'PKG_CAT', 'DL_SUBDIR',
             'QUILT', 'YEAR_2038', 'CPU_TYPE', 'CPU_SUBTYPE', 'DUMP', 'DUMP_TARGET_DB',
             'CHECK', 'FIXUP', 'CHECK_ALL', 'NO_DEPS', 'NO_RECONFIGURE',
             'FORCE_HOST_INSTALL', 'FORCE', 'SDK', 'IB', 'STAMP_PREPARED',
             'STAMP_BUILT', 'BUILD_TOOLCHAIN', 'BUILD_ISL', 'BUILD_B43_TOOLS',
             'BUILD_BZIP2_TOOLS', 'BUILD_LZ4_TOOLS', 'BUILD_LZO_TOOLS',
             'NO_TRACE_MAKE', 'ORIG_PATH', 'MAKE', 'SUBMAKE', 'OPENWRT_BUILD',
             'OPENWRT_VERBOSE', 'DEBUG', 'DEBUG_SCOPE_DIR', 'SUBDIR_MAKE_DEBUG',
             'IGNORE_ERRORS', 'QUILT_PATCHES', 'QUILT_PATCH_OPTS',
             'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT', 'GIT_CONFIG_GLOBAL',
             'GIT_CONFIG_SYSTEM', 'GIT_CONFIG_NOSYSTEM', 'GIT_EXEC_PATH',
             'GIT_TEMPLATE_DIR', 'GIT_WORK_TREE', 'GIT_DIR', 'GIT_INDEX_FILE')
# Native ?=, append and conditional hook/graph consumers are not hashed environment.
# Snapshot HOST_CONFIG_SITE is overwritten, but Linux leaves inherited
# CONFIG_SITE_BASE intact and include/site/cache sources its external file.
OVERRIDE_PREFIXES = ('CONFIG_', 'HOST_', 'PKG_', 'CMAKE_', 'MESON_', 'ac_cv_',
                     'gl_cv_', 'am_cv_', 'Hooks/', 'Host/', 'Build/', 'Download/',
                     'DownloadMethod/', 'tools/', 'tools-', 'buildtypes-', '__')
BOUND_SELECTORS = ('BUILD_ALL_HOST_TOOLS', 'USE_RUST_TOOLCHAIN', 'USE_RUST_BUILD',
                   'USE_RUST_PREBUILT', 'USE_RUST_HOST', 'BUILD_BINDGEN',
                   'USE_CBINDGEN', 'USE_CORROSION', 'RUST_SCCACHE')


def serialized(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def inventory(root, extra=()):
    paths = set(root / name for name in (*FIXED_INPUTS, *extra))
    # Aurora's rootfs helper includes this generated makefile at parse time.
    # Hash it when present; legacy/MX trees without it keep their existing lock.
    external = root / '.external-packages.mk'
    if external.exists() or external.is_symlink():
        if external.is_symlink() or not external.is_file():
            raise ValueError('nonregular external make input')
        paths.add(external)
    for name in ('tools', 'scripts'):
        base = root / name
        if base.is_symlink() or not base.is_dir():
            raise ValueError('missing/linked input directory: ' + name)
        paths.update(Path(path) for path, _ in cache_config.tree_entries(base))
    records = []
    for p in sorted(paths):
        rel = p.relative_to(root).as_posix()
        if rel.startswith('scripts/config/') and subprocess.run(
                ['git', 'check-ignore', '-q', '--', rel], cwd=root,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            continue
        # Fixed inputs may also have linked ancestors.
        if any(q.is_symlink() for q in (p, *p.parents) if q != root and root in q.parents):
            raise ValueError('linked input: ' + rel)
        if not p.exists():
            records.append({'path': rel, 'missing': True})
        elif p.is_file():
            records.append({'path': rel, 'mode': stat.S_IMODE(p.stat().st_mode),
                            'sha256': hashlib.sha256(p.read_bytes()).hexdigest()})
            os.utime(p, (EPOCH, EPOCH))
        elif not p.is_dir():
            raise ValueError('special input: ' + rel)
    return hashlib.sha256(serialized(sorted(records, key=lambda row: row['path']))).hexdigest()


def configuration(root):
    p = root / '.config'
    if p.is_symlink() or not p.is_file():
        raise ValueError('missing/linked .config')
    raw = p.read_bytes()
    values = {}
    for line in raw.decode().splitlines():
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'(CONFIG_[A-Za-z0-9_+.-]+)=(y|m|n|-?[0-9]+|0x[0-9a-fA-F]+|"(?:[^"\\\x00-\x1f]|\\["\\])*")', line)
        if not match or '$' in line or '`' in line or match[1] in values:
            raise ValueError('unsupported generated .config syntax')
        values[match[1]] = match[2]
    if not values:
        raise ValueError('empty generated .config')
    for name in ('EXTERNAL_TOOLCHAIN', 'SRC_TREE_OVERRIDE', 'NATIVE_TOOLCHAIN', 'SDK'):
        if values.get('CONFIG_' + name) == 'y':
            raise ValueError('external/mutable bootstrap input: ' + name)
    for name in ('EXTERNAL_KERNEL_TREE', 'TOOLCHAIN_ROOT', 'TOOLCHAIN_BIN_PATH',
                 'TOOLCHAIN_INC_PATH', 'TOOLCHAIN_LIB_PATH', 'DOWNLOAD_TOOL_CUSTOM', 'DOWNLOAD_FOLDER',
                 'BUILD_SUFFIX'):
        if values.get('CONFIG_' + name, '""') != '""':
            raise ValueError('unlocked external input: ' + name)
    for name in ('HOST_EXTRA_CFLAGS', 'HOST_EXTRA_CPPFLAGS', 'HOST_EXTRA_CXXFLAGS',
                 'HOST_EXTRA_LDFLAGS', 'HOST_FLAGS_OPT', 'HOST_FLAGS_STRIP'):
        flags = values.get('CONFIG_' + name, '""')[1:-1].split()
        if any(not re.fullmatch(r'-O[0-3sgz]|-pipe|-g[0-3]?|-f(no-)?(plt|omit-frame-pointer)', flag)
               for flag in flags):
            raise ValueError('unlocked external host flags: ' + name)
    os.utime(p, (EPOCH, EPOCH))
    return raw, values


def key(root, builder, tc_key):
    if not builder or not tc_key:
        raise ValueError('builder and full toolchain key required')
    if any(value and (name in OVERRIDES or name.startswith(OVERRIDE_PREFIXES))
           for name, value in os.environ.items()):
        raise ValueError('environment overrides are outside the bootstrap input lock')
    if any((root / name).exists() or (root / name).is_symlink() for name in ESCAPES):
        raise ValueError('unreviewed make/source escape')
    raw, values = configuration(root)
    if hashlib.sha256(raw).hexdigest() == PREBUILT_CONFIG:
        source = inventory(root, PREBUILT_INPUTS)
        independent = source == PREBUILT_SOURCE
    else:
        source = inventory(root)
        # Native make treats even explicit n/m as nonempty.
        independent = (source in REVIEWED
                       and not any(values.get('CONFIG_' + name) for name in BOUND_SELECTORS)
                       and values.get('CONFIG_RUST_TOOLCHAIN_HOST_PATH', '""') == '""')
    environment = {name: os.environ.get(name) for name in ENVIRONMENT}
    host = os.uname()
    data = ['bootstrap-v3', builder, [host.sysname, host.release, host.version, host.machine], str(root), EPOCH,
            hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), environment,
            hashlib.sha256(cache_config.policy_bytes()).hexdigest(),
            hashlib.sha256(toolchain_archive.policy_bytes()).hexdigest(),
            hashlib.sha256(cache_config.fingerprint_bytes(raw)).hexdigest(), stat.S_IMODE((root / '.config').stat().st_mode),
            source, None if independent else tc_key]
    print('bootstrap contract=' + ('reviewed-independent' if independent else 'full-toolchain-bound'),
          file=sys.stderr)
    return hashlib.sha256(serialized(data)).hexdigest()


ROOTS = ('build_dir/host', 'staging_dir/host')
LIMIT = 1_000_000_000  # Compressed admission cap; decline locally, never delete remote.


def allowed(path):
    return any(path == name or path.startswith(name + '/') for name in ROOTS)


def validate_archive(archive, root):
    members = toolchain_archive.validate_members(archive, root, allowed, bootstrap=True)
    if any(name not in members or not members[name].isdir() for name in ROOTS):
        raise ValueError('incomplete host artifact pair')


def validate_pair(root):
    for name in ROOTS:
        p = root / name
        if p.is_symlink() or not p.is_dir() or not any(p.iterdir()):
            raise ValueError('incomplete/empty host artifact pair')
    binary = root / 'staging_dir/host/bin/ccache'
    if (binary.is_symlink() or not binary.is_file() or not binary.stat().st_size
            or not os.access(binary, os.X_OK)):
        raise ValueError('missing executable host ccache')
    for tool in ('ccache', 'cmake'):
        built = list(root.glob('build_dir/host/' + tool + '-*/.built'))
        stamp = root / ('staging_dir/host/stamp/.' + tool + '_installed')
        if not any(p.is_file() and not p.is_symlink() for p in built) or not stamp.is_file() or stamp.is_symlink():
            raise ValueError('missing bootstrap completion stamps: ' + tool)


def clear_host(root):
    for name in ROOTS:
        p = root / name
        parent = p.parent
        if parent.is_symlink():
            raise ValueError('linked build/staging parent')
        if p.is_symlink():
            p.unlink()
        elif p.exists():
            shutil.rmtree(p)


def restore(root, cache, expected):
    archive = cache / 'bootstrap.tar.gz'
    if not archive.exists():
        clear_host(root)
        print('cold bootstrap')
        return False
    if (archive.is_symlink() or (cache / 'key').is_symlink()
            or (cache / 'key').read_bytes() != expected.encode() + b'\n'):
        raise ValueError('bootstrap key mismatch')
    validate_archive(archive, root)
    clear_host(root)  # Only host roots; never remove an already restored toolchain.
    try:
        subprocess.run(['tar', '--gzip', '--no-same-owner', '-xf', str(archive),
                        '-C', str(root)], check=True)
        validate_pair(root)
    except Exception:
        clear_host(root)
        raise
    print('exact bootstrap restored')
    return True


def pack(root, cache, expected):
    if not expected or '\n' in expected:
        raise ValueError('missing/invalid bootstrap key')
    cache.mkdir(parents=True, exist_ok=True)
    archive, keyfile = cache / 'bootstrap.tar.gz', cache / 'key'
    # Failure/decline leaves no local upload candidate; remote retention is separate.
    archive.unlink(missing_ok=True)
    keyfile.unlink(missing_ok=True)
    validate_pair(root)
    if any((root / name).is_symlink() for name in ('build_dir', 'staging_dir')):
        raise ValueError('linked build/staging parent')
    compressor = 'pigz -1' if shutil.which('pigz') else 'gzip -1'
    try:
        subprocess.run(['tar', '--format=posix', '-I', compressor, '-cf', str(archive),
                        '-C', str(root), *ROOTS], check=True)
        validate_archive(archive, root)
        size = archive.stat().st_size
        print(f'bootstrap: measured compressed bytes={size}, cap={LIMIT}')
        if size > LIMIT:
            archive.unlink()
            print('bootstrap upload declined: over per-entry budget')
            return
        keyfile.write_text(expected + '\n')
    except Exception:
        archive.unlink(missing_ok=True)
        keyfile.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    mode, root, cache, *args = sys.argv[1:]
    root, cache = Path(root).resolve(), Path(cache).resolve()
    if mode == 'key' and len(args) == 2:
        print(key(root, *args))
    elif mode == 'pack' and len(args) == 1:
        pack(root, cache, args[0])
    elif mode == 'restore' and len(args) == 1:
        restore(root, cache, args[0])
    else:
        raise ValueError('usage: key ROOT CACHE BUILDER TC_KEY | pack/restore ROOT CACHE EXPECTED')
