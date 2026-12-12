"""PAK inspection, path-limited extraction and verified offline packing."""
import argparse
import hashlib
from io import BytesIO
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

from services.file_io import check_output, copy_file_atomically, publish_files
from tools.cli.runtime import integer, mutation_parser, read_parser


def register(domains):
    group = domains.add_parser('pak', help='Inspect, extract and build PAK archives')
    group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    commands = group.add_subparsers(dest='command', required=True)
    sub = read_parser(commands, 'query', 'List archive hashes or resolve paths from a list')
    sub.add_argument('--list', type=Path, help='UTF-8 file with one resource path per line')
    sub.add_argument('--filter', help='case-insensitive substring of a resource path or hash')
    sub.add_argument('--path', action='append', help='exact archive path')
    sub.add_argument('--limit', type=integer, default=100)
    sub.add_argument('--offset', type=integer, default=0)
    sub.set_defaults(inspect=query)
    sub = mutation_parser(commands, 'extract', 'Extract selected paths into a directory')
    sub.add_argument('--path', action='append', required=True, help='repeat for additional paths')
    sub.set_defaults(kind='bundle', run=extract)
    sub = mutation_parser(commands, 'pack', 'Pack a directory with local REE.Packer and verify every entry')
    sub.set_defaults(kind='bundle', run=pack)


def _paths(names):
    from file_handlers.pak.utils import filepath_hash, normalize_pak_path
    paths = {}
    for name in names:
        name = normalize_pak_path(name)
        if not name:
            raise ValueError('Empty archive path')
        key = filepath_hash(name)
        if key in paths and paths[key] != name:
            raise ValueError(f'Conflicting archive names: {paths[key]} and {name}')
        paths[key] = name
    return paths


def _open(stream, paths=None):
    from file_handlers.pak.pakfile import PakFile
    pak = PakFile()
    pak.filepath = str(stream.name)
    pak.read_contents(stream, expected_paths=paths)
    return pak


def query(args):
    if args.limit <= 0 or args.offset < 0:
        raise ValueError('Expected positive limit and nonnegative offset')
    names = args.path or []
    if args.list:
        with args.list.open(encoding='utf-8-sig') as stream:
            names.extend(line.strip() for line in stream if line.strip())
    with args.source.open('rb') as stream:
        pak = _open(stream, _paths(names) if args.list or args.path else None)
    needle = (args.filter or '').casefold()
    rows, total = [], 0
    for e in pak.entries:
        key = f'{e.combined_hash:016X}'
        if needle and needle not in key.casefold() and needle not in (e.path or '').casefold():
            continue
        if args.offset <= total < args.offset + args.limit:
            rows.append(dict(hash=key, path=e.path, size=e.decompressed_size,
                             stored_size=e.stored_size, compression=e.compression))
        total += 1
    return dict(total=total, offset=args.offset, entries=rows)


def _read(stream, pak, entry):
    from file_handlers.pak.pakfile import _read_entry_raw
    output = BytesIO()
    _read_entry_raw(entry, stream, output, chunk_table=pak.chunk_table)
    data = output.getvalue()
    if len(data) != entry.decompressed_size:
        raise ValueError(f'Wrong size for {entry.path}')
    return data


def _target(folder, name):
    if (PureWindowsPath(name).anchor or ':' in name or '\0' in name
            or any(part in ('', '.', '..') or part.endswith((' ', '.')) for part in name.split('/'))):
        raise ValueError(f'Invalid archive path: {name}')
    target = (folder / name).resolve()
    if not target.is_relative_to(folder) or target == folder:
        raise ValueError(f'Path escapes output directory: {name}')
    return target


def extract(args):
    folder = args.output.resolve()
    names = _paths(args.path)
    targets = {name: _target(folder, name) for name in names.values()}
    if len(set(targets.values())) != len(targets):
        raise ValueError('Archive paths resolve to the same output')
    for target in targets.values():
        check_output(target, (args.source,))
    outputs, rows = {}, []
    with args.source.open('rb') as stream:
        pak = _open(stream, names)
        pending = targets.copy()
        for e in pak.entries:
            if e.path not in pending:
                raise ValueError(f'Ambiguous archive path: {e.path}')
            data = _read(stream, pak, e)
            outputs[pending.pop(e.path)] = data
            rows.append(dict(path=e.path, size=len(data), sha256=hashlib.sha256(data).hexdigest()))
        if pending:
            raise ValueError('Missing paths: ' + ', '.join(pending))
    if not args.dry_run:
        publish_files(outputs, inputs=(args.source,))
    return dict(entries=rows, dry_run=args.dry_run)


def pack(args):
    from services.pak.pak_exporter import run_local_packer
    folder, dest = args.source.resolve(), args.output.resolve()
    if not folder.is_dir() or dest.is_relative_to(folder):
        raise ValueError('Expected a directory and an output file outside it')
    files = {p.relative_to(folder).as_posix(): p for p in folder.rglob('*') if p.is_file()}
    if not files:
        raise ValueError('Empty source directory')
    check_output(dest, files.values())
    names = _paths(files)
    with TemporaryDirectory(prefix='reasy-pack-') as tmp:
        candidate = Path(tmp) / 'candidate.pak'
        code, log = run_local_packer(folder, candidate)
        if code or not candidate.is_file():
            raise ValueError(f'Pack failed ({code}): {log.strip()}')
        with candidate.open('rb') as stream:
            pak = _open(stream)
            for entry in pak.entries:
                name = names.pop(entry.combined_hash, None)
                if name is None or _read(stream, pak, entry) != files[name].read_bytes():
                    raise ValueError(f'Packed entry mismatch: {name or entry.combined_hash}')
            if names:
                raise ValueError('Missing packed files: ' + ', '.join(names.values()))
        if not args.dry_run:
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy_file_atomically(candidate, dest, overwrite=True)
        return dict(verified=len(files), size=candidate.stat().st_size, dry_run=args.dry_run)
