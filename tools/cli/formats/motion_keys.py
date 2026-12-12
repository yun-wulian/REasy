"""Command selectors for joint tracks, timing and per-sequence metadata."""
from services.resource_edits import json_value
from tools.cli.runtime import integer, mutation_parser, read_parser, EditResult
from file_handlers.motion.mhr import key_editing
from file_handlers.motion.mhr.codec import MHR_MOTION_FORMAT_CODEC as RISE


def register(commands, domain):
    if domain == 'clip':
        sub = mutation_parser(commands, 'sequence-edit', 'Edit category, duration or per-track filter pages')
        sub.add_argument('--motion', type=integer, required=True)
        sub.add_argument('--scope', default='motion', choices=('motion', 'override'))
        selector = sub.add_mutually_exclusive_group()
        selector.add_argument('--sequence', type=integer)
        selector.add_argument('--category')
        sub.add_argument('--value', type=json_value, required=True, help='JSON object with total_frame, category or tracks')
        sub.set_defaults(run=edit_sequence)
        return
    for name in ('tracks', 'track-edit'):
        if name == 'tracks':
            sub = read_parser(commands, name, 'List animation joints and inspect translation, rotation or scale keys')
            sub.add_argument('--limit', type=integer, default=20)
            sub.add_argument('--offset', type=integer, default=0)
            sub.set_defaults(inspect=query)
        else:
            sub = mutation_parser(commands, name, 'Edit existing MOT 495 joint animation tracks')
            sub.add_argument('--operation', choices=('set', 'insert', 'delete', 'replace'), default='set')
            sub.add_argument('--key-index', type=integer)
            sub.add_argument('--value', type=json_value, help='key with frame and/or value, or an array for replace')
            sub.set_defaults(run=edit)
        sub.add_argument('--motion', type=integer, required=True)
        sub.add_argument('--channel', choices=key_editing.CHANNELS, required=name == 'track-edit')
        selector = sub.add_mutually_exclusive_group(required=name == 'track-edit')
        selector.add_argument('--joint', help='exact case-insensitive joint name')
        selector.add_argument('--node-index', type=integer, help='animation node index within the motion')


def query(args):
    from file_handlers.motion.motlist_file import MotListFile
    if args.limit <= 0 or args.offset < 0:
        raise ValueError('Expected a positive limit and nonnegative offset')
    doc = MotListFile()
    doc.read(args.source.read_bytes(), label=str(args.source))
    selector = dict(joint=args.joint, node_index=args.node_index)
    end = args.offset + args.limit
    result = dict(motion=args.motion, offset=args.offset)
    if args.channel:
        i, node, track = key_editing.track(doc.model, args.motion, args.channel, **selector)
        total = len(track.frames)
        result.update(node_index=i, joint=node.joint.name, channel=args.channel, keys=[
            dict(index=k, frame=track.frames[k], value=track.values[k]) for k in range(args.offset, min(end, total))])
    else:
        rows = list(key_editing.joints(doc.model, args.motion, **selector))
        total = len(rows)
        result.update(nodes=[dict(node_index=i, joint=node.joint.name, weight=node.weight,
                                  channels={name: len(track.frames) for name in key_editing.CHANNELS
                                            if (track := getattr(node, name)) is not None})
                             for i, node in rows[args.offset:end]])
    return dict(result, total=total, next_offset=end if end < total else None)


def edit(args):
    doc = RISE.parse(args.source.read_bytes(), label=str(args.source))
    data, details = key_editing.edit_track(doc, args.motion, args.channel, args.operation, args.value,
                                           args.key_index, node_index=args.node_index, joint=args.joint)
    return EditResult(data, details)


def edit_sequence(args):
    doc = RISE.parse(args.source.read_bytes(), label=str(args.source))
    saved = key_editing.edit_sequence(doc, args.motion, args.scope, args.sequence, args.category, args.value)
    return EditResult(RISE.write(saved), dict(motion=args.motion, scope=args.scope, fields=list(args.value)))
