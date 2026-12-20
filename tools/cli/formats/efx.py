"""Inspect the native EFX container and attributes using its file version."""
import json
from pathlib import Path

from file_handlers.efx.efx_file import EfxFile
from file_handlers.efx.ascendance_conversion import SOURCE_VERSIONS
from file_handlers.efx.inspection import document_data
from file_handlers.efx.format_registry import read_efx
from file_handlers.efx.editing import EfxEditor, empty_file, references
from tools.cli.runtime import EditResult, mutation_parser, read_parser

EXPERIMENTAL_WARNING = 'Experimental VFX may not work in game.'
SUNBREAK_FORMATS = {**dict.fromkeys((f'.efx.{v}' for v in SOURCE_VERSIONS), '.efx.2818730'),
                     '.tex.241106027': '.tex.28',
                     '.uvs.8': '.uvs.7', '.mesh.241111606': '.mesh.2109148288', '.uvar.3': '.uvar.3'}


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
    for name, title in [('types', 'Find native attribute and struct fields for this EFX version'),
                        ('channels', 'Read active curve and expression channels on one EFX attribute')]:
        parser = read_parser(commands, name, title)
        parser.add_argument('--limit', type=int, default=20)
        parser.add_argument('--offset', type=int, default=0)
        if name == 'types':
            select = parser.add_mutually_exclusive_group()
            select.add_argument('--attribute', help='exact attribute type name')
            select.add_argument('--struct', dest='struct_name', help='native field class name')
            parser.add_argument('--find', default='', help='substring of attribute or field name')
        else:
            parser.add_argument('--path', required=True, help='entries/0/attributes/0')
            parser.add_argument('--channel', type=int, help='show keyframes or a formula for this channel')
            parser.add_argument('--material', action='store_true', help='select material slots')
        parser.set_defaults(inspect=inspect_layout)
    parser = read_parser(commands, 'audit-sunbreak', 'Check Rise EFX stream bounds, references and spawn groups')
    parser.add_argument('--game-dir', type=Path, help='also verify UVS, TEX, mesh and MDF links in Rise')
    parser.set_defaults(inspect=audit_sunbreak)
    parser = mutation_parser(commands, 'convert-sunbreak',
                             'Convert one Wilds EFX (5571972 or 6227468), TEX, UVS, UVAR or static VFX MESH to Rise. '
                             'Convert linked resources separately.')
    parser.add_argument('--template', action='append', type=Path, default=[],
                        help='native Rise EFX (repeat for more renderers), or one compatible Rise MESH')
    parser.add_argument('--allow-approximations', action='store_true',
                        help='allow reported EFX substitutions and omissions, retaining all binary checks')
    parser.add_argument('--rotate-y-180', action='store_true',
                        help='apply hit direction correction to Transform3D and EmitterShape3D')
    parser.add_argument('--delay-expressions', action='store_true',
                        help='translate fixed Wilds rotation/scale delays into Rise particle-age expressions')
    parser.add_argument('--vfx-root', help='remap Art/VFX links in EFX and UVS to this relative Rise directory')
    parser.add_argument('--bone-map', type=json.loads, help='JSON joint map, use null to detach a binding')
    parser.add_argument('--behavior-registry', type=Path, help='target RSZ registry for additional native scalar behavior fields')
    parser.add_argument('--mesh-stream', type=Path, help='streaming companion for a standalone static MESH')
    parser.add_argument('--lod-index', type=int, help='extract one MESH LOD, default 0 (highest detail)')
    parser.add_argument('--mesh-plan', type=Path, help='material bindings and resource roots, produces a ZIP')
    parser.add_argument('--experimental-vfx', action='store_true', help=EXPERIMENTAL_WARNING)
    parser.set_defaults(run=convert_sunbreak,
                        extra_inputs=lambda args: [p for p in (*args.template, args.mesh_stream, args.mesh_plan,
                                                              args.behavior_registry) if p])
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


def inspect_layout(args):
    from file_handlers.efx.authoring_info import channel_info, layouts
    doc = load_editable(args.source)
    if args.command == 'types':
        return layouts(doc, attribute=args.attribute, struct_name=args.struct_name, find=args.find,
                       offset=args.offset, limit=args.limit)
    return channel_info(doc, args.path, channel=args.channel, material=args.material,
                        offset=args.offset, limit=args.limit)


def audit_sunbreak(args):
    from file_handlers.efx.sunbreak_validation import audit_sunbreak as audit
    if not args.source.name.lower().endswith('.efx.2818730'):
        raise ValueError('Expected a .efx.2818730 file')
    raw = args.source.read_bytes()
    result = {'source': str(args.source), **audit(raw)}
    if args.game_dir:
        from file_handlers.efx.ascendance_assets import audit_render_assets
        from file_handlers.pak.reader import CachedPakReader
        root = args.game_dir.resolve()
        reader = CachedPakReader.from_paks(sorted(str(p) for p in root.glob('*.pak')), game='MHRise')

        def read(name):
            key = 'natives/STM/' + name
            loose = (root / key).resolve()
            if not loose.is_relative_to(root):
                raise ValueError(f'Invalid resource path {key}')
            if loose.is_file():
                return loose.read_bytes()
            stream = reader.get_file(key) if reader.pak_file_priority else None
            if stream is None:
                raise ValueError(f'Missing effect resource {key}')
            return stream.read()

        result['render_assets'] = audit_render_assets(EfxFile.from_bytes(raw, version=2818730), read)
    return result


def _mesh_port(args):
    from file_handlers.efx.ascendance_materials import MeshPort, resource_name
    plan = json.loads(args.mesh_plan.read_text(encoding='utf-8-sig'))
    required = {'source_root', 'rise_root', 'materials'}
    if not isinstance(plan, dict) or not required <= plan.keys() or plan.keys() - required - {'mesh_template'}:
        raise ValueError('Expected source_root, rise_root, materials and optional mesh_template')
    if not args.experimental_vfx and not plan.get('mesh_template'):
        raise ValueError('Mesh plan requires mesh_template')
    if not args.allow_approximations or not args.vfx_root:
        raise ValueError('Static mesh adaptation requires --allow-approximations and --vfx-root')

    def directory(key):
        value = plan[key]
        if not isinstance(value, str) or not value:
            raise ValueError(f'Invalid directory for {key}')
        result = (args.mesh_plan.parent / value).resolve()
        if not result.is_dir():
            raise ValueError(f'Missing resource directory {result}')
        return result

    def reader(root):
        def read(path):
            file = (root / resource_name(path)).resolve()
            if not file.is_relative_to(root):
                raise ValueError(f'Resource outside {root}: {path}')
            return file.read_bytes()
        return read

    origin = directory('source_root')
    relative = args.source.resolve().relative_to(origin).as_posix()
    port = MeshPort(reader(origin), reader(directory('rise_root')), args.vfx_root,
                    plan.get('mesh_template'), plan['materials'])
    return port, port.paths(relative.rsplit('.', 1)[0])


def convert_sunbreak(args):
    from file_handlers.efx.ascendance_assets import EffectPaths, convert_tex, convert_uvs, preserve_uvar
    from file_handlers.efx.ascendance_conversion import Converter
    from file_handlers.efx.sunbreak_validation import audit_sunbreak as audit
    suffix = next((v for k, v in SUNBREAK_FORMATS.items() if args.source.name.lower().endswith(k)), None)
    if suffix is None:
        raise ValueError('Unsupported Wilds effect asset or source version')
    if args.mesh_plan and suffix != '.efx.2818730':
        raise ValueError('--mesh-plan requires a Wilds EFX input')
    if args.behavior_registry and suffix != '.efx.2818730':
        raise ValueError('--behavior-registry requires a Wilds EFX input')
    if args.experimental_vfx and (suffix != '.efx.2818730' or not args.allow_approximations):
        raise ValueError('--experimental-vfx requires EFX and --allow-approximations')
    if (args.mesh_stream or args.lod_index is not None) and suffix != '.mesh.2109148288':
        raise ValueError('--mesh-stream and --lod-index require a MESH input')
    output_suffix = '.zip' if args.mesh_plan else suffix
    if not args.output.name.lower().endswith(output_suffix):
        raise ValueError(f'Output filename must end with {output_suffix}')
    raw = args.source.read_bytes()
    paths = EffectPaths(args.vfx_root)
    if paths.root and suffix not in ('.efx.2818730', '.uvs.7'):
        raise ValueError('--vfx-root applies only to EFX and UVS')
    if suffix == '.efx.2818730':
        source = read_efx(raw, str(args.source), game='MHWilds')
        if source.build_validated() != raw:
            raise ValueError('Wilds EFX changed on round trip')
        port, effect_path = _mesh_port(args) if args.mesh_plan else (None, None)
        from utils.type_registry import TypeRegistry
        converter = Converter([load_editable(p) for p in args.template],
                              behavior_registry=TypeRegistry(str(args.behavior_registry)) if args.behavior_registry else None,
                              allow_approximations=args.allow_approximations, mesh_port=port,
                              experimental_vfx=args.experimental_vfx, delay_expressions=args.delay_expressions)
        document = converter.document(source, direction=args.rotate_y_180, bone_map=args.bone_map)
        if port:
            result, counts = port.package(document, effect_path)
            paths = port.paths
            details = {'effect_path': effect_path, 'mesh_layers': port.layers, 'render_assets': counts,
                       'files': sorted(port.files)}
            if port.billboards:
                details['billboards'] = port.billboards
        else:
            paths.rebase(document)
            result = document.build_validated()
            details = audit(result)
        if args.experimental_vfx:
            details['warning'] = EXPERIMENTAL_WARNING
        if (converter.issues or args.experimental_vfx) and not getattr(args, 'json', False):
            import sys
            if args.experimental_vfx:
                print(EXPERIMENTAL_WARNING, file=sys.stderr)
            else:
                print(f'EFX approximations: {converter.summary()}. Use --json for affected paths.', file=sys.stderr)
        return EditResult(result, {**details, 'issues': converter.issues, 'links': paths.links,
                                   'bone_map': args.bone_map, 'rotate_y_180': args.rotate_y_180,
                                   'external_assets_verified': False})
    if args.rotate_y_180 or args.allow_approximations or args.bone_map is not None or args.delay_expressions:
        raise ValueError('Joint, delay, direction and approximation options apply only to EFX')
    if suffix == '.mesh.2109148288':
        from file_handlers.efx.ascendance_mesh import build_rise_static_mesh
        if len(args.template) != 1 or not args.template[0].name.lower().endswith(suffix):
            raise ValueError('Specify one native Rise .mesh.2109148288 template')
        result = build_rise_static_mesh(raw, args.template[0].read_bytes(),
                                        streaming=args.mesh_stream.read_bytes() if args.mesh_stream else None,
                                        lod_index=args.lod_index or 0)
    else:
        if args.template:
            raise ValueError('UVS, UVAR and TEX conversion do not use templates')
        if suffix == '.uvs.7':
            result = convert_uvs(raw, paths)
        elif suffix == '.uvar.3':
            result = preserve_uvar(raw)
        else:
            result = convert_tex(raw)
    return EditResult(result, {'target': suffix, 'links': paths.links})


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
