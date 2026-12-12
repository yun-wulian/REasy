"""Standalone soundbank/media, font and foliage operations."""
import argparse
from dataclasses import asdict
from pathlib import Path

from tools.cli.runtime import EditResult, integer, mutation_parser, read_parser


def register(domains):
    for name, callback in [('bnk', bank), ('pck', package), ('wem', media), ('oft', font), ('fol', foliage)]:
        group = domains.add_parser(name, help=f'Inspect {name.upper()} files')
        group.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
        commands = group.add_subparsers(dest='command', required=True)
        sub = read_parser(commands, 'query', f'Read {name.upper()} metadata')
        sub.set_defaults(inspect=callback)
        if name == 'pck':
            sub.add_argument('--limit', type=integer, default=25)
            sub.add_argument('--offset', type=integer, default=0)
            sub = mutation_parser(commands, 'extract', 'Extract a complete packaged WEM or BNK')
            sub.set_defaults(run=package)
            sub.add_argument('--id', type=integer, required=True)
            for parser in (commands.choices['query'], sub):
                parser.add_argument('--table', choices=('banks', 'sounds', 'externals'))
                parser.add_argument('--language', type=integer, help='language ID')
        if name == 'bnk':
            from file_handlers.sound.authoring import OPERATIONS
            for command in ('hirc', 'hirc-edit'):
                if command == 'hirc':
                    parser = read_parser(commands, command, 'Inspect HIRC fields, references or bank settings')
                    parser.add_argument('--targets-at', type=integer, help='list compatible targets for this reference offset')
                    parser.add_argument('--find', default='', help='field path substring')
                    parser.add_argument('--offset', type=integer, default=0)
                    parser.add_argument('--limit', type=integer, default=20)
                    parser.set_defaults(inspect=hirc)
                else:
                    from services.resource_edits import json_value
                    parser = mutation_parser(commands, command, 'Edit a decoded HIRC graph object or settings chunk')
                    parser.add_argument('--operation', choices=OPERATIONS, default='fields')
                    parser.add_argument('--value', type=json_value, help='JSON payload for the operation')
                    parser.set_defaults(run=hirc)
                target = parser.add_mutually_exclusive_group(required=True)
                target.add_argument('--id', type=integer, help='unique HIRC object ShortID')
                target.add_argument('--chunk', help='settings chunk name')
            for op in ('extract', 'replace'):
                sub = mutation_parser(commands, op, f'{op.title()} one complete embedded WEM')
                sub.add_argument('--id', type=integer, required=True, help='media source ID')
                if op == 'replace':
                    sub.add_argument('--wem', type=Path, required=True)
                    sub.set_defaults(extra_inputs=lambda args: (args.wem,))
                sub.set_defaults(run=bank)
        if name == 'oft':
            sub.add_argument('--face', type=integer, default=0)
            sub = read_parser(commands, 'glyphs', 'Inspect glyph coverage, advances, bearings and pair kerning')
            sub.add_argument('--text', required=True)
            sub.add_argument('--face', type=integer, default=0)
            sub.add_argument('--vertical', action='store_true')
            sub.set_defaults(inspect=font)
            sub = mutation_parser(commands, 'export', 'Export the native SFNT font data')
            sub.set_defaults(run=font)
            sub = mutation_parser(commands, 'replace', 'Replace the SFNT payload in an OFT container')
            sub.add_argument('--font', type=Path, required=True)
            sub.set_defaults(run=font, extra_inputs=lambda args: (args.font,))


def _metadata(data):
    from file_handlers.sound.bnk_parser import parse_wem_metadata
    result = parse_wem_metadata(data)
    if result.media_kind.value == 'unknown':
        raise ValueError('Unrecognized media payload')
    return dict(asdict(result), media_kind=result.media_kind.value)


def media(args):
    return _metadata(args.source.read_bytes())


def package(args):
    from file_handlers.sound.pck_codec import parse_pck_layout
    data = args.source.read_bytes()
    layout = parse_pck_layout(data)
    if layout is None:
        raise ValueError('Invalid AKPK layout')
    entries = [e for t in layout.tables for e in t.entries
               if (args.table is None or args.table == t.kind)
               and (args.language is None or e.language_id == args.language)]
    if args.command == 'query':
        if args.limit < 1 or args.offset < 0:
            raise ValueError('Expected a positive limit and nonnegative offset')
        return dict(version=layout.version, total=len(entries), offset=args.offset,
                    entries=[asdict(e) for e in entries[args.offset:args.offset + args.limit]])
    matches = [e for e in entries if e.entry_id == args.id]
    if len(matches) != 1:
        raise ValueError(f'Expected one PCK entry, found {len(matches)}. Select --table and --language')
    entry = matches[0]
    if not entry.available:
        raise ValueError('PCK entry has no complete local payload')
    payload = data[entry.offset:entry.offset + entry.length]
    return EditResult(payload, asdict(entry))


def hirc(args):
    from file_handlers.sound import authoring
    from file_handlers.sound.bnk_parser import parse_bnk
    data = args.source.read_bytes()
    if data[:4] != b'BKHD':
        raise ValueError('Expected a BNK soundbank')
    if args.command == 'hirc':
        return authoring.inspect(parse_bnk(data), short_id=args.id, chunk=args.chunk,
                                 targets_at=args.targets_at, find=args.find, offset=args.offset, limit=args.limit)
    output, details = authoring.edit(data, short_id=args.id, chunk=args.chunk, operation=args.operation, value=args.value)
    return EditResult(output, details)


def bank(args):
    from file_handlers.sound.bnk_parser import extract_embedded_wem, parse_bnk, rewrite_soundbank
    data = args.source.read_bytes()
    if data[:4] != b'BKHD':
        raise ValueError('Expected a BNK soundbank')
    doc = parse_bnk(data)
    if args.command == 'query':
        return dict(version=doc.bank_version, id=doc.bank_id, warnings=doc.warnings,
                    settings=[c.chunk_id for c in doc.bank_chunks],
                    objects=[dict(type=obj.type_name, id=obj.object_id, actions=list(obj.event_action_ids),
                                  target=obj.action_target_id, children=list(obj.child_ids)) for obj in doc.objects],
                    tracks=[dict(asdict(t), media_kind=t.media_kind.value) for t in doc.tracks])
    matches = [t for t in doc.tracks if t.source_id == args.id and t.available and t.payload_complete]
    if len(matches) != 1:
        raise ValueError(f'Expected one complete embedded source, found {len(matches)}')
    old = extract_embedded_wem(data, matches[0])
    if args.command == 'extract':
        return EditResult(old, _metadata(old))
    replacement = args.wem.read_bytes()
    meta = _metadata(replacement)
    if meta['media_kind'] != _metadata(old)['media_kind']:
        raise ValueError('Mismatched Wwise media type')
    raw = rewrite_soundbank(data, {args.id: replacement}, parsed_result=doc)
    check = parse_bnk(raw)
    if [t.source_id for t in check.tracks] != [t.source_id for t in doc.tracks]:
        raise ValueError('Soundbank source list changed')
    for before, after in zip(doc.tracks, check.tracks):
        if before.available:
            expected = replacement if before.source_id == args.id else extract_embedded_wem(data, before)
            if extract_embedded_wem(raw, after) != expected:
                raise ValueError(f'Embedded media mismatch for {before.source_id}')
    return EditResult(raw, dict(source_id=args.id, media=meta, warnings=check.warnings))


def font(args):
    from file_handlers.oft.oft_file import OftFile
    from utils.resource_file_utils import resource_version_from_path
    version = resource_version_from_path(str(args.source), 'oft')
    doc = OftFile.from_bytes(args.source.read_bytes(), version=version)
    if args.command == 'replace':
        doc.sfnt_data = args.font.read_bytes()
    face = doc.font(face_index=getattr(args, 'face', 0), allow_missing_vmtx=args.command != 'replace')
    info = dict(version=doc.version, family=face.family_name, name=face.full_name, glyphs=face.glyph_count,
                faces=len(face.face_offsets), vertical_metrics=bool(face.vertical_metrics),
                warnings=[*face.metric_diagnostics, *face.cmap_diagnostics])
    if args.command == 'glyphs':
        if args.vertical and not face.vertical_metrics:
            raise ValueError('This face has no vertical metrics')
        result = []
        previous = None
        for ch in args.text:
            glyph = face.glyph_index(ord(ch))
            result.append(dict(character=ch, codepoint=ord(ch), glyph=glyph, missing=glyph == 0,
                               metrics=asdict(face.glyph_metric(glyph, vertical=args.vertical)),
                               kerning=None if previous is None or args.vertical else face.kerning(previous, glyph)))
            previous = glyph
        return dict(info, units_per_em=face.units_per_em, face=args.face, characters=result)
    if args.command == 'query':
        return info
    if args.command == 'export':
        return EditResult(doc.sfnt_data, info)
    raw = doc.write()
    if OftFile.from_bytes(raw, version=version).sfnt_data != doc.sfnt_data:
        raise ValueError('Reopened font differs')
    return EditResult(raw, info)


def foliage(args):
    from file_handlers.fol.fol_file import FolFile
    doc = FolFile()
    if not doc.read(args.source.read_bytes()):
        raise ValueError('Invalid FOL asset')
    return dict(version=doc.version, groups=len(doc.groups), extended=doc.uses_extended_group_layout)
