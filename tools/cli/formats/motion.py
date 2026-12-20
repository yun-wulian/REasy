"""Motion catalog/CLIP inspection and native slot duplication."""
from pathlib import Path
from file_handlers.motion.inspection import describe_motion_list
from file_handlers.motion.mhr.codec import MHR_MOTION_FORMAT_CODEC as RISE
from file_handlers.motion.mhr.editing import duplicate_slot, next_motion_id
from tools.cli.runtime import integer
from tools.cli.runtime import EditResult


def configure_joint_graph(parser):
    from tools.cli.runtime import MHR_REGISTRY
    parser.add_argument('--registry', type=Path, default=MHR_REGISTRY.with_name('rszmhwilds.json'))
    parser.add_argument('--mesh', type=Path, help='Wilds or converted Rise MESH for joint name resolution')
    parser.add_argument('--mesh-stream', type=Path, help='streaming buffer for a split Wilds mesh')
    parser.set_defaults(inspect=joint_graph)


def joint_graph(args):
    from file_handlers.mesh.mesh_file import MeshFile
    from file_handlers.motion.wilds.joint_graph import position_drivers, read_joint_graph
    from utils.type_registry import TypeRegistry
    if args.mesh_stream and not args.mesh:
        raise ValueError('--mesh-stream requires --mesh')
    graph = read_joint_graph(args.source.read_bytes(), TypeRegistry(str(args.registry)))
    names = []
    if args.mesh:
        version = integer(args.mesh.suffix[1:])
        game = {241111606: 'MHWilds', 2109148288: 'MHRise'}.get(version)
        if not game:
            raise ValueError('Expected a Wilds .mesh.241111606 or Rise .mesh.2109148288')
        mesh = MeshFile()
        mesh.read(args.mesh.read_bytes(), file_version=version, game=game,
                  streaming_data=args.mesh_stream.read_bytes() if args.mesh_stream else None)
        names = [mesh.names[i] for i in mesh.bone_indices]
    return {**graph, 'positions': position_drivers(graph, names)}


def configure_query(parser):
    parser.add_argument('--motion', type=integer, action='append', help='MotionID, repeatable')
    parser.add_argument('--name', help='motion name substring')
    parser.add_argument('--limit', type=integer, default=40)


def query(args):
    if args.limit < 0:
        raise ValueError('--limit must be nonnegative')
    result = describe_motion_list(args.source.read_bytes(), str(args.source), motion_ids=args.motion,
                                  name_contains=args.name, detail=args.command)
    return {'source': str(args.source.resolve()), **result, 'motions': result['motions'][:args.limit]}


def configure_duplicate(parser):
    parser.add_argument('--motion', required=True, type=integer, help='source MotionID')
    parser.add_argument('--new-id', type=integer, help='defaults to the native next free MotionID')
    parser.add_argument('--name', help='optional name for the copied animation')


def inspect(args):
    from services.resource_edits import differences

    def read(path):
        view = describe_motion_list(path.read_bytes(), str(path), motion_ids=args.motion,
                                    detail='dump' if args.domain == 'clip' else 'query')
        rows = view['motions']
        missing = set(args.motion or ()) - {r['motion_id'] for r in rows}
        if missing:
            raise ValueError(f'Missing MotionIDs: {sorted(missing)}')
        for row in rows:
            if row.get('supported') is False:
                raise ValueError(f'Motion {row["motion_id"]}: {row["error"]}')
        return {str(r['index']): r for r in rows}

    slots = read(args.source)
    if args.command == 'diff':
        return dict(changes=list(differences(slots, read(args.other))))
    return dict(valid=True, slots=len(slots), scope='clip trees' if args.domain == 'clip' else 'motion metadata')


def duplicate(args):
    document = RISE.parse(args.source.read_bytes(), label=str(args.source))
    matches = [i for i, slot in enumerate(document.slots) if slot.motion_id == args.motion]
    if len(matches) != 1:
        raise ValueError(f'MotionID {args.motion} resolved to {len(matches)} slots')
    motion_id = args.new_id if args.new_id is not None else next_motion_id(document)
    cloned = duplicate_slot(document, matches[0], motion_id, name=args.name)
    output = RISE.write(cloned)
    verified = RISE.parse(output, label='verified duplicate')
    if [slot.motion_id for slot in verified.slots] != sorted([slot.motion_id for slot in document.slots] + [motion_id]):
        raise ValueError('Unexpected slot changes after duplication')
    if RISE.write(verified) != output:
        raise ValueError('Duplicated motion does not roundtrip stably')
    return EditResult(output, {'source_motion': args.motion, 'new_motion': motion_id,
                               'name': next(slot.payload.value.name for slot in verified.slots if slot.motion_id == motion_id)})
