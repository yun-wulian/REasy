"""Expose native selectors, value layouts and a bounded view of the selected keys."""
from dataclasses import asdict
from services.resource_edits import index
from file_handlers.motion.mhr import key_editing
from file_handlers.motion.mhr.structure import Owner
from file_handlers.motion.mot_clip.model import ClipInterpolation
from file_handlers.motion.sequence.model import SequenceCategory


def fields(path, args):
    name = path[-1]
    if name == 'track-edit':
        result = dict(channels=dict(translation='XYZ', rotation='XYZW', scale='XYZ'),
                      frame=dict(type='uint32', order='nondecreasing'), components='finite float32',
                      operations=['set', 'insert', 'delete', 'replace'], minimum_keys=1)
    elif name == 'sequence-edit':
        result = dict(category={v.name: v.value for v in SequenceCategory}, total_frame='float32',
                      tracks=['authored_id', *[f'filter_page{i}' for i in range(6)]])
    elif name == 'property-edit':
        result = dict(name='ASCII', start_frame='float32', end_frame='float32', array_index='int16',
                      flags=['enum_closed', 'set_after_end_frame', 'restoration', 'set_delegate_enable',
                             'prev_diff_frame_set', 'next_diff_frame_set', 'prev_key_value_set'])
    elif name == 'node-edit':
        result = dict(name='UTF-16LE')
    else:
        result = dict(frame='float32', rate='float32', interpolation={v.name: v.value for v in ClipInterpolation},
                      curve='existing Hermite or Bezier components')
        if name == 'key-edit':
            result.update(value='property type', offset_frame='bool')
    if not args.source:
        return result
    if args.motion is None or args.field_path:
        raise ValueError('Use --motion and native index selectors for this command')
    if name == 'track-edit':
        from .motion_keys import query
        if args.sequence is not None or args.scope or args.property_index is not None or args.terminal:
            raise ValueError('Sequence and property selectors require a clip command')
        if args.key_index is not None:
            if not args.channel or args.key_index < 0:
                raise ValueError('Use --channel and a nonnegative --key-index')
            from argparse import Namespace
            args = Namespace(**{**vars(args), 'offset': args.key_index, 'limit': 1})
        result['selected'] = query(args)
        if args.key_index is not None and not result['selected']['keys']:
            raise ValueError('Invalid track key index')
        return result
    if args.joint or args.channel is not None:
        raise ValueError('Joint tracks require motion track-edit')
    doc = key_editing.codec.parse(args.source.read_bytes(), label=str(args.source))
    owner = Owner(doc, args.motion, args.scope or 'motion')
    record = owner.one(sequence=args.sequence)
    parsed = record.parsed
    end = args.offset + args.limit
    if name == 'sequence-edit':
        seq = record.sequence
        result['selected'] = dict(category=seq.category.name, total_frame=seq.clip.total_frame,
                                  track_count=len(seq.tracks), tracks=[asdict(t) for t in seq.tracks[args.offset:end]])
    elif name == 'node-edit':
        row = parsed.nodes[index(args.node_index, len(parsed.nodes))]
        result['selected'] = dict(name=row.node.name)
    elif args.property_index is None:
        result['properties'] = [dict(index=r.index, name=r.prop.name, type=r.prop.property_type.name,
                                     keys=len(r.prop.keys), terminal=r.prop.last_key is not None,
                                     speed_points=len(r.prop.speed_points)) for r in parsed.properties[args.offset:end]]
        result['total'] = len(parsed.properties)
    else:
        prop = parsed.properties[index(args.property_index, len(parsed.properties))].prop
        result['property'] = dict(name=prop.name, type=prop.property_type.name, start_frame=prop.start_frame,
                                  end_frame=prop.end_frame, array_index=prop.array_index)
        if name == 'property-edit':
            result['property'].update({k: getattr(prop, k) for k in result['flags']})
        elif args.terminal:
            if name != 'key-edit' or prop.last_key is None:
                raise ValueError('Select a property with an active terminal key')
            result['selected'] = asdict(prop.last_key)
        else:
            keys = prop.speed_points if name == 'speed-edit' else prop.keys
            if args.key_index is None:
                result['total'] = len(keys)
                result['keys'] = [asdict(k) for k in keys[args.offset:end]]
            else:
                result['selected'] = asdict(keys[index(args.key_index, len(keys))])
    return result
