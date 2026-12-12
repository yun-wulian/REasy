"""Select and verify native resident and streamed mesh buffers."""
from pathlib import Path
from services.file_io import check_output, publish_files
from services.resource_edits import json_value
from tools.cli.runtime import EditResult, add_batch, integer, read_parser, mutation_parser
from utils.resource_file_utils import resource_version_from_path


def register(commands):
    for op, label in [('geometry', 'Read a submesh and page its buffer data'),
                      ('edit', 'Edit native resident geometry in an existing submesh'),
                      ('edit-pair', 'Edit a streamed mesh and publish both buffers together')]:
        if op == 'geometry':
            sub = read_parser(commands, op, label)
            sub.add_argument('--limit', type=integer, default=20)
            sub.set_defaults(inspect=geometry)
        else:
            sub = mutation_parser(commands, op, label)
            group = sub.add_mutually_exclusive_group(required=True)
            group.add_argument('--value', type=json_value, help='JSON array of replacement records')
            group.add_argument('--data', type=Path, help='file containing a JSON array')
            if op == 'edit-pair':
                sub.add_argument('--output-stream', type=Path, required=True)
                sub.set_defaults(kind='bundle', run=geometry)
            else:
                sub.set_defaults(run=geometry, extra_inputs=lambda a: (a.stream, a.data))
        sub.add_argument('--stream', type=Path, required=op == 'edit-pair', help='corresponding streaming data')
        sub.add_argument('--lod', type=integer, default=0)
        sub.add_argument('--group', type=integer, default=0, help='group position within the LOD')
        sub.add_argument('--submesh', type=integer, default=0)
        sub.add_argument('--field', required=op != 'geometry',
                         help='position, normal, normal_w, tangent, tangent_w, uv0/1/2, color, skin, extra_skin, indices, material')
        sub.add_argument('--start', type=integer, default=0, help='first local element')
    add_batch(commands, prefix=('mesh',))


def geometry(args):
    from file_handlers.mesh.authoring import Geometry, CHANNELS
    if args.field and args.field not in CHANNELS:
        raise ValueError(f'Expected one of {", ".join(CHANNELS)}')
    version = resource_version_from_path(str(args.source), 'mesh')
    if version is None:
        raise ValueError('Expected .mesh.<version>')
    view = Geometry(args.source.read_bytes(), version, args.stream.read_bytes() if args.stream else None)
    selection = args.lod, args.group, args.submesh
    item = view.select(*selection)
    report = dict(lod=args.lod, group=args.group, submesh=args.submesh, **view.describe(item))
    if args.command == 'geometry':
        if args.limit < 1 or args.start < 0:
            raise ValueError('Expected a nonnegative start and positive limit')
        if args.field:
            total = view.count(item, args.field)
            end = min(args.start + args.limit, total)
            values = view.read(item, args.field, args.start, end - args.start)
            report.update(field=args.field, total=total, start=args.start, next_start=end if end < total else None,
                          values=values)
        return report
    if args.command == 'edit' and item.buffer_index and args.field != 'material':
        raise ValueError('Use mesh edit-pair for a streamed submesh')
    values = json_value(args.data.read_text(encoding='utf-8-sig')) if args.data else args.value
    raw, stream = view.write(selection, args.field, args.start, values)
    report.update(field=args.field, start=args.start, count=len(values))
    if args.command == 'edit':
        return EditResult(raw, report)
    inputs = [args.source, args.stream, args.data]
    check_output(args.output, [*inputs, args.output_stream])
    check_output(args.output_stream, inputs)
    if not args.dry_run:
        publish_files({args.output: raw, args.output_stream: stream}, inputs=inputs)
    return dict(report, dry_run=args.dry_run, resident_changed=raw != view.raw, stream_changed=stream != view.stream)
