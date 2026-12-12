"""Discover live CLI registrations and the native handler coverage behind them."""
import argparse
from pathlib import Path
from .runtime import integer


# Domains are separate from formats: several files share an RSZ container,
# and a conversion command can read formats it cannot author independently.
FORMATS = {
    'rsz': ('RszHandler', 'rsz', 'Container and bare RSZ fields and object graphs'),
    'pfb': ('RszHandler', 'pfb rsz', 'Provider elements and typed fields'),
    'scn': ('RszHandler', 'rsz', 'Typed fields. Scene hierarchy uses the scene editor'),
    'user': ('RszHandler', 'rsz', 'Typed fields and arrays'),
    'motlist': ('MotListHandler', 'motion clip move', 'Import to Rise. Wilds MOTLIST writing unavailable'),
    'motfsm': ('MotfsmHandler', 'fsm move', 'Version-specific state and action operations'),
    'clip': ('ClipHandler', 'timeline', 'Standalone CLIP/TML/UCurve keys. Use clip for MOTLIST sequences'),
    'rcol': ('RcolHandler', 'rcol move', 'Requests, shape data and move timing'),
    'efx': ('EfxHandler', 'efx', 'RE Engine structural edits. World EFX inspection'),
    'uvs': ('UvsHandler', 'uvs efx', 'UV sequences and frame selections'),
    'tex': ('TexHandler', 'tex efx', 'Conversion and texture inspection'),
    'dds': ('DdsHandler', 'dds', '2D mip decoding and TEX 28 encoding'),
    'mesh': ('MeshHandler', 'mesh efx', 'MESH LOD, vertex, skin and index buffers. Shape-preserving edits and static VFX conversion'),
    'mdf2': ('MdfHandler', 'mdf efx', 'Material parameters, MMTR paths and texture bindings'),
    'mmtr': (None, 'mmtr', '264-byte SDF program layout with DXBC containers. Replacement is experimental'),
    'bnk': ('SoundHandler', 'bnk audio', 'Playback graphs and complete embedded media'),
    'pck': ('SoundHandler', 'pck', 'Wwise package inventory and complete embedded media extraction'),
    'wem': ('SoundHandler', 'wem audio', 'Media metadata and playback graphs'),
    'wel': ('WelHandler', 'wel', 'Event list'),
    'motbank': ('MotbankHandler', 'motbank', 'Motion bank entries'),
    'mcambank': ('McambankHandler', 'mcambank', 'Camera bank entries'),
    'uvar': ('UvarHandler', 'uvar efx', 'Variables, nested groups, expression nodes, parameters and connections'),
    'msg': ('MsgHandler', 'msg', 'Localized messages'),
    'pak': (None, 'pak', 'Archive operations'),
    'gui': ('GuiHandler', 'gui', 'Objects, typed properties, texture sets, bindings and animation keys on 270020 and 430033'),
    'cfil': ('CfilHandler', 'cfil', 'Collision filter versions 3 and 7'),
    'gcf': ('GcfHandler', 'gcf', 'Font settings and resource tables on layouts 15 and 26'),
    'ift': ('IftHandler', 'ift', 'Icon entries, metrics and UVS atlas resolution on layout 1'),
    'oft': ('OftHandler', 'oft', 'SFNT metadata, export and replacement'),
    'fol': ('FolHandler', 'fol', 'Reader only'),
    'wcc': ('WccHandler', 'rsz', 'Headless RSZ sound container'),
    'mov': ('MovHandler', 'mov', 'External preview only'),
}

RELATED = {
    ('uvs', 'efx'): {'uvs-edit', 'sequence', 'convert-sunbreak'},
    ('tex', 'efx'): {'sequence', 'convert-sunbreak'},
    ('mesh', 'efx'): {'convert-sunbreak'},
    ('mdf2', 'efx'): {'convert-sunbreak'},
    ('uvar', 'efx'): {'convert-sunbreak'},
}


ALIASES = {'motfsm2': 'motfsm', 'mdf': 'mdf2', 'tml': 'clip', 'ucurve': 'clip',
           'mply': 'mesh', 'usr': 'user',
           **dict.fromkeys(('wcp', 'wcst', 'wgs', 'wss', 'wcsw', 'wcss', 'wcsa', 'wcsf'), 'wcc')}


def format_name(value):
    value = value.lower().lstrip('.').split('.')[0]
    name = ALIASES.get(value, value)
    if name not in FORMATS:
        raise argparse.ArgumentTypeError(f'Unknown resource format {value}')
    return name


def supports(name, path):
    domain, *tail = path
    if domain not in FORMATS[name][1].split():
        return False
    allowed = RELATED.get((name, domain))
    return allowed is None or ' '.join(tail) in allowed


def commands(parser, prefix=()):
    sub = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if sub is None:
        yield prefix, parser
    else:
        for name, child in sub.choices.items():
            yield from commands(child, (*prefix, name))


def describe(parser, *, compact=False):
    arguments = []
    for arg in parser._actions:
        if arg.dest == 'help' or arg.help == argparse.SUPPRESS or compact and arg.dest in ('json', 'compact'):
            continue
        info = dict(name=arg.dest, options=arg.option_strings, required=arg.required,
                    repeatable=isinstance(arg, argparse._AppendAction), nargs=arg.nargs,
                    type='flag' if arg.nargs == 0 else getattr(arg.type, '__name__', 'str'))
        if arg.help:
            info['help'] = arg.help
        if arg.choices is not None:
            info['choices'] = list(arg.choices)
        if arg.default is not None and arg.default != argparse.SUPPRESS:
            info['default'] = str(arg.default) if isinstance(arg.default, Path) else arg.default
        if compact:
            info = {k: v for k, v in info.items() if k != 'help' and
                    (k == 'default' or v not in (None, False, []))}
        arguments.append(info)
    return {'kind': parser.get_default('kind'), 'description': parser.description,
            'arguments': arguments, 'exclusive': [
                {'required': group.required, 'arguments': [a.dest for a in group._group_actions]}
                for group in parser._mutually_exclusive_groups]}


def register(domains, root):
    from . import discovery
    discovery.register(domains, root)
    def capabilities(args):
        available = {}
        for path, command in commands(root):
            available.setdefault(path[0], {})[' '.join(path[1:]) or path[0]] = command.get_default('kind')
        if args.format and args.format not in FORMATS:
            raise ValueError(f'Unknown format {args.format}')
        formats = {}
        for name, (handler, groups, scope) in FORMATS.items():
            if args.format and args.format != name:
                continue
            active = [g for g in groups.split() if g in available]
            formats[name] = dict(handler=handler, domains=active, scope=scope,
                                 coverage='cli' if active else 'viewer' if name == 'mov' else 'api')
        if args.format:
            selected = {}
            for domain in formats[args.format]['domains']:
                allowed = RELATED.get((args.format, domain), available[domain])
                selected[domain] = {k: v for k, v in available[domain].items() if k in allowed}
            available = selected
        handlers = {f['handler'] for f in formats.values() if f['handler']}
        covered = {f['handler'] for f in formats.values() if f['handler'] and f['domains']}
        return dict(formats=formats, domains=available, command_count=sum(map(len, available.values())),
                    handler_count=len(handlers), handlers_with_cli=len(covered))

    def schema(args):
        options = (args.source, args.registry, args.node, args.state, args.instance, args.field_path,
                   args.klass, args.position, args.states, args.incoming or None, args.exact or None,
                   args.request_index, args.shape, args.motion, args.sequence, args.scope, args.node_index, args.joint,
                   args.property_index, args.key_index, args.terminal or None, args.id, args.chunk,
                   args.stream, args.lod or None, args.group or None, args.submesh or None)
        if any(v is not None for v in options) and not (args.fields and len(args.path) == 2):
            raise ValueError('For resource-specific fields use schema DOMAIN COMMAND --fields')
        if any(v is not None for v in (args.motion, args.sequence, args.scope, args.node_index, args.joint,
                                        args.property_index, args.key_index, args.terminal or None)) and not (
                args.source and args.motion is not None and args.path[0] in ('motion', 'clip')):
            raise ValueError('Select a motion or clip command with --source and --motion')
        if args.channel is not None and not (args.path == ['motion', 'track-edit'] and args.motion is not None):
            try:
                args.channel = int(args.channel)
            except ValueError:
                raise ValueError('An EFX channel must be an integer. For joint tracks select --source and --motion') from None
        if (isinstance(args.channel, int) or args.material) and not (
                args.source and args.field_path and args.path[0] == 'efx' and args.path[1].startswith(('curve-', 'expression-'))):
            raise ValueError('Select an EFX curve or expression with --source and --field-path')
        if args.shape is not None and (args.request_index is None or args.path != ['rcol', 'userdata-edit']):
            raise ValueError('Select --request-index and --shape for rcol userdata-edit')
        if args.request_index is not None and not (
                args.source and args.path[0] == 'rcol' and args.path[1] in ('request-edit', 'userdata-edit')):
            raise ValueError('--request-index requires a request or userdata edit and --source')
        if (args.id is not None or args.chunk is not None) and not (
                args.source and args.path[0] == 'bnk' and args.path[1] in ('hirc', 'hirc-edit')):
            raise ValueError('Use --id or --chunk with --source for a HIRC command')
        if (args.stream or args.lod or args.group or args.submesh) and not (args.source and args.path[0] == 'mesh'):
            raise ValueError('Use geometry selectors with a mesh source')
        matches = {}
        for path, cmd in commands(root):
            if path[:len(args.path)] != tuple(args.path):
                continue
            item = describe(cmd, compact=getattr(args, 'compact', False))
            if args.fields:
                from .field_help import fields
                metadata = fields(path, args)
                if isinstance(metadata.get('fields'), dict):
                    item['fields'] = metadata.pop('fields')
                    item['field_context'] = metadata
                elif metadata:
                    item['fields'] = metadata
            if args.examples:
                from .examples import examples
                item['examples'] = examples(path, cmd, args, item.get('fields', {}), item.get('field_context', {}))
            matches[' '.join(path)] = item
        if not matches:
            raise ValueError('Unknown command: ' + ' '.join(args.path))
        return {'commands': matches}

    for name, help_text, inspect in (
            ('capabilities', 'List available formats and registered commands', capabilities),
            ('schema', 'Describe command arguments and mutually exclusive options', schema)):
        parser = domains.add_parser(name, help=help_text, description=help_text)
        parser.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
        if name == 'schema':
            parser.add_argument('path', nargs='*', help='domain and optional command')
            parser.add_argument('--examples', action='store_true', help='include sample argument arrays')
            parser.add_argument('--fields', action='store_true', help='show editable field names, types and bounds')
            parser.add_argument('--source', type=Path, help='read actual fields from one selected resource')
            parser.add_argument('--registry', type=Path, help='RSZ registry for the selected resource')
            parser.add_argument('--node', help='FSM node selector')
            selection = parser.add_mutually_exclusive_group()
            selection.add_argument('--state', type=int, help='state position on the selected node')
            selection.add_argument('--states', help='state position range or list for conditions and events')
            selection.add_argument('--incoming', action='store_true', help='events on transitions targeting the node')
            parser.add_argument('--class', dest='klass', help='FSM Action or Event class selector')
            parser.add_argument('--position', type=int, help='FSM Action position')
            parser.add_argument('--exact', action='store_true', help='exact FSM Action class selector')
            parser.add_argument('--instance', type=int, help='RSZ instance to inspect')
            parser.add_argument('--request-index', type=int, help='RCOL request position for userdata fields')
            parser.add_argument('--shape', type=int, help='RCOL shape position within the request group')
            sound = parser.add_mutually_exclusive_group()
            sound.add_argument('--id', type=integer, help='HIRC ShortID')
            sound.add_argument('--chunk', help='BNK settings chunk')
            parser.add_argument('--stream', type=Path, help='streaming mesh companion')
            for selector in ('lod', 'group', 'submesh'):
                parser.add_argument('--' + selector, type=integer, default=0, help='zero-based geometry selection')
            parser.add_argument('--channel', help='EFX channel number or animation channel name')
            parser.add_argument('--material', action='store_true', help='select EFX material channels')
            parser.add_argument('--motion', type=int, help='MotionID for track or embedded sequence inspection')
            parser.add_argument('--scope', choices=('motion', 'override'))
            parser.add_argument('--sequence', type=int)
            joint = parser.add_mutually_exclusive_group()
            joint.add_argument('--node-index', type=int)
            joint.add_argument('--joint')
            parser.add_argument('--property-index', type=int)
            key = parser.add_mutually_exclusive_group()
            key.add_argument('--key-index', type=int)
            key.add_argument('--terminal', action='store_true')
            parser.add_argument('--field-path', help='narrow resource fields to this JSON Pointer path')
            parser.add_argument('--limit', type=int, default=20, help='maximum source children per page')
            parser.add_argument('--offset', type=int, default=0, help='skip source children')
        else:
            parser.add_argument('--format', type=format_name, help='filter by resource format')
        parser.set_defaults(kind='read', command=name, inspect=inspect)
