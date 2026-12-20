"""Build a standalone Rise weapon motion list for a mesh with matching local axes."""
from __future__ import annotations

from math import ceil, isfinite

import numpy as np

from utils.hash_util import murmur3_hash_utf16le
from ..decode import TRANSFORMS, read_motlist
from ..encode import write_motlist
from ..errors import MotionWriteError
from ..keys import Curve, full_track
from ..model import Joint, JointChannels, Motion, MotionList, MotionListEntry, Skeleton
from ..rules import encoding, mot_profile
from .codec import MHR_MOTION_FORMAT_CODEC


def _skeleton(rig):
    joints = [Joint(j.name, translation=tuple(j.rest.translation), rotation=tuple(j.rest.rotation),
                    joint_id=i) for i, j in enumerate(rig.joints)]
    if not joints or len({murmur3_hash_utf16le(j.name) for j in joints}) != len(joints):
        raise MotionWriteError('Weapon mesh needs unambiguous joint names')
    for bone, joint in zip(rig.joints, joints):
        if bone.parent_index is not None:
            joint.parent = joints[bone.parent_index]
            joint.parent.children.append(joint)
    return Skeleton(joints)


def _bake(track, family, end):
    # Packed tracks can interpolate in code space, with a reconstructed quaternion W.
    curve = Curve(track, encoding(family, track.kind, track.encoding))
    frames = [0] if track.key_count == 1 else list(range(ceil(end) + 1))
    values = np.asarray([curve.sample(f) for f in frames])
    if not np.isfinite(values).all():
        raise MotionWriteError('Weapon track contains non-finite samples')
    return full_track(track.kind, frames, values, float(frames[-1]))


def convert_weapon_list(source, rig, mapping, *, name, bone_map=None, omit_events=False):
    """Map local transform channels to a converted mesh. Explicit null bindings omit tracks."""
    if source.version != 992 or not source.name.casefold().startswith('wpg'):
        raise MotionWriteError('Expected a Wilds weapon gimmick list (wpg, MOTLIST 992)')
    if not name or '\0' in name:
        raise MotionWriteError('Invalid output motion list name')
    if not mapping or len({dst for _, dst in mapping}) != len(mapping):
        raise MotionWriteError('Select motions with unique target IDs')
    skeleton = _skeleton(rig)
    targets = {j.name: j for j in skeleton.joints}
    bone_map = {} if bone_map is None else bone_map
    if not isinstance(bone_map, dict) or any(v is not None and
            (not isinstance(v, str) or v not in targets) for v in bone_map.values()):
        raise MotionWriteError('Bone map must map source names to mesh joint names or null')
    output = MotionList(528, name)
    report = []
    shared = next((e.item.skeleton for e in source.entries
                   if isinstance(e.item, Motion) and e.item.skeleton), None)
    for src, dst in sorted(mapping, key=lambda pair: pair[1]):
        matches = [e for e in source.entries if e.motion_id == src]
        if len(matches) != 1 or not isinstance(matches[0].item, Motion) or not 0 <= dst <= 65535:
            raise MotionWriteError(f'Invalid weapon motion mapping {src} -> {dst}')
        entry = matches[0]
        original = entry.item
        bones = original.skeleton or shared
        if not bones or original.version != 932:
            raise MotionWriteError(f'Motion {src} requires a Wilds MOT 932 skeleton')
        names = {murmur3_hash_utf16le(j.name): j.name for j in bones.joints}
        if len(names) != len(bones.joints):
            raise MotionWriteError(f'Ambiguous source joints in motion {src}')
        events = len(original.sequences) + len(entry.overrides)
        if events and not omit_events:
            raise MotionWriteError(f'Motion {src} includes event sequences. Bind them separately or use --omit-events')
        if any((original.properties, original.gpu, original.joint_poses, original.append,
                original.jmap_path, original.sync, original.raw_sync)):
            raise MotionWriteError(f'Motion {src} has data outside the local joint tracks')
        end = original.end_frame
        if not isfinite(end) or not 0 <= end <= 65535 or original.fps <= 0:
            raise MotionWriteError(f'Invalid timing for weapon motion {src}')
        target = Motion(495, f'{name}_{dst:03}' + ('_Loop' if original.loop_frame >= 0 else ''),
                        end, original.loop_frame, original.raw_start_frame, original.raw_end_frame,
                        original.fps, joint_count=len(targets), skeleton=None if output.entries else skeleton)
        used = set()
        omitted = []
        for channel in original.channels:
            key = names.get(channel.name_hash)
            if key is None:
                raise MotionWriteError(f'Unresolved joint hash {channel.name_hash} in motion {src}')
            binding = bone_map.get(key, key)
            if binding is None:
                omitted.append(key)
                continue
            if binding not in targets or binding in used:
                raise MotionWriteError(f'Unmapped or duplicate weapon joint {key} -> {binding} in motion {src}')
            used.add(binding)
            row = JointChannels(targets[binding].joint_id, murmur3_hash_utf16le(binding), channel.weight)
            for field in TRANSFORMS:
                track = getattr(channel, field)
                if track is not None:
                    setattr(row, field, _bake(track, mot_profile(original.version).keys, end))
            target.channels.append(row)
        if not target.channels:
            raise MotionWriteError(f'No weapon channels remain for motion {src}')
        target.channels.sort(key=lambda c: c.joint_id)
        output.entries.append(MotionListEntry(dst, target))
        report.append(dict(source_id=src, target_id=dst, joints=len(used),
                           omitted_joints=omitted, omitted_sequences=events))
    raw = write_motlist(output)
    reopened = read_motlist(raw)
    if write_motlist(reopened) != raw:
        raise MotionWriteError('Unstable weapon MOTLIST serialization')
    native = MHR_MOTION_FORMAT_CODEC.parse(raw)
    for slot, expected in zip(native.slots, output.entries, strict=True):
        motion = slot.payload.value
        if slot.motion_id != expected.motion_id or motion.end_frame != expected.item.end_frame:
            raise MotionWriteError('Weapon motion ID or duration changed')
        for node, row in zip(motion.animation_nodes, expected.item.channels, strict=True):
            if node.joint.name != skeleton.joints[row.joint_id].name:
                raise MotionWriteError('Weapon joint binding changed')
            for field in TRANSFORMS:
                track, actual = getattr(row, field), getattr(node, field)
                if track is None and actual is None:
                    continue
                if track is None or actual is None or list(actual.frames) != track.frames or not np.array_equal(
                        np.asarray(actual.values, '<f4').ravel(), np.frombuffer(track.data, '<f4')):
                    raise MotionWriteError(f'Weapon {field} keys changed on {node.joint.name}')
    return raw, report
