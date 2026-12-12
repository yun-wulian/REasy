"""Bake the preview retarget into independent native MOT 495 payloads."""
from __future__ import annotations

import math
import struct
from bisect import bisect_right

import numpy as np

from utils.hash_util import murmur3_hash_utf16le
from ..binary import pad_to_alignment
from ..errors import MotionWriteError
from ..evaluation.mhr import MHR_EVALUATION_PROFILE as PROFILE
from ..evaluation.wilds_retarget import wilds_to_rise
from ..evaluation.binding import bind_motion
from ..evaluation.sampling import MotionEvaluator
from ..evaluation.math3d import decompose_row_srt
from .codec import MHR_MOTION_FORMAT_CODEC as CODEC
from .editing import _copy_skeleton
from .tracks import encode_track
from ..mot.model import KeyTrack, TrackFamily

# Native Rise motions drive inverse kinematics through these control joints, and
# the runtime solves each limb toward the world transform stored in them.  The
# convention (measured on native motions: position error <= 0.0035, rotation
# error <= 0.56 degrees) is that a goal's world transform equals the world
# transform of the bone it drives, expressed in the goal's own parent space.
# LookAt is a pure position target: native motions keep its rotation at a single
# identity key.  A retargeted source has no such rig, so an import must bake the
# goals from the motion's own forward kinematics or the runtime drags the limbs
# toward the origin.
IK_GOAL_SOURCES = {'L_Hand_IK': 'L_Arm_03', 'R_Hand_IK': 'R_Arm_03',
                   'L_Foot_IK': 'L_Leg_02', 'R_Foot_IK': 'R_Leg_02', 'LookAt': 'Head_00'}
IK_ROTATION_GOALS = frozenset(IK_GOAL_SOURCES) - {'LookAt'}
IDENTITY_ROTATION = (0.0, 0.0, 0.0, 1.0)


def default_motion_name(document, motion_id):
    """Return ``<motlist>_<motion id>``, the naming native payloads use."""
    for slot in document.slots:
        if slot.payload is None:
            continue
        head, _, tail = slot.payload.value.name.rpartition('_')
        if head and tail.isdigit():
            return f'{head}_{motion_id}'
    if getattr(document, 'name', ''):
        return f'{document.name}_{motion_id}'
    return None


def bake_ik_goal_tracks(poses, rig, *, goal_sources=IK_GOAL_SOURCES):
    """Return ``{rig joint index: (translations, rotations)}`` for every IK goal.

    The rig uses the engine's row-vector matrices, so the goal's local transform
    is ``target_world @ inverse(parent_world)``.
    """
    by_name = {joint.name: index for index, joint in enumerate(rig.joints)}
    worlds = [np.asarray(pose.world_matrices, dtype=np.float64).reshape(-1, 4, 4) for pose in poses]
    baked = {}
    for goal, driver in goal_sources.items():
        index, driver_index = by_name.get(goal), by_name.get(driver)
        if index is None or driver_index is None:
            continue
        parent_index = rig.joints[index].parent_index
        if parent_index is None:
            continue
        translations, rotations = [], []
        for world in worlds:
            transform = decompose_row_srt(
                (world[driver_index] @ np.linalg.inv(world[parent_index])).reshape(16))
            translations.append(tuple(float(value) for value in transform.translation))
            rotation = tuple(float(value) for value in transform.rotation)
            if rotation[3] < 0.0:
                rotation = tuple(-value for value in rotation)
            rotations.append(rotation)
        baked[index] = (translations, rotations)
    return baked


def idle_template(document):
    candidates = {}
    for index, slot in enumerate(document.slots):
        if slot.payload and slot.payload.value.name.lower().endswith('_001_loop'):
            candidates.setdefault(id(slot.payload), index)
    if len(candidates) != 1:
        raise MotionWriteError('The hold template must contain one native 001_Loop motion')
    return next(iter(candidates.values()))


def _template_offsets(document, index):
    pointers, rows = struct.unpack_from('<QQ', document.source, 16)
    return struct.unpack_from('<Q', document.source, pointers+index*8)[0], rows+index*72


def _hold_sequence(document, index, origin, end_frame, *, hold_keys=None):
    """Copy only the native WeaponHold node, preserving its wire metadata.

    The supported template is the flat, constant hold track from 001_Loop.
    Other idle events, IK controls and slot overrides are not import content.
    """
    raw = document.source
    base, _ = _template_offsets(document, index)
    motion = document.slots[index].payload.value
    table = base+struct.unpack_from('<Q', raw, base+48)[0]
    matches = [(i, seq, node) for i, seq in enumerate(motion.sequences)
               for node in seq.clip.root.children if node.name.rsplit('.', 1)[-1] == 'WeaponHold']
    if len(matches) != 1:
        raise MotionWriteError('001_Loop must contain one native WeaponHold node')
    sequence_index, sequence, node = matches[0]
    wrapper = base+struct.unpack_from('<Q', raw, table+sequence_index*8)[0]
    name, clip, tracks = struct.unpack_from('<3Q', raw, wrapper)
    if name or node.children or any(p.children or p.last_key or p.speed_points for p in node.properties):
        raise MotionWriteError('Unsupported structure in the native idle WeaponHold template')
    if motion.end_frame <= 0:
        raise MotionWriteError('WeaponHold template has no positive duration')
    if not {'_leftWp', '_rightWp'}.issubset(p.name for p in node.properties):
        raise MotionWriteError('WeaponHold template is missing a hand state')
    for prop in node.properties:
        if not prop.keys or any(k.curve or k.value != prop.keys[0].value for k in prop.keys):
            raise MotionWriteError('001_Loop WeaponHold must describe a constant hold state')
    from dataclasses import replace
    from file_handlers.clip.decode import read_motclip
    from file_handlers.clip.encode import write_motclip
    timeline, end = read_motclip(raw, base + clip, base)
    root = timeline.roots[0]
    if end != base + tracks or len(sequence.tracks) != len(root.children):
        raise MotionWriteError('Unsupported WeaponHold track metadata')
    track_index = next(i for i, track in enumerate(root.children) if track.name == node.name)
    hold = root.children[track_index]
    if any(row.track is hold for table in timeline.intervals or () for row in table):
        raise MotionWriteError('Unsupported WeaponHold track ranges')
    root.children = [hold]
    timeline.total_frame = float(end_frame)
    timeline.intervals = [[]]
    ratio = end_frame / motion.end_frame
    for prop in hold.properties:
        prop.begin_frame *= ratio
        prop.end_frame *= ratio
        values = hold_keys.get(prop.name) if hold_keys is not None else None
        if values is None:
            for key in prop.keys:
                key.frame *= ratio
        else:
            prop.keys = [replace(prop.keys[0], frame=float(frame), value=value, rate=0., interpolation=1)
                         for frame, value in values]
    out = bytearray(raw[wrapper:wrapper + 64])
    out.extend(write_motclip(timeline, origin + len(out)))
    struct.pack_into('<3Q', out, 0, 0, origin + 64, origin + len(out))
    struct.pack_into('<I', out, 28, 1)
    metadata = base + tracks + track_index * 28
    out.extend(raw[metadata:metadata + 28])
    pad_to_alignment(out, 16)
    return out


def _bake_frames(source_motion, rig):
    end = source_motion.end_frame
    if not math.isfinite(end) or end < 0 or math.ceil(end) > 0xFFFFFFFF:
        raise MotionWriteError('Source duration is outside the native key-frame range')
    if not 0 < source_motion.frames_per_second <= 0xFFFFFFFF:
        raise MotionWriteError('Source frame rate must be a positive native integer')
    if not 0 < len(rig.joints) <= 0xFFFF:
        raise MotionWriteError('Target rig exceeds the MOT 495 joint limit')
    return list(range(math.ceil(end)+1))


def bake_motion(source_motion, rig, hold_document, *, name=None, family=None, sequence_source=None,
                hold_keys=None, events='weapon-hold'):
    frames = _bake_frames(source_motion, rig)
    retarget = source_retarget(source_motion, hold_document, family)
    binding = retarget.bind(source_motion, rig)
    evaluator = retarget.evaluator(binding, PROFILE.sampling_policy, PROFILE.pose_composition_policy, PROFILE.joint_binding)
    poses = [evaluator.sample_frame(frame, wrap_looping=False) for frame in frames]
    return bake_evaluated_motion(source_motion, poses, rig, hold_document, name=name, sequence_source=sequence_source,
                                 hold_keys=hold_keys, events=events)


def source_retarget(motion, hold_document, family=None):
    from ..lmt.codec import LmtMotion
    if isinstance(motion, LmtMotion):
        from ..evaluation.lmt_retarget import LmtToRise
        if hold_document is None:
            raise MotionWriteError('XX retargeting requires a native 001_Loop hold template')
        return LmtToRise(hold_document.slots[idle_template(hold_document)].payload.value)
    return wilds_to_rise(family)


def bake_evaluated_motion(source_motion, poses, rig, hold_document, *, name=None, sequence_source=None,
                          hold_keys=None, events='weapon-hold'):
    """Return one MOT 495 payload that follows the native v528 layout.

    Native payloads keep the animation block at ``+0x80``, the sequences after
    it, the name last, and ``pointers[0] >= size`` so a payload shares the file's
    rig instead of embedding a copy: files embed no skeleton at all, their single
    anchor being the 001_Loop template payload (``size == 0``).  Everything is
    position independent because the internal pointers are payload relative.
    """
    if source_motion.looping and source_motion.loop_start_frame:
        raise MotionWriteError('Rise MOT 495 cannot preserve an LMT loop starting after frame zero; trim the intro before baking')
    end = source_motion.end_frame
    frames = _bake_frames(source_motion, rig)
    if len(poses) != len(frames):
        raise MotionWriteError('Evaluated poses must cover every output frame')
    count = len(rig.joints)
    template_index = idle_template(hold_document)
    template_base, _ = _template_offsets(hold_document, template_index)
    if hold_keys is None:
        hold_keys = source_hold_keys(source_motion, hold_document, events=events)
    goals = bake_ik_goal_tracks(poses, rig)
    name = source_motion.name if name is None else name
    if not name or '\0' in name:
        raise MotionWriteError('Motion name must be nonempty and contain no NUL')
    out = bytearray(hold_document.source[template_base:template_base+128])
    struct.pack_into('<10Q', out, 16, *([0]*10))
    node_table = len(out)
    channels = [3 if index in goals else 7 for index in range(count)]
    out.extend(bytes(count*12))
    out.extend(bytes(sum(value.bit_count() for value in channels) * 20))
    record_offset = node_table + count*12
    for index, joint in enumerate(rig.joints):
        struct.pack_into('<HHII', out, node_table+index*12, index, (0xFF << 8) | channels[index],
                         murmur3_hash_utf16le(joint.name), record_offset)
        for channel, (attribute, track_family) in enumerate((('translation', TrackFamily.VECTOR3),
                ('rotation', TrackFamily.QUATERNION), ('scale', TrackFamily.VECTOR3))):
            if not channels[index] & (1 << channel):
                continue
            if index in goals:
                translations, rotations = goals[index]
                values = (translations if channel == 0
                          else rotations if joint.name in IK_ROTATION_GOALS
                          else [IDENTITY_ROTATION]*len(frames))
            else:
                values = [getattr(pose.local_transforms[index], attribute) for pose in poses]
            array = np.asarray(values, dtype=np.float32)
            constant = np.all(array == array[0])
            track = KeyTrack(track_family, [0] if constant else frames,
                             [tuple(value) for value in (array[:1] if constant else array)])
            flags, frame_data, value_data = encode_track(track)
            pad_to_alignment(out, 4)
            frame_offset = len(out)
            out.extend(frame_data)
            pad_to_alignment(out, 4)
            value_offset = len(out)
            out.extend(value_data)
            struct.pack_into('<5I', out, record_offset, flags, len(track.frames), frame_offset, value_offset, 0)
            record_offset += 20
        pad_to_alignment(out, 16)
    sequence_table = len(out)
    records = []
    if sequence_source is not None:
        from .structure import Owner, _clone
        donor, donor_id = sequence_source
        records = Owner(donor, donor_id, 'motion').records
    from ..lmt.holds import is_weapon_hold
    has_hold = any(is_weapon_hold(node.node) for record in records for node in record.parsed.nodes)
    sequence_count = len(records) + int(not has_hold)
    if sequence_count > 255:
        raise MotionWriteError('Imported sequence count exceeds the native byte limit')
    out.extend(bytes(sequence_count*8))
    pad_to_alignment(out, 16)
    for index, record in enumerate(records):
        struct.pack_into('<Q', out, sequence_table+index*8, len(out))
        out.extend(_clone(donor, record, len(out), 0))
    if not has_hold:
        struct.pack_into('<Q', out, sequence_table+len(records)*8, len(out))
        out.extend(_hold_sequence(hold_document, template_index, len(out), end, hold_keys=hold_keys))
    name_offset = len(out)
    out.extend(name.encode('utf-16le')+b'\0\0')
    pad_to_alignment(out, 16)
    size = len(out)
    struct.pack_into('<I', out, 12, size)
    for field, value in ((16, size), (24, node_table), (48, sequence_table), (88, name_offset)):
        struct.pack_into('<Q', out, field, value)
    struct.pack_into('<4fHHBB', out, 96, end, 0.0 if source_motion.looping else -1.0,
                     source_motion.raw_start_frame, source_motion.raw_end_frame, count, count, sequence_count, 0)
    struct.pack_into('<I', out, 120, source_motion.frames_per_second)
    # Use the same channel packing and CLIP pools as subsequent visual edits.
    from ..decode import read_mot
    from ..encode import write_mot
    return write_mot(read_mot(bytes(out), standalone=False), embedded=True)


def import_motion(document, source_motion, rig, hold_document, motion_id, *, replace_existing=False,
                  name=None, family=None, source_overrides=(), events='weapon-hold'):
    validate_import_target(document, motion_id, replace_existing=replace_existing)
    hold_keys = source_hold_keys(source_motion, hold_document, overrides=source_overrides, events=events)
    preserve_clips = replace_existing and hold_keys is not None
    if preserve_clips:
        from ..lmt.holds import rewrite_hold_clips
        document = rewrite_hold_clips(document, motion_id, hold_keys, source_motion.end_frame)
    payload = bake_motion(source_motion, rig, hold_document, family=family,
                          name=default_motion_name(document, motion_id) if name is None else name,
                          sequence_source=(document, motion_id) if preserve_clips else None,
                          hold_keys=hold_keys, events=events)
    return install_motion(document, payload, hold_document, motion_id, replace_existing=replace_existing,
                          preserve_overrides=preserve_clips)


def source_hold_keys(motion, hold_document, *, overrides=(), events='weapon-hold'):
    if events not in ('weapon-hold', 'none'):
        raise MotionWriteError(f'Unknown event transfer mode: {events}')
    if events == 'none':
        return None
    from ..lmt.codec import LmtMotion
    from .storage import MhrMotion
    from ..wilds.events import weapon_hold_keys as wilds_hold_keys, _tracks
    if not isinstance(motion, LmtMotion) and not (
            isinstance(motion, MhrMotion) and (_tracks(motion.sequences) or _tracks(overrides))):
        return None
    if hold_document is None:
        raise MotionWriteError('WeaponHold conversion requires a native 001_Loop hold template')
    from .attachments import weapon_hold_properties
    hold = hold_document.slots[idle_template(hold_document)].payload.value
    if isinstance(motion, LmtMotion):
        from ..lmt.events import weapon_hold_keys
        return weapon_hold_keys(motion, weapon_hold_properties(hold))
    return wilds_hold_keys(motion, weapon_hold_properties(hold), overrides=overrides)


def lmt_hold_keys(motion, hold_document):
    from ..lmt.codec import LmtMotion
    return source_hold_keys(motion, hold_document) if isinstance(motion, LmtMotion) else None


def validate_import_target(document, motion_id, *, replace_existing=False):
    if isinstance(motion_id, bool) or not isinstance(motion_id, int) or not 0 <= motion_id <= 0xFFFF:
        raise MotionWriteError('Target MotionID must be an unsigned 16-bit integer')
    matches = [i for i, slot in enumerate(document.slots) if slot.motion_id == motion_id]
    if len(matches) > 1:
        raise MotionWriteError(f'Target MotionID {motion_id} is ambiguous')
    if bool(matches) != replace_existing:
        raise MotionWriteError(f'Target MotionID {motion_id} '+('already exists; request replacement explicitly' if matches else 'does not exist for replacement'))
    return matches


def install_motion(document, payload, hold_document, motion_id, *, replace_existing=False, preserve_overrides=False):
    """Append or replace one slot, detaching aliases and preserving other slots.

    Run :func:`verify_native_contract` on the result before shipping a file: the
    engine-side rules it checks (slot +0x0C, native layout, IK goal convention)
    are invisible to the preview model.
    """
    model = CODEC.parse(CODEC.write(document), label='before motion import')
    matches = validate_import_target(model, motion_id, replace_existing=replace_existing)
    raw = model.source
    pointers, rows = struct.unpack_from('<QQ', raw, 16)
    count = len(model.slots)
    addresses = [struct.unpack_from('<Q', raw, pointers+i*8)[0] for i in range(count)]
    template_index = idle_template(hold_document)
    _, template_row = _template_offsets(hold_document, template_index)
    row = bytearray(hold_document.source[template_row:template_row+72])
    struct.pack_into('<QH', row, 0, 0, motion_id)
    # The template row carries private per-motion data (the 001_Loop value at
    # +0x0C belongs to that motion alone: native files store 0x17/0x1A/0x1B for
    # a handful of motions and 0 for the rest, never the same value twice).
    # Inheriting it makes the engine reject the new slot and the pose collapses
    # to a T-pose, so a new motion starts from the neutral value.
    struct.pack_into('<I', row, 12, 0)
    row[23] = 0
    insertions = []
    recovered = None
    if matches:
        removed = addresses[matches[0]]
        spans = model.motion_spans
        if removed and addresses.count(removed) == 1:
            position = next(i for i, span in enumerate(spans) if span[0] == removed)
            if not spans[position][2] and position+1 < len(spans) and spans[position+1][2]:
                start, end, _ = spans[position+1]
                skeleton, joints = _copy_skeleton(raw, removed, end-start)
                insertions.append((end, skeleton, 'skeleton'))
                recovered = start, end, len(skeleton), joints
    else:
        # Consume existing pointer alignment and avoid adding padding after a
        # terminal row table so the visual writer can reproduce the new list.
        pointer_end, row_end = pointers + count*8, rows + count*72
        gap = min((addr for addr in addresses if addr), default=rows) - pointer_end
        reuse = gap == 8 and raw[pointer_end:pointer_end+8] == bytes(8)
        insertions.extend(((pointer_end, b'' if reuse else bytes(16), 'pointer'),
                           (row_end, row if row_end == len(raw) else row + bytes(8), 'slot')))
    insertions.append((rows, payload, 'motion'))
    insertions.sort(key=lambda item: item[0])
    output, positions, shifts, blocks = bytearray(), [], [], {}
    cursor = shift = 0
    for offset, data, label in insertions:
        output.extend(raw[cursor:offset])
        blocks[label] = len(output)
        output.extend(data)
        cursor = offset
        shift += len(data)
        positions.append(offset)
        shifts.append(shift)
    output.extend(raw[cursor:])
    def relocated(offset):
        index = bisect_right(positions, offset)
        return offset+(shifts[index-1] if index else 0)
    markers = {start+16 for start, _, shared in model.motion_spans if shared}
    for pointer in model.relocations.values():
        if pointer.offset in markers:
            continue
        target = relocated(pointer.target)
        if pointer.target == rows and any(start <= pointer.offset < stop for start, stop, _ in model.motion_spans):
            target = blocks['motion']
        delta = target-relocated(pointer.base)
        if delta % pointer.unit:
            raise MotionWriteError('Motion import violates native pointer alignment')
        struct.pack_into('<'+pointer.format, output, relocated(pointer.offset), delta//pointer.unit)
    if recovered:
        start, end, size, joints = recovered
        struct.pack_into('<IQ', output, relocated(start)+12, end-start+size, end-start)
        struct.pack_into('<H', output, relocated(start)+112, joints)
    if matches:
        index = matches[0]
        if preserve_overrides:
            original_row = rows+index*72
            overrides = struct.unpack_from('<Q', raw, original_row)[0]
            struct.pack_into('<Q', row, 0, relocated(overrides) if overrides else 0)
            row[23] = raw[original_row+23]
        struct.pack_into('<Q', output, relocated(pointers+index*8), blocks['motion'])
        output[relocated(rows+index*72):relocated(rows+index*72)+72] = row
    else:
        struct.pack_into('<I', output, 48, count+1)
        struct.pack_into('<Q', output, blocks['pointer'], blocks['motion'])
    from .editing import order_slots
    return order_slots(CODEC.parse(bytes(output), label='imported MOTLIST 528'))


def verify_imported_motion(source_motion, imported_motion, rig, *, family=None, hold_document=None,
                           source_overrides=(), events='weapon-hold'):
    """Check every baked deform frame against the existing preview evaluator.

    The IK goal joints are control bones: an import deliberately replaces their
    authored values with the native goal convention, so they are excluded here
    and covered by :func:`verify_native_contract` instead.
    """
    from ..lmt.holds import verify_hold_keys
    expected = source_hold_keys(source_motion, hold_document, overrides=source_overrides, events=events)
    if expected is not None:
        verify_hold_keys(imported_motion, expected)
    retarget = source_retarget(source_motion, hold_document, family)
    source = retarget.evaluator(retarget.bind(source_motion, rig), PROFILE.sampling_policy,
                                PROFILE.pose_composition_policy, PROFILE.joint_binding)
    poses = [source.sample_frame(frame, wrap_looping=False) for frame in range(math.ceil(source_motion.end_frame)+1)]
    return verify_evaluated_motion(source_motion, poses, imported_motion, rig)


def verify_evaluated_motion(source_motion, poses, imported_motion, rig):
    if (source_motion.end_frame, source_motion.looping, source_motion.frames_per_second) != (
            imported_motion.end_frame, imported_motion.looping, imported_motion.frames_per_second):
        raise MotionWriteError('Imported motion timing differs from the source')
    if len(poses) != math.ceil(source_motion.end_frame)+1:
        raise MotionWriteError('Verification poses must cover every output frame')
    target = MotionEvaluator(bind_motion(imported_motion, rig, PROFILE.joint_binding),
                             PROFILE.sampling_policy, PROFILE.pose_composition_policy)
    deform = np.asarray([joint.name not in IK_GOAL_SOURCES for joint in rig.joints], dtype=bool)
    max_error = 0.0
    for frame, pose in enumerate(poses):
        expected = np.asarray(pose.world_matrices).reshape(-1, 4, 4)[deform]
        actual = np.asarray(target.sample_frame(frame, wrap_looping=False).world_matrices).reshape(-1, 4, 4)[deform]
        error = float(np.max(np.abs(expected-actual)))
        max_error = max(max_error, error)
        if not np.allclose(actual, expected, atol=2e-5, rtol=2e-6):
            raise MotionWriteError(f'Imported pose differs at frame {frame}: matrix error {error:g}')
    return max_error


def verify_native_contract(document, motion_id, imported_motion, rig, *, goals=IK_GOAL_SOURCES):
    """Assert the engine-side conventions the preview model cannot see.

    Every rule below was measured on native files (174 motlists, 4751 payloads)
    or confirmed in game; the preview evaluator checks none of them, which is why
    an import can look perfect in REasy and still collapse to a T-pose.
    """
    from .editing import validate_slot_order
    validate_slot_order(document)
    pointers, rows = struct.unpack_from('<QQ', document.source, 16)
    slots = [index for index, slot in enumerate(document.slots) if slot.motion_id == motion_id]
    if len(slots) != 1:
        raise MotionWriteError(f'MotionID {motion_id} does not resolve to exactly one slot')
    index = slots[0]
    base = struct.unpack_from('<Q', document.source, pointers+index*8)[0]
    ptr = struct.unpack_from('<10Q', document.source, base+16)
    size = struct.unpack_from('<I', document.source, base+12)[0]
    if not size or size % 16 or base+size > len(document.source):
        raise MotionWriteError(f'MotionID {motion_id}: payload size {size} is not a native aligned size')
    if ptr[1] != 0x80:
        raise MotionWriteError(f'MotionID {motion_id}: animation nodes must start at +0x80, not 0x{ptr[1]:X}')
    if ptr[0] < size:
        raise MotionWriteError(
            f'MotionID {motion_id}: payload embeds a skeleton copy; native payloads share the file rig')
    if ptr[9] < size*9//10:
        raise MotionWriteError(f'MotionID {motion_id}: name block must sit at the end of the payload')
    if any(ptr[field] for field in (2, 3, 5, 6, 7)):
        raise MotionWriteError(f'MotionID {motion_id}: reserved payload sections must stay empty')
    private_field = struct.unpack_from('<I', document.source, rows+index*72+12)[0]
    if private_field:
        raise MotionWriteError(
            f'MotionID {motion_id}: slot +0x0C is 0x{private_field:X}; a new motion must not inherit '
            'another motion value or the engine rejects the slot (T-pose)')
    if imported_motion.name != f'{document.name}_{motion_id}':
        raise MotionWriteError(
            f'MotionID {motion_id}: name {imported_motion.name!r} must follow the native '
            f'<motlist>_<id> convention ({document.name}_{motion_id!r})')
    return verify_ik_goal_contract(imported_motion, rig, goals=goals)


def verify_ik_goal_contract(imported_motion, rig, *, goals=IK_GOAL_SOURCES):
    """Check that every IK goal follows the bone it drives, from the motion's own FK.

    The runtime solves each limb toward the goal's stored world transform, so a
    goal that sits at rest drags the limb toward the origin (curled arms).
    """
    by_name = {joint.name: index for index, joint in enumerate(rig.joints)}
    evaluator = MotionEvaluator(bind_motion(imported_motion, rig, PROFILE.joint_binding),
                               PROFILE.sampling_policy, PROFILE.pose_composition_policy)
    end = math.ceil(imported_motion.end_frame)
    frames = sorted({0, end//4, end//2, 3*end//4, max(0, end-1), end})
    worst = 0.0
    for goal, driver in goals.items():
        index, driver_index = by_name.get(goal), by_name.get(driver)
        if index is None or driver_index is None:
            continue
        parent_index = rig.joints[index].parent_index
        author = next((node for node in imported_motion.animation_nodes
                       if node.joint.name == goal), None)
        if author is None or author.translation is None:
            raise MotionWriteError(f'Imported motion has no IK goal channel for {goal}')
        if author.rotation is None:
            raise MotionWriteError(f'Imported motion has no IK goal rotation channel for {goal}')
        if goal not in IK_ROTATION_GOALS and (author.rotation.frames != [0]
                                             or max(abs(a-b) for a, b in
                                                    zip(author.rotation.values[0], IDENTITY_ROTATION)) > 1e-5):
            raise MotionWriteError(f'{goal} must stay a pure position target (single identity rotation key)')
        for frame in frames:
            pose = evaluator.sample_frame(frame, wrap_looping=False)
            world = np.asarray(pose.world_matrices, dtype=np.float64).reshape(-1, 4, 4)
            if goal in IK_ROTATION_GOALS:
                error, tolerance = float(np.max(np.abs(world[index] - world[driver_index]))), 1e-4
            else:
                # LookAt is a position target: its own rotation stays neutral.
                error, tolerance = float(np.max(np.abs(world[index][3, :3] - world[driver_index][3, :3]))), 4e-3
            if error > tolerance:
                raise MotionWriteError(
                    f'{goal} does not follow {driver} at frame {frame}: matrix error {error:g}')
            worst = max(worst, error)
    return worst
