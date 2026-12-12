"""Consistent inspection and verified edits for native document adapters."""
import argparse
from importlib import import_module
from pathlib import Path

from services.resource_edits import differences, parts, resolve, verify_values, json_value
from tools.cli.runtime import EditResult, add_batch, integer, mutation_parser, read_parser

ARRAY = ('set', 'insert', 'copy', 'move', 'delete')
FORMATS = {
    'timeline': ('file_handlers.clip.authoring.Timeline', ARRAY,
                 'properties/0/keys or properties/0/keys/0/value'),
    'gui': ('file_handlers.gui.layout_edits.Layout', ARRAY,
            'objects/0/properties/0/value, bindings, assets or animations/0/tracks/0/keys'),
    'gcf': ('services.interface_edits.Fonts', ARRAY, 'font_slots/0/asset_paths/0, message_asset_paths or localize_assets'),
    'ift': ('services.interface_edits.Icons', ARRAY, 'entries or entries/0/uv_pattern_no'),
    'msg': ('services.table_edits.Messages', ARRAY, 'entries/0/content/0, entries, languages or user_params'),
    'wel': ('services.table_edits.Events', ARRAY, 'events/0/mEventId or events'),
    'cfil': ('services.table_edits.Filters', ARRAY, 'mask_ids (v3) or mask_guids (v7)'),
    'mdf': ('services.visual_edits.Materials', ARRAY, 'materials, materials/0/parameters or materials/0/mmtr_path'),
    'uvs': ('services.visual_edits.TextureAnimation', ARRAY, 'textures/0/path or sequences/0/patterns'),
    'uvar': ('file_handlers.uvar.authoring.Variables', ARRAY, 'variables/0/value, variables/0/expression/nodes or embedded/0/variables'),
    'motbank': ('services.bank_edits.Bank', ARRAY, 'items/0/path or items'),
    'mcambank': ('services.bank_edits.Bank', ARRAY, 'items/0/path or items'),
}


def register(domains):
    for domain, (_, ops, hint) in FORMATS.items():
        group = domains.add_parser(domain, help=f'{domain.upper()} inspection and editing')
        group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
        commands = group.add_subparsers(dest='command', required=True)
        for op in ('query', 'get', 'diff', 'validate'):
            sub = read_parser(commands, op, f'{op.title()} {domain.upper()} data')
            if op == 'get':
                sub.add_argument('--path', required=True, help=hint)
            if op == 'diff':
                sub.add_argument('--other', type=Path, required=True)
            sub.set_defaults(inspect=inspect)
        for op in ops:
            sub = mutation_parser(commands, op, f'{op.title()} a {domain.upper()} field or array item')
            sub.add_argument('--path', required=True, help=hint)
            if op in ('set', 'insert'):
                sub.add_argument('--value', required=True, type=json_value, help='JSON value')
            if op != 'set':
                sub.add_argument('--index', type=integer, required=op in ('delete', 'move'))
            if op in ('copy', 'move'):
                sub.add_argument('--from', dest='from_index', type=integer, required=True)
            if op == 'copy' and domain == 'uvar':
                sub.add_argument('--name', dest='value', help='required for variable copies, omitted for expression items')
            if op == 'copy' and domain == 'ift':
                sub.add_argument('--name', dest='value', required=True, help='unique icon name')
            if op == 'copy' and domain == 'msg':
                group = sub.add_mutually_exclusive_group(required=True)
                group.add_argument('--name', dest='value', help='new entry or parameter name')
                group.add_argument('--code', dest='value', type=integer, help='new language code')
            if op == 'copy' and domain == 'mdf':
                sub.add_argument('--name', help='name of the new material or binding')
                sub.add_argument('--donor', type=Path, help='same-layout MDF2 source for materials')
                sub.set_defaults(extra_inputs=lambda args: (args.donor,))
            sub.set_defaults(run=change)
        if domain == 'mdf':
            from . import transfer
            transfer.configure(commands, domain)
            from .shaders import material_commands
            material_commands(commands)
        if domain == 'msg':
            from . import msg
            msg.configure(commands)
        if domain == 'ift':
            sub = read_parser(commands, 'atlas', 'Check icon bindings against UVS or resolve a named glyph')
            sub.add_argument('--uvs', type=Path, required=True)
            sub.add_argument('--name')
            sub.set_defaults(inspect=atlas)
        if ops:
            add_batch(commands, prefix=(domain,))


def atlas(args):
    from dataclasses import asdict
    icons = load('ift', args.source, args.source.read_bytes()).file
    uvs = load('uvs', args.uvs, args.uvs.read_bytes()).doc
    if args.name is not None:
        glyph = icons.resolve(args.name, uvs)
        if glyph is None:
            raise ValueError('Icon or UV pattern not found')
        return asdict(glyph)
    return asdict(icons.validate_uvs(uvs))


def load(domain, path, raw):
    module, name = FORMATS[domain][0].rsplit('.', 1)
    return getattr(import_module(module), name)(domain, raw, path)


def verified(args, model, expected):
    data = model.write()
    if not data:
        raise ValueError(f'Empty {args.domain} output')
    reopened = load(args.domain, args.source, data).snapshot()
    verify_values(expected, reopened)
    return data, reopened


def inspect(args):
    raw = args.source.read_bytes()
    model = load(args.domain, args.source, raw)
    fields = model.snapshot()
    if args.command == 'get':
        return dict(path=args.path, value=resolve(fields, parts(args.path)))
    if args.command == 'validate':
        verified_data, _ = verified(args, model, fields)
        return dict(valid=True, identical=verified_data == raw)
    if args.command == 'diff':
        other = load(args.domain, args.other, args.other.read_bytes()).snapshot()
        return dict(changes=list(differences(fields, other)))
    if args.domain == 'mdf':
        from file_handlers.mdf.transfer import inspect_materials
        return dict(data=fields, **inspect_materials(model.doc))
    return dict(data=fields)


def change(args):
    model = load(args.domain, args.source, args.source.read_bytes())
    before = model.snapshot()
    kwargs = {}
    if args.domain == 'mdf' and args.command == 'copy':
        kwargs['name'] = args.name
        if args.donor:
            kwargs['donor'] = load(args.domain, args.donor, args.donor.read_bytes()).doc
    model.change(args.command, parts(args.path), value=getattr(args, 'value', None),
                 at=getattr(args, 'index', None), source=getattr(args, 'from_index', None), **kwargs)
    raw, after = verified(args, model, model.snapshot())
    return EditResult(raw, dict(changes=list(differences(before, after))))
