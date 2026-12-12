"""Inspect the native EFX container and attributes using its file version."""
import json
from pathlib import Path

from file_handlers.efx.efx_file import EfxFile
from file_handlers.efx.inspection import document_data
from file_handlers.efx.format_registry import read_efx
from file_handlers.efx.editing import EfxEditor, empty_file, references
from tools.cli.runtime import EditResult, mutation_parser, read_parser


def query(args):
    if args.game_dir:
        from file_handlers.motion.motlist_handler import MotListHandler
        from file_handlers.motion.preview.mhr_assets import MhrPreviewAssets, preview_context
        assets = MhrPreviewAssets(preview_context(MotListHandler(), args.game_dir))
        source, data = assets.resource(str(args.source).replace('\\', '/'))
        if not data:
            raise ValueError(f'Game resource not found: {args.source}')
    else:
        source, data = str(args.source.resolve()), args.source.read_bytes()
    document = read_efx(data, source)
    return {"source": source, "size": len(data), **document_data(document)}


def register_edits(commands):
    from .efx_sequence import configure
    configure(commands)
    channel_commands = ('curve-set', 'curve-delete', 'expression-set', 'expression-delete')
    for command in ('set', 'insert', 'copy', 'delete', 'move', 'replace', 'parameter-value', 'material-value', 'import', 'preset-export', 'preset-import', 'apply', 'new', *channel_commands):
        parser = mutation_parser(commands, command, f'{command.title()} EFX data with verified structural editing')
        if command in ('set', 'insert', 'copy', 'delete', 'move', 'replace', 'parameter-value', 'material-value', 'import', 'preset-import', *channel_commands):
            parser.add_argument('--path', required=True, help='list-position path, e.g. entries/0/attributes/1/fields/LocalPosition')
        if command in ('set', 'insert', 'replace', 'parameter-value', 'material-value', 'curve-set', 'expression-set'):
            parser.add_argument('--value', required=True, type=json.loads, help='JSON scalar, vector, or object')
        if command in ('insert', 'copy', 'move', 'import', 'preset-import'):
            parser.add_argument('--index', type=int, required=command == 'move')
        if command in ('copy', 'import', 'preset-export'):
            parser.add_argument('--from', dest='copy_source', required=True, help='source path in this EFX document')
        if command in ('copy', 'import', 'preset-import'):
            parser.add_argument('--name', help='name for the new entry, group, or bone')
        if command in ('import', 'preset-import'):
            parser.add_argument('--donor', type=Path, required=True)
            parser.add_argument('--conflicts', choices=('rename', 'error'), default='rename')
            parser.set_defaults(extra_inputs=lambda args: (args.donor,))
        if command == 'apply':
            parser.add_argument('--plan', type=Path, required=True, help='JSON array of EFX operation objects')
            parser.set_defaults(extra_inputs=plan_inputs)
        if command == 'new':
            parser.add_argument('--dimension', type=int, choices=(0, 1), default=1)
        if command in channel_commands:
            parser.add_argument('--channel', type=int, required=True, help='zero-based channel bit or material slot')
            parser.add_argument('--indices', type=json.loads, help='explicit native material indices table')
        if command.startswith('expression-'):
            parser.add_argument('--material', action='store_true')
            parser.add_argument('--headers', type=json.loads, help='explicit shader-specific material header values')
        if command.startswith('curve-'):
            parser.add_argument('--bits', type=json.loads, help='explicit material curve flag words')
        parser.set_defaults(run=edit)
    parser = read_parser(commands, 'references', 'Inspect EFX group membership and particle action references')
    parser.set_defaults(inspect=query_references)
    parser = read_parser(commands, 'sample', 'Sample the editor particle preview at one frame')
    parser.add_argument('--entry', type=int, required=True, help='zero-based entry index')
    parser.add_argument('--frame', type=float, required=True)
    parser.add_argument('--seed', type=int, default=0)
    parser.set_defaults(inspect=sample_particles)
    parser = mutation_parser(commands, 'render', 'Render a Rise or Sunbreak hit preview to PNG')
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--entry', action='append', type=int, help='entry index, repeatable')
    target.add_argument('--group', help='exact effect group name')
    parser.add_argument('--game-dir', type=Path, help='Rise directory containing the texture and UVS archives')
    parser.add_argument('--frame', type=float, default=4.)
    parser.add_argument('--renderer', choices=('cpu', 'gpu'), default='cpu')
    parser.add_argument('--exposure', type=float, default=0.)
    parser.add_argument('--no-bloom', action='store_true')
    parser.add_argument('--anchor', action='append', nargs=4, metavar=('BONE', 'X', 'Y', 'Z'),
                        help='local endpoint for a bone-bound strain ribbon, repeatable')
    parser.set_defaults(run=render)


def render(args):
    import math
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication
    from file_handlers.efx.hit_preview_window import (
        RISE_VERSIONS, SUPPORTED_TYPES, RisePreviewFiles, emitter_type, load_emitter, render_image)
    if args.output.suffix.lower() != '.png':
        raise ValueError('Use a .png output path')
    if not math.isfinite(args.frame) or args.frame < 0 or not -4 <= args.exposure <= 4:
        raise ValueError('Expected a nonnegative finite frame and exposure in [-4, 4]')
    doc = load_editable(args.source)
    if doc.version not in RISE_VERSIONS:
        raise ValueError('Hit preview requires a Rise or Sunbreak EFX')
    indices = args.entry
    if args.group is not None:
        groups = [group for group in doc.groups if group.name == args.group]
        if len(groups) != 1:
            raise ValueError('Select one existing effect group by name')
        indices = groups[0]['indices']
    files = RisePreviewFiles(args.game_dir, args.source.resolve())
    anchors = {}
    for bone, *coords in args.anchor or ():
        xyz = tuple(map(float, coords))
        if bone in anchors or not all(map(math.isfinite, xyz)):
            raise ValueError(f'Expected one finite position for {bone!r}')
        anchors[bone] = xyz
    rendered, omitted, textures = [], [], {}
    for index in indices:
        if not 0 <= index < len(doc.entries):
            raise ValueError(f'Invalid EFX entry {index}')
        entry = doc.entries[index]
        try:
            if emitter_type(entry) not in SUPPORTED_TYPES:
                raise ValueError('Unsupported emitter type')
            rendered.append(load_emitter(entry, files, textures, anchors=anchors))
        except (ValueError, OSError, IndexError, KeyError) as exc:
            if args.entry:
                raise ValueError(f'Entry {index}: {exc}') from exc
            omitted.append(dict(entry=index, reason=str(exc)))
    if not rendered:
        raise ValueError(f'No drawable emitters: {omitted}')
    renderer = None
    try:
        if args.renderer == 'gpu':
            from file_handlers.efx.hit_gpu import HitRenderer
            app = QApplication.instance() or QApplication([])
            renderer = HitRenderer()
        image = render_image(rendered, args.frame, renderer=renderer, exposure=args.exposure, bloom=not args.no_bloom)
        device = renderer.device if renderer else 'CPU'
    except (ImportError, RuntimeError) as exc:
        raise ValueError(str(exc)) from exc
    finally:
        if renderer:
            renderer.close()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not image.save(buffer, 'PNG'):
        raise ValueError('Failed to encode preview')
    data = bytes(buffer.data())
    reopened = QImage.fromData(data)
    if reopened.isNull() or reopened != image.convertToFormat(reopened.format()):
        raise ValueError('PNG did not preserve the rendered image')
    return EditResult(data, dict(frame=args.frame, device=device, rendered=len(rendered), omitted=omitted))


def sample_particles(args):
    from dataclasses import asdict
    from file_handlers.efx.preview import ParticlePreview
    document = load_editable(args.source)
    if not 0 <= args.entry < len(document.entries):
        raise ValueError('Entry index outside the EFX entry table')
    model = ParticlePreview(document.entries[args.entry], args.seed)
    return {'entry': args.entry, 'frame': args.frame, 'seed': args.seed, 'coverage': model.coverage(),
            'particles': [asdict(particle) for particle in model.sample(args.frame)]}


def load_editable(path):
    document = read_efx(path.read_bytes(), str(path))
    if not isinstance(document, EfxFile):
        raise ValueError('EFX editing is currently available for RE Engine containers, not MHW')
    return document


def plan_inputs(args):
    operations = json.loads(args.plan.read_text(encoding='utf-8-sig'))
    paths = [args.plan]
    if not isinstance(operations, list) or not all(isinstance(op, dict) for op in operations):
        raise ValueError('An EFX plan must contain operation objects')
    paths.extend(args.plan.parent / op['donor'] for op in operations if 'donor' in op)
    return paths


def query_references(args):
    document = load_editable(args.source)
    return {'source': str(args.source.resolve()), 'version': document.version, 'references': references(document)}


def edit(args):
    document = load_editable(args.source)
    if args.command == 'preset-export':
        from file_handlers.efx.templates import export_template
        return EditResult(export_template(document, args.copy_source).encode('utf-8'), {'version': document.version, 'source_path': args.copy_source})
    if args.command == 'new':
        return EditResult(empty_file(document.version, args.dimension).build_validated(), {'version': document.version})
    editor = EfxEditor(document)
    if args.command == 'apply':
        operations = json.loads(args.plan.read_text(encoding='utf-8-sig'))
        if not isinstance(operations, list) or not operations or not all(isinstance(op, dict) for op in operations):
            raise ValueError('An EFX plan must be a nonempty array of operation objects')
    else:
        op = {'op': args.command, 'path': args.path}
        for key in ('value', 'index', 'name', 'conflicts', 'channel', 'indices', 'material', 'bits', 'headers'):
            value = getattr(args, key, None)
            if value is not None:
                op[key] = value
        if args.command in ('copy', 'import'):
            op['source'] = args.copy_source
        if args.command in ('import', 'preset-import'):
            op['donor'] = str(args.donor.resolve())
        operations = [op]
    results = []
    for original in operations:
        operation = dict(original)
        donor = None
        if operation['op'] in ('import', 'preset-import'):
            path = Path(operation.pop('donor'))
            if not path.is_absolute() and args.command == 'apply':
                path = args.plan.parent / path
            if operation['op'] == 'preset-import':
                from file_handlers.efx.templates import import_template
                donor, source = import_template(path.read_text(encoding='utf-8-sig'))
                operation.update(op='import', source=source)
            else:
                donor = load_editable(path)
        results.append(editor.apply(operation, donor=donor))
    return EditResult(editor.document.build_validated(), {'version': document.version, 'operations': operations, 'paths': results})
