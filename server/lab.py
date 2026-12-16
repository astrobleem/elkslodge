#!/usr/bin/env python3
"""Stage explicitly chosen scratch builds without using the package catalog."""
import argparse
import hashlib
import os
import stat
import tempfile
from pathlib import Path

from server import MAX_BYTES, lab_name


def stage(root, name, source):
    return _stage(root, name, source)[0]


def _stage(root, name, source):
    if not lab_name(name):
        raise ValueError('Use a 1-14 character artifact name (letters, digits, dot, hyphen, underscore)')
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Choose an existing companion root, not a symbolic link')
    lab = root / 'lab'
    lab.mkdir(exist_ok=True)
    if not lab.is_dir() or lab.is_symlink():
        raise ValueError('Lab path must be a real directory')
    if source.is_symlink() or not source.is_file():
        raise ValueError('Choose a regular local build file, not a symbolic link')
    target = lab / name
    if target.exists() or target.is_symlink():
        raise FileExistsError('Artifact already staged; choose a new name')
    temp = None
    try:
        with source.open('rb') as inp:
            size = os.fstat(inp.fileno()).st_size
            if not stat.S_ISREG(os.fstat(inp.fileno()).st_mode) or not 0 < size <= MAX_BYTES:
                raise ValueError('Artifact must be a regular file between 1 byte and 16 MiB')
            with tempfile.NamedTemporaryFile(dir=lab, prefix='.lab-', delete=False) as out:
                temp = Path(out.name)
                digest = hashlib.md5(usedforsecurity=False)  # ELKS md5sum transfer check
                remaining = size
                while remaining:
                    data = inp.read(min(remaining, 65536))
                    if not data:
                        raise ValueError('Source changed during staging')
                    out.write(data)
                    digest.update(data)
                    remaining -= len(data)
                if inp.read(1):
                    raise ValueError('Source changed during staging')
                out.flush()
                os.fsync(out.fileno())
        # Publish a completed file atomically, and never replace an existing name.
        os.link(temp, target)
        return size, digest.hexdigest()
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).parent / 'public')
    parser.add_argument('name')
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    try:
        n, digest = _stage(args.root, args.name, args.source)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f'/lab/{args.name} ({n} bytes)')
    print(f'sh labcheck /tmp/{args.name} {n} {digest}')


if __name__ == '__main__':
    main()
