"""Add point events to native Rise CLIP 43 tracks without replacing existing hits."""

from collections import Counter
from copy import deepcopy
from dataclasses import replace
from math import isfinite
from struct import pack, unpack

from file_handlers.motion.decode import read_motlist
from file_handlers.motion.encode import write_motlist

SOUND, VFX = 1, 2
_FIELDS = {
    SOUND: ('SoundTriggerTracks', '_TriggerId', 'trigger'),
    VFX: ('VFXRangeTrack', 'EffectId', 'effect'),
}


def _nodes(seq):
    if seq.clip.version != 43 or len(seq.clip.root_order or ()) != 1:
        raise ValueError('Expected a single-root Rise CLIP 43 sequence')
    nodes = seq.clip.root_order[0].children
    if len(nodes) != len(seq.tracks):
        raise ValueError('CLIP nodes and sequence tracks do not correspond')
    return nodes


def _field(node, name):
    fields = [p for p in node.properties if p.name == name]
    if len(fields) != 1:
        raise ValueError(f'{node.name} needs one {name} field')
    return fields[0]


def _axes(node, name):
    vec = _field(node, name)
    if [p.name.lower() for p in vec.children] != ['x', 'y', 'z']:
        raise ValueError(f'Expected three named axes for {name}')
    return vec.children


def _offset(node, frame):
    # Copy the authored value at the opening key, never approximate an
    # interpolated channel by borrowing the preceding impact's position.
    if not any(p.name == 'Offset' for p in node.properties):
        return None
    result = []
    for prop in _axes(node, 'Offset'):
        keys = [k for k in prop.keys if k.frame <= frame]
        if not keys or (keys[-1].frame != frame and len(keys) != len(prop.keys)):
            return None
        result.append(keys[-1].value)
    return result


def _events(motion):
    for seq in motion.sequences:
        if seq.category not in _FIELDS:
            continue
        suffix, field, label = _FIELDS[seq.category]
        for index, node in enumerate(_nodes(seq)):
            if not node.name.endswith(suffix):
                continue
            keys = _field(node, field).keys
            for i, key in enumerate(keys):
                if (
                    seq.category == VFX
                    and i
                    and keys[i - 1].value == key.value
                    and (keys[i - 1].interpolation, key.interpolation) == (1, 3)
                ):
                    continue
                row = {'track': index, 'frame': key.frame, label: key.value}
                if seq.category == VFX:
                    row['offset'] = _offset(node, key.frame)
                yield row


def _read(raw):
    doc = read_motlist(raw)
    if doc.version != 528:
        raise ValueError('Expected a Rise MOTLIST 528')
    return doc


def list_cues(raw, *, motion_ids=None, effect=None):
    rows = []
    requested = set(motion_ids or ())
    doc = _read(raw)
    missing = requested - {e.motion_id for e in doc.entries}
    if missing:
        raise ValueError(f'Missing motion IDs: {sorted(missing)}')
    for e in doc.entries:
        if (requested and e.motion_id not in requested) or not getattr(e.item, 'sequences', None):
            continue
        rows.extend(
            {'motion': e.motion_id, **row}
            for row in _events(e.item)
            if effect is None or row.get('effect') == effect
        )
    return rows


def _motion(doc, mid):
    matches = [e for e in doc.entries if e.motion_id == mid]
    if type(mid) is not int or len(matches) != 1 or not getattr(matches[0].item, 'sequences', None):
        raise ValueError(f'Motion {mid} must identify one slot with native sequences')
    return matches[0]


def _sequence(entry, category):
    seqs = [s for s in entry.item.sequences if s.category == category]
    if len(seqs) != 1:
        raise ValueError(f'Motion {entry.motion_id} needs one category {category} sequence')
    return seqs[0]


def _template(entry, category, index):
    seq = _sequence(entry, category)
    nodes = _nodes(seq)
    suffix, field, _ = _FIELDS[category]
    if type(index) is not int or not 0 <= index < len(nodes) or not nodes[index].name.endswith(suffix):
        raise ValueError(f'Select a {suffix} template by its zero-based sequence track index')
    node = nodes[index]
    keys = _field(node, field).keys
    if node.children or len(keys) != 1 or keys[0].interpolation != 3:
        raise ValueError(f'The {suffix} template must be a single point event')
    return deepcopy((node, seq.tracks[index]))


def _number(value):
    if type(value) not in (float, int) or not isfinite(value) or abs(value) > 3.4028234663852886e38:
        raise ValueError(f'Expected a finite float32, got {value!r}')
    return float(value)


def _resolve(entry, row):
    if ('anchor' in row) == ('frame' in row):
        raise ValueError('Specify either frame or anchor')
    event = {'motion': entry.motion_id}
    if 'anchor' in row:
        hits = [k for k in _events(entry.item) if k.get('effect') == row['anchor'] and 'effect' in k]
        hits.sort(key=lambda k: (k['frame'], k['track']))
        pos = row.get('occurrence', 0)
        if ('occurrence' not in row and len(hits) != 1) or type(pos) is not int or not 0 <= pos < len(hits):
            raise ValueError(
                f'Anchor {row["anchor"]} has {len(hits)} openings, select a valid zero-based occurrence'
            )
        frame = hits[pos]['frame'] + _number(row.get('shift', 0))
        if 'effect' in row and 'offset' not in row:
            if hits[pos]['offset'] is None:
                raise ValueError('Anchor has no exact Offset at this frame. Specify offset explicitly')
            row = dict(row, offset=hits[pos]['offset'])
        frame = max(0.0, frame)
    else:
        if 'occurrence' in row or 'shift' in row:
            raise ValueError('occurrence and shift require an anchor')
        frame = _number(row['frame'])
    if not 0 <= frame <= entry.item.end_frame:
        raise ValueError(f'Motion {entry.motion_id}: frame {frame} is outside the animation')
    event['frame'] = unpack('<f', pack('<f', frame))[0]
    if 'trigger' in row:
        if type(row['trigger']) is not int or not 0 <= row['trigger'] <= 0xFFFFFFFF:
            raise ValueError('Expected an unsigned 32-bit trigger')
        event['trigger'] = row['trigger']
    if 'effect' in row:
        if not isinstance(row['effect'], str) or not row['effect'].strip() or '\0' in row['effect']:
            raise ValueError('Expected a nonempty EffectId string')
        event['effect'] = row['effect']
    for key in ('offset', 'scale'):
        if key in row:
            if 'effect' not in row or not isinstance(row[key], (list, tuple)) or len(row[key]) != 3:
                raise ValueError(f'{key} requires an effect and three values')
            event[key] = [_number(v) for v in row[key]]
    return event


def _insert(seq, template, event):
    node, track = deepcopy(template)
    _, field, label = _FIELDS[seq.category]
    frame = event['frame']
    prop = _field(node, field)
    prop.keys[0] = replace(prop.keys[0], value=event[label])
    for name in ('Offset', 'Scale'):
        if seq.category == VFX and name.lower() in event:
            for axis, value in zip(_axes(node, name), event[name.lower()], strict=True):
                if len(axis.keys) != 1:
                    raise ValueError(f'Template needs one key for {name}.{axis.name}')
                axis.keys[0] = replace(axis.keys[0], value=value)

    def retime(prop):
        if len(prop.keys) > 1 or prop.speed_points or prop.extra_keys:
            raise ValueError(f'Template contains a curve on {prop.name}, choose a point event')
        if prop.keys:
            prop.keys[0] = replace(prop.keys[0], frame=frame)
        for child in prop.children:
            retime(child)
        if prop.keys or any(c.keys for c in prop.children):
            prop.begin_frame = prop.end_frame = frame

    for prop in node.properties:
        retime(prop)
    nodes = _nodes(seq)
    index = len(nodes)
    if seq.category == SOUND:
        index = next((i for i, n in enumerate(nodes) if n.name.endswith('SoundCullingTriggerTracks')), index)
    nodes.insert(index, node)
    seq.tracks.insert(index, track)
    seq.clip.total_frame = max(seq.clip.total_frame, frame)
    return index


def add_cues(raw, cues, *, template_motion, vfx_track=None, sound_track=None):
    """Resolve all anchors on the original timeline. Verify edits and prove exact removal by index."""
    if not isinstance(cues, list) or not cues:
        raise ValueError('Expected a nonempty list of cues')
    doc = _read(raw)
    template = _motion(doc, template_motion)
    donors = {
        cat: _template(template, cat, ix)
        for cat, ix in ((VFX, vfx_track), (SOUND, sound_track))
        if ix is not None
    }
    uses = Counter(id(e.item) for e in doc.entries)
    plan = []
    for row in cues:
        if (
            not isinstance(row, dict)
            or not row.keys() & {'effect', 'trigger'}
            or row.keys()
            - {'motion', 'frame', 'anchor', 'occurrence', 'shift', 'effect', 'trigger', 'offset', 'scale'}
        ):
            raise ValueError('Each cue needs an effect or trigger and only supported fields')
        e = _motion(doc, row.get('motion'))
        if uses[id(e.item)] > 1 or e.overrides or e.additional_sequences:
            raise ValueError(f'Motion {e.motion_id} has shared or overridden sequences')
        plan.append(_resolve(e, row))
    edits = []
    for event in plan:
        e = _motion(doc, event['motion'])
        for category, (_, _, label) in _FIELDS.items():
            if label not in event:
                continue
            if category not in donors:
                raise ValueError(f'Missing {label} track template')
            seq = _sequence(e, category)
            duration = seq.clip.total_frame
            index = _insert(seq, donors[category], event)
            edits.append((event, category, index, duration))
    output = write_motlist(doc)
    check = _read(output)
    if write_motlist(check) != output:
        raise ValueError('Added CLIP tracks do not serialize stably')
    for event, category, index, duration in reversed(edits):
        seq = _sequence(_motion(check, event['motion']), category)
        node = _nodes(seq).pop(index)
        seq.tracks.pop(index)
        seq.clip.total_frame = duration
        _, field, label = _FIELDS[category]
        (key,) = _field(node, field).keys
        if (key.frame, key.value) != (event['frame'], event[label]):
            raise ValueError(f'Invalid {label} after CLIP round trip')
        if category == VFX:
            for key in ('offset', 'scale'):
                if key in event and [p.keys[0].value for p in _axes(node, key.title())] != event[key]:
                    raise ValueError(f'Invalid {key} after CLIP round trip')
    if write_motlist(check) != raw:
        raise ValueError('Adding cues would change unrelated motion data')
    return output, plan
