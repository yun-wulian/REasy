"""Verified native animation key edits for Rise motion payloads and CLIP 43."""
from dataclasses import asdict
import math
import struct

from services.resource_edits import index, typed_value
from ..mot_clip.model import ClipInterpolation
from ..sequence.model import SequenceCategory
from .batch import detach_sequence, slot_index
from .codec import MHR_MOTION_FORMAT_CODEC as codec
from .structure import Owner, private_motion, snapshot, verify
from .validation import assert_other_slots, slot_value

CHANNELS = ('translation', 'rotation', 'scale')


def f32(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('Expected a finite float')
    return struct.unpack('<f', struct.pack('<f', value))[0]


def joints(document, motion_id, *, joint=None, node_index=None):
    payload = document.slots[slot_index(document, motion_id)].payload
    if payload is None or not hasattr(payload.value, 'animation_nodes'):
        raise ValueError('Select a motion with an embedded animation')
    motion = payload.value
    for i, node in enumerate(motion.animation_nodes):
        if node_index is not None and i != node_index:
            continue
        if joint is not None and node.joint.name.casefold() != joint.casefold():
            continue
        yield i, node


def track(document, motion_id, channel, **selector):
    matches = list(joints(document, motion_id, **selector))
    if len(matches) != 1:
        raise ValueError(f'Expected one animation node, found {len(matches)}')
    i, node = matches[0]
    selected = getattr(node, channel)
    if selected is None:
        raise ValueError(f'{node.joint.name} has no {channel} track')
    return i, node, selected


def _key(record, width):
    if not isinstance(record, dict) or set(record) != {'frame', 'value'}:
        raise ValueError('Expected a key with frame and value')
    frame = record['frame']
    if type(frame) is not int or not 0 <= frame <= 0xffffffff:
        raise ValueError('Expected an unsigned integer key frame')
    if not isinstance(record['value'], (list, tuple)) or len(record['value']) != width:
        raise ValueError(f'Expected {width} vector components')
    return frame, tuple(f32(v) for v in record['value'])


def edit_track(document, motion_id, channel, operation, value, key_index=None, **selector):
    private = private_motion(document, motion_id, 'motion')
    position, node, selected = track(private, motion_id, channel, **selector)
    rows = [dict(frame=f, value=v) for f, v in zip(selected.frames, selected.values)]
    if operation == 'replace':
        if key_index is not None or not isinstance(value, list) or not value:
            raise ValueError('A complete track requires a nonempty key array and no key index')
        rows = value
    elif operation == 'insert':
        rows.insert(index(key_index, len(rows), insert=True), value)
    elif operation == 'delete':
        if value is not None or len(rows) == 1:
            raise ValueError('Deleting a key requires another remaining key and no --value')
        del rows[index(key_index, len(rows))]
    elif operation == 'set':
        if not isinstance(value, dict) or not value or value.keys() - {'frame', 'value'}:
            raise ValueError('Supply frame, value or both')
        rows[index(key_index, len(rows))].update(value)
    else:
        raise ValueError('Unknown key edit')
    width = 4 if channel == 'rotation' else 3
    pairs = [_key(row, width) for row in rows]
    if any(a[0] > b[0] for a, b in zip(pairs, pairs[1:])):
        raise ValueError('Track keys must be in nondecreasing frame order')
    if any(all(x == 0 for x in vector) for _, vector in pairs) and width == 4:
        raise ValueError('A rotation quaternion cannot be zero')
    expected = [(frame, tuple(f32(v) for v in vector)) for frame, vector in zip(selected.frames, selected.values)]
    result = dict(motion=motion_id, node=position, joint=node.joint.name, channel=channel,
                  original_count=len(expected), key_count=len(pairs))
    if pairs == expected:
        return document.source, result
    selected.frames[:] = [frame for frame, _ in pairs]
    selected.values[:] = [vector for _, vector in pairs]
    raw = codec.write(private)
    saved = codec.parse(raw, label='edited track')
    if codec.write(saved) != raw:
        raise ValueError('MOTLIST track edit did not rebuild stably')
    ordered = slot_index(private, motion_id)
    if repr(slot_value(private, ordered)) != repr(slot_value(saved, ordered)):
        raise ValueError('MOTLIST key values or selected slot data changed on reopen')
    assert_other_slots(private, saved, {motion_id})
    return raw, result


def edit_sequence(document, motion_id, scope, sequence, category, value):
    if not isinstance(value, dict) or not value or value.keys() - {'category', 'total_frame', 'tracks'}:
        raise ValueError('Expected category, total_frame or tracks')
    current = detach_sequence(document, motion_id, sequence=sequence, category=category, scope=scope)
    owner = Owner(current, motion_id, scope)
    record = owner.one(sequence=sequence, category=category)
    pos = owner.records.index(record)
    expected = [snapshot(s) for s in owner.sequences]
    target = owner.sequences[pos]
    if 'total_frame' in value:
        target.clip.total_frame = f32(value['total_frame'])
    if 'category' in value:
        from .structure import category_id
        if type(value['category']) not in (int, str):
            raise ValueError('Expected sequence category name or number')
        target.category = SequenceCategory(category_id(value['category']))
    if 'tracks' in value:
        if not isinstance(value['tracks'], dict) or not value['tracks']:
            raise ValueError('Map track indices to metadata fields')
        for key, updates in value['tracks'].items():
            metadata = target.tracks[index(key, len(target.tracks))]
            if not isinstance(updates, dict) or not updates or updates.keys() - asdict(metadata).keys():
                raise ValueError('Expected authored_id or filter_page fields')
            for name, number in updates.items():
                if type(number) is not int or not 0 <= number <= 0xffffffff:
                    raise ValueError('Expected unsigned 32-bit metadata')
                setattr(metadata, name, number)
    expected[pos] = snapshot(target)
    return verify(current, codec.write(current), expected, motion_id=motion_id, scope=scope)


def _key_value(existing, value):
    if isinstance(existing, tuple):
        if not isinstance(value, list) or len(value) != len(existing):
            raise ValueError('Wrong key component count')
        return tuple(f32(x) for x in value)
    return typed_value(existing, value)


def edit_graph(graph, operation, values, *, node_index, property_index, key_index, terminal=False):
    if not isinstance(values, dict) or not values:
        raise ValueError('Supply a nonempty JSON object')
    if operation == 'node-edit':
        target = graph._select(graph.nodes, node_index, 'Node')
        allowed = {'name'}
    else:
        prop = graph._select(graph.properties, property_index, 'Property')
        if operation == 'property-edit':
            target = prop
            allowed = {'name', 'start_frame', 'end_frame', 'array_index', 'enum_closed', 'set_after_end_frame',
                       'restoration', 'set_delegate_enable', 'prev_diff_frame_set', 'next_diff_frame_set',
                       'prev_key_value_set'}
        elif operation == 'speed-edit':
            target = graph._select(prop.speed_points, key_index, 'Speed point')
            allowed = {'frame', 'rate', 'interpolation', 'curve'}
        else:
            target = prop.last_key if terminal else graph._select(prop.keys, key_index, 'Key')
            if target is None:
                raise ValueError('Property has no active last key')
            allowed = {'frame', 'rate', 'offset_frame', 'interpolation', 'value', 'curve'}
    if values.keys() - allowed:
        raise ValueError(f'Unknown fields for {operation}: {sorted(values.keys() - allowed)}')
    for name, value in values.items():
        previous = getattr(target, name)
        if name == 'curve':
            if previous is None:
                raise ValueError('This key has no curve')
            # Copy curve storage so edits do not affect other keys sharing this curve.
            target.curve = graph._clone(graph, previous)
            target.curve.values = _key_value(tuple(previous.values), value)
        elif name == 'interpolation':
            if type(value) not in (int, str):
                raise ValueError('Expected interpolation name or code')
            target.interpolation = ClipInterpolation[value.upper()] if isinstance(value, str) else ClipInterpolation(value)
        elif name in ('frame', 'rate', 'start_frame', 'end_frame'):
            setattr(target, name, f32(value))
        elif name == 'value':
            target.value = _key_value(previous, value)
        else:
            setattr(target, name, typed_value(previous, value))
    if operation == 'property-edit' and 0 <= target.end_frame < target.start_frame:
        raise ValueError('Property end precedes its start')
