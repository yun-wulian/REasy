"""Small entry points into the live parser, independent of the editor window."""
import argparse
from pathlib import Path
import re
import struct

from .catalog import ALIASES, FORMATS, commands, format_name, supports
from .runtime import integer, read_parser


def _page(rows, args):
    if args.offset < 0 or args.limit is not None and args.limit <= 0:
        raise ValueError('Expected a nonnegative offset and positive limit')
    end = args.offset + args.limit if args.limit else len(rows)
    return dict(total=len(rows), offset=args.offset, next_offset=end if end < len(rows) else None,
                results=rows[args.offset:end])


def _subcommands(parser):
    return next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)


def _description(root, path, parser):
    if parser.description:
        return parser.description
    parent = root
    for name in path[:-1]:
        parent = _subcommands(parent).choices[name]
    return next((a.help for a in _subcommands(parent)._choices_actions if a.dest == path[-1]), '')


def _filtered(root, args):
    if args.group and args.group not in _subcommands(root).choices:
        raise ValueError(f'Unknown domain {args.group}. Use discover to list domains')
    for path, cmd in commands(root):
        if args.group and path[0] != args.group:
            continue
        if args.format and not supports(args.format, path):
            continue
        if args.mode and cmd.get_default('kind') != args.mode:
            continue
        yield path, cmd


def discover(root, args):
    if not (args.group or args.mode or args.format):
        domains = _subcommands(root)
        return _page([dict(domain=a.dest, description=a.help) for a in domains._choices_actions], args)
    return _page([dict(command=' '.join(path), kind=cmd.get_default('kind'),
                       description=_description(root, path, cmd)) for path, cmd in _filtered(root, args)], args)


def _normalize(text):
    return re.sub(r'[\s_.\-/]+', '', text.casefold())


def search(root, args):
    from .field_help import terms
    words = [_normalize(w) for w in ' '.join(args.keywords).split()]
    if not words or not all(words):
        raise ValueError('Supply at least one search term')
    hits = []
    for path, cmd in _filtered(root, args):
        name = ' '.join(path)
        description = _description(root, path, cmd)
        fields, aliases = terms(path)
        options = [s for a in cmd._actions if a.dest not in ('help', 'json', 'compact')
                   for s in (*a.option_strings, a.help or '')]
        formats = [fmt for fmt in FORMATS if supports(fmt, path)]
        formats.extend(alias for alias, fmt in ALIASES.items() if fmt in formats)
        groups = [[name], fields, [aliases], [description], formats, options]
        scores = []
        for word in words:
            score = max((12 - 2 * i + (2 if _normalize(text) == word else 0)
                         for i, group in enumerate(groups) for text in group if word in _normalize(text)), default=0)
            if not score:
                break
            scores.append(score)
        if len(scores) != len(words):
            continue
        hit = dict(command=name, kind=cmd.get_default('kind'))
        matched = [f for f in fields if any(w in _normalize(f) for w in words)]
        if matched:
            hit['fields'] = matched
        if not getattr(args, 'compact', False):
            hit.update(description=description, next=['schema', *path, '--fields', '--examples'])
        hits.append((-sum(scores), name, hit))
    result = _page([row for _, _, row in sorted(hits)], args)
    if not hits:
        result['hint'] = 'Try fewer keywords or discover --format FORMAT'
    return result


def identify(path):
    """Route on a bounded header. Version tags and serializer versions can differ."""
    from file_handlers.factory import handler_class_for_data
    from file_handlers.pak.pakfile import MAGIC
    from utils.resource_file_utils import resource_version_from_path
    with path.open('rb') as stream:
        data = stream.read(256)
    if len(data) < 8:
        raise ValueError('Resource header is too short')
    sig = data[:4]
    basis = 'signature'
    if sig == struct.pack('<I', MAGIC):
        name = 'pak'
    elif sig == b'SDF\0':
        name = 'mmtr'
    elif data[4:8] == b'mfs2':
        name = 'motfsm'
    elif sig == b'RSZ\0':
        name = 'wcc' if re.search(r'\.(?:wcc|wcp|wcst|wgs|wss|wcsw|wcss|wcsa|wcsf)(?:\.|$)', path.name, re.I) else 'rsz'
    elif sig == b'RIFF' and data[8:12] == b'WAVE':
        name = 'wem'
    elif sig == b'AKPK':
        name = 'pck'
    elif sig in (b'SBNK', b'SPCK'):
        raise ValueError('Wrapped Wwise files require a supported inner BNK or PCK')
    else:
        try:
            handler = handler_class_for_data(data).__name__
        except ValueError:
            handler = handler_class_for_data(data, path.name).__name__
            if handler not in ('WelHandler', 'MovHandler'):
                raise ValueError('Unrecognized file signature') from None
            basis = 'filename'
        special = {b'PFB\0': 'pfb', b'USR\0': 'user', b'SCN\0': 'scn', b'BKHD': 'bnk'}
        name = special.get(sig) or next((k for k, v in FORMATS.items() if v[0] == handler), None)
        if not name:
            raise ValueError(f'No format entry for {handler}')
    extensions = [name, *(k for k, v in ALIASES.items() if v == name)]
    version = next((v for ext in extensions if (v := resource_version_from_path(str(path), ext)) is not None), None)
    header = None
    if name in ('motfsm', 'gui', 'msg', 'gcf', 'ift', 'uvar', 'motbank', 'mcambank') or data[4:8] == b'mlst':
        header = struct.unpack_from('<I', data)[0]
    elif name in ('tex', 'mesh', 'fol', 'rsz', 'wcc', 'clip') or sig == b'EFX\0':
        header = struct.unpack_from('<I', data, 4)[0]
    elif name in ('pck', 'bnk') and len(data) >= 12:
        header = struct.unpack_from('<I', data, 8)[0]
    elif name == 'pak':
        header = f'{data[4]}.{data[5]}'
    return name, basis, version, header, sig


def inspect_resource(root, args):
    from .formats.efx import SUNBREAK_FORMATS
    name, basis, version, header, sig = identify(args.source)
    handler, groups, scope = FORMATS[name]
    allowed = None
    if sig == b'EFX\0':
        allowed = {'efx': {'query'}}
    elif sig == b'MPLY':
        allowed = {'mesh': {'query'}}
    elif name == 'motlist' and (sig == b'LMT\0' or header in (992, 1296)):
        allowed = {'motion': {'query', 'validate', 'diff'}, 'clip': {'query', 'dump', 'layout', 'validate', 'diff'}}
    elif name == 'cfil' and version not in (3, 7):
        allowed = {}
    elif name in ('mdf2', 'uvs') and version is None:
        allowed = {}
    operations = {}
    for path, cmd in commands(root):
        if not supports(name, path) or len(path) != 2:
            continue
        group, op = path
        if group in ('audio', 'move') or group == 'efx' and name != 'efx' and op != 'convert-sunbreak':
            continue
        if group == 'pak' and op == 'pack' or name == 'mdf2' and group == 'efx':
            continue
        if op == 'convert-sunbreak' and not args.source.name.lower().endswith(tuple(SUNBREAK_FORMATS)):
            continue
        if op == 'audit-sunbreak' and not args.source.name.lower().endswith('.efx.2818730'):
            continue
        if name == 'motlist' and group == 'motion' and op == 'build':
            continue
        if allowed is not None and op not in allowed.get(group, ()):
            continue
        operations.setdefault(group, {}).setdefault(cmd.get_default('kind'), []).append(op)
    primary = groups.split()[0]
    result = dict(format=name, version=version if version is not None else header, header_version=header,
                  handler=handler, identified_by=basis, scope=scope, operations=operations)
    if primary in operations:
        result['next'] = ['discover', primary, '--compact']
        if 'query' in operations[primary].get('read', []):
            options = ['--limit', '5'] if primary in ('motion', 'fsm', 'pak', 'pck') else []
            result['query'] = [primary, 'query', str(args.source), *options, '--compact']
    if getattr(args, 'compact', False):
        result.pop('scope')
        result.pop('handler')
    return result


def register(domains, root):
    for name, help_text, fn in (
        ('discover', 'List domains, then actions for a domain or format', discover),
        ('search', 'Find commands by name, field, option or keyword', search),
        ('inspect', 'Identify one file from its header and list candidate operations', inspect_resource),
    ):
        if name == 'inspect':
            parser = read_parser(domains, name, help_text)
        else:
            parser = domains.add_parser(name, help=help_text, description=help_text)
            parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
            if name == 'discover':
                parser.add_argument('group', nargs='?', help='domain, e.g. fsm')
            else:
                parser.add_argument('keywords', nargs='+', help='all words must match')
                parser.add_argument('--domain', dest='group')
            parser.add_argument('--format', type=format_name, help='file format or extension')
            parser.add_argument('--kind', dest='mode', choices=('read', 'write', 'batch', 'bundle'))
            parser.add_argument('--limit', type=integer, default=10 if name == 'search' else None)
            parser.add_argument('--offset', type=integer, default=0)
        parser.set_defaults(kind='read', command=name, inspect=lambda args, func=fn: func(root, args))
