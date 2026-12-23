"""Shared exact W1700K release-image validation for firmware helpers."""
import hashlib
from pathlib import Path
import stat


def collect(targets, profile):
    directory = Path(targets) / profile["target"]
    names = tuple(profile["images"])
    suffixes = ('sysupgrade.itb', 'installer.itb', 'chainload-uboot.itb')
    candidates = {p.name for p in directory.glob('*.itb') if p.name.endswith(suffixes)}
    if len(candidates) != len(names) or candidates != set(names):
        raise ValueError("unexpected release image names/count")
    result = []
    for name in sorted(names):
        path = directory / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError("missing, empty or symlink release image: " + path.name)
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        result.append({"name": name, "size": info.st_size,
                       "digest": "sha256:" + digest})
    return result
