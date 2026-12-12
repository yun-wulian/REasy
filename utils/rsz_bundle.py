"""Bundled type registries. Materialize only the selected JSON for path-based readers."""
from array import array
from bisect import bisect_left
from functools import lru_cache
import json
import mmap
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

from .app_paths import application_root, cache_directory


def archive_path():
    bundle = getattr(sys, '_MEIPASS', None)
    return Path(bundle) / 'resources/data/rsz.zip' if bundle else None


@lru_cache(maxsize=2)
def _contents(path):
    with ZipFile(path) as archive:
        return {info.filename: (info.CRC, info.file_size) for info in archive.infolist()}


def _archive(root):
    path = archive_path()
    if path and path.is_file() and root == application_root():
        return path
    return None


def _loose(root, name):
    for path in (root / 'resources/data/dumps' / name, root / name):
        if path.is_file():
            return path
    return None


def available(root, name):
    archive = _archive(root)
    return bool(archive and name in _contents(archive)) or _loose(root, name) is not None


def registry_path(root, name):
    if not name or Path(name).name != name or not name.endswith('.json'):
        return None
    archive = _archive(root)
    if not archive or name not in _contents(archive):
        return _loose(root, name)
    crc, size = _contents(archive)[name]
    folder = (Path(os.environ['LOCALAPPDATA']) / 'REasy' if os.getenv('LOCALAPPDATA') else cache_directory())
    dest = folder / 'registries' / f'{crc:08x}' / name
    if not dest.is_file() or dest.stat().st_size != size:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(archive) as source, source.open(name) as stream:
            temp = NamedTemporaryFile(dir=dest.parent, delete=False)
            try:
                with temp:
                    shutil.copyfileobj(stream, temp)
                os.replace(temp.name, dest)
            finally:
                Path(temp.name).unlink(missing_ok=True)
    return dest


@lru_cache(maxsize=32)
def _index(archive, name):
    result = array('Q')
    with ZipFile(archive) as bundle:
        result.frombytes(bundle.read(Path(name).stem + '.idx'))
    if sys.byteorder != 'little':
        result.byteswap()
    return result


@lru_cache(maxsize=8)
def _local_pairs(path, modified, size):
    with path.open('rb') as stream:
        records = json.load(stream)
    return frozenset((int(key, 16), int(entry['crc'], 16)) for key, entry in records.items()
                     if key != 'metadata')


@lru_cache(maxsize=256)
def _local_match(path, modified, size, pairs):
    if not size:
        return False
    # Discard unrelated games without parsing their large field tables.
    with path.open('rb') as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        for type_id, crc in pairs[:4]:
            if not all(any(data.find(f'"{value:{fmt}}"'.encode()) >= 0 for fmt in ('x', '08x'))
                       for value in (type_id, crc)):
                return False
    return _local_pairs(path, modified, size).issuperset(pairs)


def indexed_candidates(probes):
    """Keep MOTFSM's type-only shortlist for files with outdated CRCs."""
    archive = _archive(application_root())
    for name in _contents(archive):
        if not name.endswith('.json'):
            continue
        table = _index(archive, name)
        for type_id in probes:
            index = bisect_left(table, type_id << 32)
            if index == len(table) or table[index] >> 32 != type_id:
                break
        else:
            yield registry_path(application_root(), name)


def matches(name, pairs):
    root = application_root()
    archive = _archive(root)
    if archive and name in _contents(archive):
        table = _index(archive, name)
        for type_id, crc in pairs:
            key = (type_id << 32) | crc
            i = bisect_left(table, key)
            if i == len(table) or table[i] != key:
                return False
        return True
    path = _loose(root, name)
    if not path:
        return False
    stat = path.stat()
    return _local_match(path, stat.st_mtime_ns, stat.st_size, pairs)
