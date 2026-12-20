import unittest

from file_handlers.motion.decode import read_motlist
from file_handlers.motion.encode import write_motlist
from file_handlers.motion.errors import MotionWriteError
from file_handlers.motion.evaluation.model import Rig, RigJoint
from file_handlers.motion.keys import full_track
from file_handlers.motion.mhr.codec import MHR_MOTION_FORMAT_CODEC
from file_handlers.motion.mhr.weapon import convert_weapon_list
from file_handlers.motion.model import Joint, JointChannels, Motion, MotionList, MotionListEntry, Skeleton
from utils.hash_util import murmur3_hash_utf16le


class WeaponMotionConversion(unittest.TestCase):
    def setUp(self):
        root = Joint('Root')
        blade = Joint('Blade', parent=root, joint_id=1)
        root.children.append(blade)
        channel = JointChannels(1, murmur3_hash_utf16le('Blade'),
                                scale=full_track('vector3', [0, 2], [(1, 1, 1), (2, 1, 1)], 2),
                                rotation=full_track('quaternion', [0], [(0, 0, 0, 1)]))
        start = Motion(932, 'start', 2, raw_end_frame=2, joint_count=2,
                       skeleton=Skeleton([root, blade]), channels=[channel])
        loop = Motion(932, 'loop', 2, 0, raw_end_frame=2, joint_count=2, channels=[channel])
        self.raw = write_motlist(MotionList(992, 'wpg_test', [MotionListEntry(12, start), MotionListEntry(15, loop)]))
        self.source = read_motlist(self.raw)
        self.rig = Rig([RigJoint('Root'), RigJoint('Grip', 0), RigJoint('Tip', 1)])

    def convert(self, mapping, **kwargs):
        return convert_weapon_list(self.source, self.rig, mapping, name='wpg_converted', **kwargs)

    def test_native_target_joint_indices_and_samples(self):
        raw, report = self.convert([(12, 30), (15, 20)], bone_map={'Blade': 'Tip'})
        self.assertEqual(write_motlist(self.source), self.raw)
        self.assertEqual([r['target_id'] for r in report], [20, 30])
        result = read_motlist(raw)
        self.assertEqual(result.version, 528)
        loop, start = [e.item for e in result.entries]
        self.assertEqual([loop.loop_frame, start.loop_frame], [0, -1])
        self.assertEqual([j.name for j in loop.skeleton.joints], ['Root', 'Grip', 'Tip'])
        self.assertIsNone(start.skeleton)
        self.assertEqual(start.channels[0].joint_id, 2)
        for slot in MHR_MOTION_FORMAT_CODEC.parse(raw).slots:
            node, = slot.payload.value.animation_nodes
            self.assertEqual(node.joint.name, 'Tip')
            self.assertEqual(list(node.scale.frames), [0, 1, 2])
            self.assertEqual(tuple(node.scale.values[1]), (1.5, 1, 1))
            self.assertEqual(tuple(node.rotation.values[0]), (0, 0, 0, 1))

    def test_invalid_or_lossy_inputs_fail_explicitly(self):
        for mapping, bones, reason in (
                ([(12, 2)], {}, 'Unmapped'), ([(12, 2)], {'Blade': None}, 'No weapon channels'),
                ([(12, 2), (15, 2)], {}, 'unique'), ([(99, 1)], {}, 'Invalid weapon motion')):
            with self.subTest(reason=reason), self.assertRaisesRegex(MotionWriteError, reason):
                self.convert(mapping, bone_map=bones)
        self.source.entries[0].overrides.append(object())
        with self.assertRaisesRegex(MotionWriteError, 'event sequences'):
            self.convert([(12, 1)], bone_map={'Blade': 'Tip'})
        _, report = self.convert([(12, 1)], bone_map={'Blade': 'Tip'}, omit_events=True)
        self.assertEqual(report[0]['omitted_sequences'], 1)
